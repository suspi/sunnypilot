# Plan: diagnostic logging for ACC self-cancels and ICBM set-speed hunting

## Context

On drive `0000028b--cf2a53ec50` (2026-12-06) the Pacifica's stock ACC turned itself off twice at ~70 mph with no
driver input (`docs/research/2026-12-06_0157_acc-self-cancels-drive-0000028b.md`). Both drops came ~0.1 s after an
ICBM Decel burst, while "ACC follows openpilot" (`JvePilotPlanAcc`) flapped the set speed 68-71 mph. That is not
proven as the cause: seg 33 hunted harder without a drop.

The CAN side is already complete in the rlog (every bus frame, our `sendcan`). Two things are missing:

1. **Why ICBM pressed each button.** Only the final `vTarget` (cluster units) is logged
   (`selfdrived.py:633-636`). The inputs that choose it in `PlanAccTarget.update`
   (`sunnypilot/selfdrive/car/intelligent_cruise_button_management/jvepilot_target.py:41-66`) are not: plan mean,
   look-ahead, the coast switch (throttle probability < 0.4 → vEgo − 4 mph), hysteresis, eco cap, and the
   driver/speed-limit cap. The coast switch alone can move the target ~4 mph from one update to the next.
2. **A marker and a kept rlog for each self-cancel.** Finding a drop today takes a scan of every qlog, and the rlog
   survives only until the deleter needs the space (the 3X `/data` was 90% full on 2026-12-06).

Outcome: the next drive's logs say, per ICBM press, which input moved the target, and every ACC drop is tagged
with its cause, with self-cancels kept on the device.

## Decisions

- **ICBM debug fields go in cereal.** They are added to `IntelligentCruiseButtonManagement` (`cereal/custom.capnp:28`)
  as new ordinals after `vTarget @2` (backward compatible). They are published in `selfdriveStateSP` (100 Hz in
  rlog, 1 in 10 in qlog, `cereal/services.py:90`). Fields:
  - `vCruiseCluster`: the cluster set speed ICBM compares against.
  - `planMean`, `planExtend`, `targetFuture`: before hysteresis, m/s.
  - `throttleAllowed`, `throttleProb`: the coast switch and its input.
  - `targetHyst`, `ecoCap`, `vCruiseCap`, `targetMs`: the final value before flooring to cluster units.

  `PlanAccTarget.update` stores these intermediates on `self.debug`, which keeps it pure logic. The ICBM
  controller copies them, and `selfdrived.py` publishes them next to `vTarget`.
- **Every ACC drop gets a log event; self-cancels are also preserved.** A small helper,
  `sunnypilot/selfdrive/selfdrived/acc_drop_log.py`, is called once per `selfdrived` update.
  - **Trigger:** on `cruiseState.enabled` True→False it emits `cloudlog.event("acc_drop", ...)` (lands in
    `logMessage` in qlog and rlog).
  - **Cause:** `cancel_button` (a cancel event in the last 1 s), `brake`, or `self`.
  - **Context logged:** vEgo, cluster set speed, ICBM state, seconds since the last ICBM press and its direction,
    follow bars and desired bars.
  - **Preserve:** for `self` at ≥ 10 m/s, it sets `user.preserve` on the newest segment dir with
    `system/loggerd/xattr_cache.setxattr`. `deleter.py:47` then keeps that segment and the two before it (the 5
    newest preserved).
  - **No alert:** it uses neither `userBookmark` nor any driver-facing alert, because a bookmark shows "Bookmark
    Saved" (`events.py:836`) at the moment ACC drops.
- **No car-code changes.** The button frames are already in `sendcan`.
- **Rollout:** check the commit out on the 3X; it runs from the next boot (as in the no-comma rollout).
  - **No rebuild:** `prebuilt` makes the manager skip scons, and Python loads `custom.capnp` from source. The
    stale C++ gen code never reads the new fields.

## Files

- `openpilot/cereal/custom.capnp`: new fields on `IntelligentCruiseButtonManagement`.
- `openpilot/sunnypilot/selfdrive/car/intelligent_cruise_button_management/jvepilot_target.py`: `self.debug`.
- `openpilot/sunnypilot/selfdrive/car/intelligent_cruise_button_management/controller.py`: keep debug and
  `v_cruise_cluster` for publishing.
- `openpilot/selfdrive/selfdrived/selfdrived.py`: publish the fields (`:633`), call the drop logger in the update.
- `openpilot/sunnypilot/selfdrive/selfdrived/acc_drop_log.py` (new) and one test for it.
- `openpilot/sunnypilot/selfdrive/car/tests/test_jvepilot_target.py`: one test that `debug` reports the coast switch.
- `AGENTS.md` (sunnypilot): Next action 1 points at the new fields, in a final separate commit.

## Out of scope

- Any fix to the hunting (hysteresis on the way up, coast-switch damping). That waits for the next drive's data.
- The steerSaturated slow-down feature.
- Changes to the uploader or the deleter.

## Steps (one commit each)

1. ICBM debug fields: capnp, `PlanAccTarget.debug`, controller, publish in `selfdrived.py`, plus the
   `test_jvepilot_target.py` test.
2. `acc_drop_log.py` and its call in `selfdrived.py`, plus a unit test (cause classification, preserve only on
   `self`, with `Paths.log_root()` pointed at a temp dir).
3. Review with `/venice-review` over steps 1-2 and fix verified findings.
4. Rollout to the 3X: fetch and check out the commit in `/data/builds/sunnypilot`. Run both tests there with
   `LOG_ROOT` set to an empty temp dir, never the real log root (AGENTS "Do not"). The change runs from the next boot.
5. `AGENTS.md` update citing the step SHAs.

## Subagents

The code is about 100 lines across 5 files, written against code already read in this session. Briefing Venice on
the cereal and `selfdrived` wiring would cost more than writing it, so I draft it myself. Venice does the review
(step 3) through `/venice-review`.

## Tool budget

About 30 tool calls: step 1 ~8, step 2 ~6, review ~5, rollout ~6, AGENTS ~3, plus 2 retries. Going past 40 means
something is wrong: stop and re-read.

## Potential blockers

1. **Concurrent session.** Another session commits to this clone and edits `selfdrived.py` and `mads.py`
   (`e6de8f830`), and it also runs rollouts on the 3X. That risks merge conflicts and checkout collisions on the
   device: pull right before each commit, and check the device's checkout before switching it.
2. **Python-only reload.** The capnp change is assumed to load without a rebuild because of `prebuilt`. If the
   manager fails on boot, `launch_chffrplus.sh:99-106` falls back to a source build. That takes long on the 3X and
   would be visible as a slow boot. Check the first boot after rollout.

## Verification

- Locally (`tools/py.sh` or the repo's test setup): `test_jvepilot_target.py` and the new `acc_drop_log` test
  pass.
- On the 3X: both tests pass with `LOG_ROOT` set to an empty temp dir. `python -c` loads the schema and sets the
  new fields on a `selfdriveStateSP` builder.
- After the next drive: `selfdriveStateSP.intelligentCruiseButtonManagement.throttleAllowed` and the other new
  fields are present in rlog and qlog. An `acc_drop` `logMessage` appears for each cruise drop, and a self-cancel
  segment has `user.preserve` set.
