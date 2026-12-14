# AGENTS.md — sunnypilot (suspi fork)

_Last verified: 2026-12-06_

Resumable state snapshot. Rewritten in place, not a log; history is `git log`.

## Goal

A personal openpilot fork for the user's **2020 Chrysler Pacifica Hybrid Limited** (comma 3X or comma four). It
should keep the jvePilot behaviours the user relies on, now that jvePilot (j-vanetten/openpilot) is unmaintained
(retired 2025-09-01).

## Must-haves, in the user's priority order

1. **Always-on lateral (AOLC).** Steering stays active while the driver works the gas and brake: speeding up
   manually through a lane change, braking, coasting.
   - In jvePilot: `aolcReady` in `opendbc_repo/opendbc/car/chrysler/carstate.py:202-203`, and `latActive` in
     `selfdrive/controls/controlsd.py:97`.
   - sunnypilot already has it as MADS ("Main Cruise Allowed" plus "Steering Mode on Brake: Remain Active").
2. **Follow distance set automatically by speed** (jvePilot Auto Follow, `carcontroller.py:267-292`).
   - Why it matters: it keeps large gaps on the highway and short ones in town, which tracks the 3-second rule better
     than one fixed distance setting.
   - Ported here behind the jvePilot feature (see `docs/JVEPILOT.md`).
3. **ACC switched on at startup** (`carcontroller.py:219-224`). Low priority.
   - Not in sunnypilot, and comma's Oct 2025 fork rules bar it ("ACC Ready on Start").

Also valued from jvePilot:

- The ACC set speed follows openpilot's longitudinal plan (`hybrid_acc_button`, `carcontroller.py:231-265`), so it
  reacts to lead cars and coasting.
- Slow in Curves (`selfdrive/controls/lib/longitudinal_planner.py:184-226`).
- The WP-mod steering signal (`chryslercan.py:58-67`).

## Current state

- Branch `suspi` (tracks `origin/suspi`), HEAD `4cdefa181`. opendbc is the `opendbc_repo` submodule on its own
  `suspi` branch, pinned at d4a8cd9. The other submodules are not checked out in this clone.
- This is the build that runs on the device. The switchable-builds feature was removed at the user's request
  (plan `docs/plans/2026-11-26_1451_plan-three-switchable-builds-on-the-comma-3x-with-fallback-t.md` in
  suspi/suspipilot; the buttons went in `d0721ddc6`).
- The WP mod parts are bought but not installed. Guides are in
  `/workspace/repos/jvepilot-discord/docs/research/2026-11-26_1254_fca-forks-sentiment.md` §6. The console video is
  on Glacier.

## Device _(verified 2026-11-30)_

- **comma 3X** `comma-beb3c1de` at 192.168.1.247 (DHCP).
  - The user's PuTTY session "C3X" still points at the old 192.168.1.15.
  - SSH as `comma` with the user's `github.ppk` key, through Pageant.
  - A comma four is bought but unused.
- `/data/openpilot` is a symlink to `/data/builds/sunnypilot`. It runs this repo's `suspi` branch, on AGNOS 19.9
  from slot `_a`.
- **No battery: car power can cut at any moment.** A cut during the boot build leaves
  `/data/scons_cache/config.lock`, and every later boot then fails with `SConsLockFailure`. `/data/continue.sh`
  deletes that lock before launching and logs each removal to `/data/scons_lock_cleanup.log`. Keep the lock cleanup
  if the script is rewritten. The original is in `/data/continue.sh.bak-2026-11-14`.
- _(verified 2026-12-06)_ The checkout is detached at `4cdefa1` (the plannerd fix). `prebuilt` was recreated on
  2026-12-06 after a full build at `ab863a3`; nothing compiled changed after that, so it is valid. A C++/params
  change needs `rm /data/openpilot/prebuilt` and a reboot. openpilot's Python is `/usr/local/venv/bin/python`.
- **Remote SSH, anywhere the 3X has internet:** `ssh -p 1392 comma@192.168.1.111` (tailnet 100.85.12.100), through
  opcloud's SSH proxy (suspi/opcloud README). On the LAN, `ssh comma@192.168.1.247` still works.
- Slot `_b` holds AGNOS 11.13 with its stored hash zeroed, so it will not verify. Getting back to 11.13 means a
  download. Slot b is also not a safe QDL target after a failed update (2026-11-27, handoff 8ff7bbb0); flash.comma.ai
  erases every LUN except the GPTs and persist (commaai/flash manager.js:335-370).
- Safety tests on the device: `python -m unittest opendbc.safety.tests.test_chrysler` → 410 tests OK (2026-11-27).

## Research (read before planning)

- `/workspace/repos/suspipilot/docs/research/2026-11-26_1352_jvepilot-vs-sunnypilot-fca.md`: how each fork drives the
  stock ACC, curve-speed logic, the WP signal, and the gap check of the must-haves.
- `/workspace/repos/suspipilot/docs/research/2026-11-26_1944_direct-accel-control-pacifica-hybrid.md`: direct
  accel/torque long on the hybrid (jvePilot V1 controller, DAS_5 wheel torque, ACC Eco as an accel cap); disabled for
  every Pacifica, faulted in 2024.
- `/workspace/repos/suspipilot/docs/research/2026-11-26_2248_hypermiling-and-load-based-cruise.md`: pulse and glide,
  heretical mode, and an eco speed band (let speed sag uphill) on the existing set-speed path; open questions need
  CAN logs. (session 76438b1e, 2026-11-27)
- `/workspace/repos/jvepilot-discord/docs/research/2026-11-26_1254_fca-forks-sentiment.md`: what the Discord community
  says, Pacifica Hybrid specifics, and the WP guides.
- `ARCHITECTURE.md`: the map of this tree (session 4f40f4f6, 2026-11-27).

## Conventions _(verified 2026-11-30)_

- The user disables Athena first on every fork.
- **Nothing talks to comma.ai** _(2026-12-06, plan `docs/plans/2026-12-06_0045_plan-no-comma-api-use-on-the-3x-sunnylink-defaults-point-at.md`)_:
  the stock `uploader` process is gone (`process_config.py`, d1cf5e9c1), comma's `API_HOST` and athenad's
  `ATHENA_HOST` are a fixed dead port `127.0.0.1:9` that env cannot change (`common/api/comma_connect.py`,
  `system/athena/athenad.py`, 0c8588e15), and the sunnylink defaults are `op.cashewbucket.dev` (38eac971a). Guarded by
  `system/manager/test/test_no_third_party_hosts.py` (c0566c152, a997cf7ab). Still contacting third parties, kept at the
  user's choice: model-list/model downloads (sunnypilot GitHub), mapd install and map data, u-blox AssistNow, and the
  updater's `git fetch` of github.com/suspi.
- Changes to the panda safety code (`opendbc_repo/opendbc/safety`) are in scope. This is the user's own car and the
  user's call.
- `upstream` (sunnypilot/sunnypilot) is fetch-only; its push URL is disabled on purpose. Push to `origin`
  (suspi/sunnypilot) only.

## Current focus _(verified 2026-11-30)_

**jvePilot features**: all plan steps committed and reviewed (054b06644 … e193835b1; `docs/JVEPILOT.md`). The safety
rule passes its tests on the device. The 3X could not engage: plannerd crashed on its first update in every drive
(Slow in Curves read the deprecated `selfdriveState.experimentalMode`). Fixed in `4cdefa181` and running on the device
since 2026-12-06; a one-update planner check on the device passes (`/workspace/work/c3x-plannerd/planner_smoke.py`).
Engagement itself is not yet confirmed in the car.

**Self-hosted sunnylink** at `op.cashewbucket.dev` (plan
`docs/plans/2026-11-30_1355_plan-self-hosted-sunnylink-endpoint-at-op-cashewbucket-dev-r.md`, commits 5abff2f8c,
0afad4fea). The device read the default websocket host because of a case mismatch in `SUNNYLINK_ATHENA_HOST`; that
fix is committed but not yet confirmed running on the device. Session d30b8569 ended with the feature flag still
off and the cause not found.

**Boot resilience** (session e849dc71, commit 9f15002a5): `launch_chffrplus.sh` falls back to a source build when
the prebuilt manager fails to run. Not confirmed on the device. Unknown param keys fall back to a safe default
instead of crashing the settings UI (ab863a3db) — that crash was the "comma symbol, won't boot" fault (552b940f).

**Driver monitoring** (session ff23aaa0, plan
`docs/plans/2026-11-27_1458_plan-glasses-mode-and-head-pose-slack-toggles-for-driver-mon.md`, commits af7b332b5,
037c5762a, 43b4f2b2c): Glasses Mode and Head Pose Slack toggles. On the device only after the next source build.

**Diagnostics inbox** (plan `docs/plans/2026-12-06_2247_plan-inbox-style-diagnostics-channel-between-agents-opcloud.md`):
`sunnylink_diagd` (`openpilot/sunnypilot/sunnylink/diagd.py`, whitelist `diag_catalog.py`; 138c2395b, bd710ef67,
f7da33cce) polls opcloud's inbox every 30 s with internet, runs whitelisted commands or log fetches on its own (onroad
too, the user's choice), keeps state in `/data/diag/<id>/`, and uploads results on its next connection. opcloud's side
is deployed; agents use `/workspace/tools/c3x-diag.py`. **Live on the 3X at `2510f44`** _(verified 2026-12-07)_: all
15 catalog entries ran there with exit 0 (`sudo -n dmesg` and `journalctl` work as `comma`), requests queued while it
was offline ran after it came back, and fetches keep the newest files (`00917a3df`, `2510f4402`). The manager does
not restart it if it is killed (`system/manager/process.py:147`, like every Python process); a reboot does.

## Recent sessions (ai-archive, 2026-11-14 to 2026-11-30)

Answers given, no code. Read the transcript before re-deriving any of them.

- **9343ae3a** — what a drive logs. `can` is a logged service (`openpilot/cereal/services.py:21`). 121 bus-0
  addresses and ~47 on bus 1 have no function assigned in the repo; only a recording while one control changes can
  name them.
- **61ebf322** — slowing down when a turn exceeds steering torque. Report only. Open: whether the car actually
  reaches 261 in those events, or saturates lower from `latAccelFactor` drift or the rate limit.
  `carOutput`/`liveTorqueParameters` on the 3X would settle it.
- **4969a1e4** — the driving models differ by their comma release notes. Community models in the catalog (Planplus,
  Neurips, the "gWM" series, "Michael RL", "Rebel Legion") have no description anywhere found.
- **f8c2413b** — joystick debug mode (`tools/joystick/README.md`): car off and openpilot offroad before starting;
  cruise must be engaged for the panda to allow actuation; the param clears itself on manager start and on going
  offroad.
- **5563c4ce** — GitHub Runner Service and copyparty Service are optional developer toggles (Settings → Developer,
  hidden until "Show Advanced Controls").
- **64f42d59** — `op.cashewbucket.dev` cannot SSH to the 3X. On the LAN it is `ssh comma@192.168.1.247` with this
  container's key. The user asked to add a remote proxy (2026-11-30); not built.
- **ad4d33bf** — debug logging and endpoints an LLM can query. Surveyed only; the plan was never written because two
  decisions were left with the user.

## Next actions

1. **Controls-mismatch alert at drive start** _(diagnosed 2026-12-14)_: on 6 of 12 recent routes, seg 0 shows
   `pandaStates.safetyRxChecksInvalid=True` within ~1 s of the panda switching `elm327` -> `chrysler` at startup
   (~t+8 s), raising `controlsMismatch` — as noEntry "openpilot Unavailable / Controls Mismatch" or the critical
   "TAKE CONTROL IMMEDIATELY" red alert (e.g. route `0000029c--319ace96d7` seg 0 t=8.8 s; scanner and probe in
   `/workspace/work/suspipilot-startup-alerts/`). Cause: `set_safety_mode` resets all rx-check timestamps
   (`opendbc_repo/opendbc/safety/safety.h:435-491`), so the next 1 Hz `safety_tick` sees every message lagging and sets
   `safety_rx_checks_invalid` until the new mode's messages arrive; `selfdrived.py:390` adds `controlsMismatch` on that
   flag with no startup grace (the 10 s grace covers only `safety_mismatch`). Fix candidate: ignore
   `safetyRxChecksInvalid` for the first ~2 s after the panda's safety mode changes, or until each rx message has been
   seen once. Also seen mid-drive (00000297 t=3271 s, 00000292 t=1264 s) — check whether those are the same transient
   (e.g. after a panda reset) or genuine.
1. Confirm the 3X engages on `4cdefa1` (no `process_not_running` for plannerd), then drive-check the jvePilot
   features. Still unconfirmed too: the prebuilt-fallback firing when `manager.py` dies.
   Also check the orange frame that replaced the "Steer Assist Unavailable Below 39 mph" banner (Python only, no
   rebuild): engaged under 39 mph should show an orange border and no banner.
1. **ACC cancels itself on the highway** _(verified 2026-12-06)_: twice on route `0000028b--cf2a53ec50` (segs 27 and
   34, ~70 mph) the car turned ACC off with no cancel press; steering stayed on
   (`docs/research/2026-12-06_0157_acc-self-cancels-drive-0000028b.md`, rlogs copied to
   `/workspace/work/suspipilot-drive/`). Each drop came about 0.1 s after an ICBM Decel burst while ICBM was hunting
   (set speed flapping 68-71 mph). That is not proven as the cause: seg 33 hunted harder without a drop.
   - Diagnostic logging (plan
     `docs/plans/2026-12-06_0353_plan-diagnostic-logging-for-acc-self-cancels-and-icbm-set-sp.md`) crashed `card` on
     its first drive (0000028c, 2026-12-06): no carState, nothing could engage. Fixed in `e8e6684f1`, checked out on
     the 3X _(verified 2026-12-06 22:3x PST, test passes there)_; takes effect after the next ignition cycle. Confirm
     `card` stays up and the car engages.
     - 52e002bd4: `selfdriveStateSP.intelligentCruiseButtonManagement` now carries the inputs behind each ICBM press
       (planMean, planExtend, targetFuture, throttleAllowed/throttleProb, targetHyst, ecoCap, vCruiseCap, targetMs,
       vCruiseCluster).
     - 07d9433d0 and 63fbbfec0: every ACC drop writes an `acc_drop` logMessage with a cause (`self`,
       `cancel_button`, `brake` or `main_off`). A `self` drop at >= 10 m/s sets `user.preserve` on its segment.
   - Next drive: check the new fields are present in the qlog, find the `acc_drop` events, and on a `self` drop read
     the press inputs. Then the user decides on a `JvePilotPlanAcc`-off test drive and/or hysteresis on the way up.
1. **Slow down on `steerSaturated`** (user wants it, future): when "Turn Exceeds Steering Limit" shows, ACC holds or
   raises speed, so the user cancels by hand (01:21:56 on the same route). Slow in Curves is on
   (`docs/JVEPILOT.md:22`) and did not prevent it.
2. **Drive datastore rollout** (plan `docs/plans/2026-12-05_2154_plan-drive-datastore-on-daystrom-offloaded-from-the-3x-by-ne.md`;
   server side live in opcloud, share mounted).
   - _(2026-12-06 07:5x UTC)_ The 3X boots `0d17e04` (since 07:19); `EnableSunnylinkUploader=1`. On the hotspot
     (`10.113.146.17`) the sunnylink uploader picks the tethered tier: 118 uploads, all `boot/`, `metered=True`,
     arriving in opcloud. The 3X cannot reach `192.168.1.111` from the hotspot (`lan-hello` timed out), so the phone's
     Tailscale does not carry hotspot traffic and the home check stays false there. Revert: `git checkout 4cdefa1`,
     flag off; log in `/data/rollout-20261206.log`.
   - Set params from a shell with `put_bool(..., block=True)`: without it the write lands later and an immediate
     read-back returns the old value.
   - Left: at home, watch `/mnt/user/openpilot/2b289e178932856e/` get rlog and full video over the LAN.
   - Left: re-run `system/loggerd/tests/test_deleter.py` on the device **with `LOG_ROOT` set to an empty temp dir**
     (see Do not). `test_upload_tiers.py` passed there (pytest 8.3.5 in `/data/pytest-lib`, `PYTHONPATH=/data/pytest-lib`).
   - Open (user's call): the **stock** uploader (`daemon: uploader`, to comma's API; `OnroadUploads` on) sends qlog and
     qcamera over the hotspot too, because `deviceState.networkMetered` is SSID-based and TSSEN is unmarked. Moving
     the subnet rule into `get_network_metered` (`common/hardware/comma/hardware.py:209`) would fix both uploaders.
   - Home Wi-Fi and the phone hotspot are both SSID `TSSEN`; add a new hotspot subnet to `SUNNYLINK_TETHER_SUBNETS`
     if the phone picks one (the user chose listed subnets over "every non-home address").
3. **No-comma rollout on the 3X: done** _(2026-12-06 10:12 UTC)_. Booted on `00311bc`: no
   `openpilot.system.loggerd.uploader` or athenad process, no `daemon: uploader` swaglog events since boot,
   `test_no_third_party_hosts.py` 1 passed on the device. `OnroadUploads` is 0 (harmless now).
   - At home the sunnylink uploader uploads over the LAN (PUTs from 192.168.1.247): 774 boot logs and qlogs first, in
     priority order; rlog and full video follow. Left: confirm rlog/fcamera arrive in
     `/mnt/user/openpilot/2b289e178932856e/` (in opcloud: `/drives/...`).
   - The UI logs `params: unknown key 'OpenpilotEnabledToggleLock'` (`toggles.py:139` asks for `param + "Lock"` for
     every toggle); old (logged on ab863a3 too) and harmless (safe default).
3. Fix `ws_proxy_recv` in `openpilot/system/athena/athenad.py`: it `select()`s on the raw TLS socket, so a frame left
   in the SSL buffer waits for more bytes (read while `ws.sock.pending()`). opcloud works around it with empty frames.
3. Left out at the user's choice: jvePilot Brake Hold and Jeep openpilot long.

## Do not

- Do not run the loggerd tests (`system/loggerd/tests/`) on the device without `LOG_ROOT=<empty temp dir>`.
  Off a PC, `Paths.log_root()` is the real `/data/media/0/realdata/` (`common/hardware/hw.py:15-21`); OPENPILOT_PREFIX
  isolates Params but not that. A run on 2026-12-06 made the real deleter delete the high-res video of
  `0000027e--ca7b0e1caa--54..59` and left fake segments (removed).
- Do not push to `upstream`. Its push URL is disabled on purpose.
- Do not flash slot `_b` with QDL. It is not a safe target after the failed update.

## Where this came from

Copied from `/workspace/repos/suspipilot/AGENTS.md` on 2026-11-30 and corrected against this repo and the device
state. jvepilot has no root `AGENTS.md`; `/workspace/repos/jvepilot-discord/AGENTS.md` is the state of the Discord
archive, not the fork, so nothing was copied from it.
