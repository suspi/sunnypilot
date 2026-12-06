# ACC cancels itself on the highway (drive 0000028b, 2026-12-06)

Related: `docs/JVEPILOT.md`, `AGENTS.md` Next actions.

## Question

On the drive of 2026-12-06 00:44-01:34 PST (route `0000028b--cf2a53ec50`, 52 segments, 3X running `00311bc`), the
user felt two abrupt highway disengagements. What dropped, and who caused it?

## Method

`/workspace/work/suspipilot-drive/disengage_scan.py` (run on the 3X with `/usr/local/venv/bin/python`, import root
`/data/openpilot`) walks each segment's `qlog.zst` and prints every drop of `selfdriveState.enabled` or MADS above
15 m/s, with 4 s of carState / onroadEvents / onroadEventsSP / pandaStates / carControl before and 3 s after. Output:
`/workspace/work/suspipilot-drive/0000028b-scan.txt`. Times below are route start (segment 0 folder ctime, 08:44:14
UTC) plus the log offset, so ±1-2 s.

Caveat: qlog keeps about 1 in 10 carState messages, so a `buttonEvents` entry can be missing from the scan.

## Findings

- 9 drops at highway speed. Only one (00:54:28, 42 mph) also dropped steering: carState `cruiseState.available` went
  False with `lkasDisable`. Every other drop was longitudinal only; MADS kept `latActive=True`.
- The `manualLongitudinalRequired` alert is the discriminator. It is added only when a `ButtonType.cancel` event
  arrives in the update where selfdrive goes from enabled to disabled (`openpilot/sunnypilot/mads/mads.py:170-173`,
  its only add site). It was present on the drops the user made on purpose (01:12:04 with `cancel:up` visible in
  carState, 01:21:56, the 01:22-01:23 ones).
- **The two abrupt drops have no cancel press**: 01:11:38 (seg 27, 70 mph) and 01:18:48 (seg 34, 69 mph). No
  `manualLongitudinalRequired`, no pedal, no button event. The car's `cruiseState.enabled` went False and openpilot
  followed. At 01:11:38 nothing abnormal was logged in the 30 s before. At 01:18:48 panda `controlsAllowed` went False
  0.05 s before selfdrive did. The user resumed 1.5 s later at 01:18:48.
- 01:21:56 (seg 37, 72 mph) was the user's cancel: 2 s of `steerSaturated` ("Turn Exceeds Steering Limit") after a
  lane change. The user cancels there because ACC holds or raises speed while the car cannot steer the curve.
- The fork presses cruise buttons on bus 0 while ACC is engaged: Auto Follow (distance inc/dec whenever
  `desiredFollowBars != follow_bars`) and ICBM (accel/decel) in one `CRUISE_BUTTONS` frame with counter offsets
  `[1, 1, 0, None]` (`opendbc_repo/opendbc/sunnypilot/car/chrysler/icbm.py:35-60`, opendbc `d4a8cd9`).
- None of this drive reached the Daystrom datastore (`/mnt/user/openpilot/2b289e178932856e/` holds only `boot/`):
  the van parked out of LAN range, so the rlogs exist only on the 3X.

### rlog decode (segs 26, 27, 33, 34, 36, 37)

Copied to `/workspace/work/suspipilot-drive/0000028b--cf2a53ec50/<seg>/` (rlog, qlog, qcamera). Decoders, run on
the 3X: `acc_drop_can.py` (output `acc-drop-can.txt`) and `icbm_hunt_stats.py` (output `icbm-hunt-stats.txt`), same
folder.

- Both self-cancels have the same sequence. For 3 s before, ICBM sends alternating Accel/Decel presses every
  0.1-0.3 s, and the car's set speed (DAS_4 `ACC_SET_SPEED_MPH`) flaps 68-71 mph. About 0.1 s after a Decel burst,
  DAS_4 goes `ACC_STATE` 4→3 with `ACC_FAULTED=1` and `ACC_DISTANCE_CONFIG_2` 3→1 (seg 27 at −0.405 s, seg 34 at
  −0.505 s). DAS_3 `ACC_ACTIVE` goes 0 about 0.4-0.5 s later, and openpilot follows.
- No wheel button is pressed in either window, and every `CRUISE_BUTTONS` frame has a valid checksum.
- Auto Follow is a reaction, not the trigger. It sees the "1 bar" DAS_4 reports while ACC leaves the engaged state
  and presses `ACC_Distance_Inc` until DAS_3 drops.
- DAS_4 `ACC_FAULTED` is not a fault flag. It rises at every ACC disengage, including the driver's cancels (seg 27
  1670.4 s, seg 37 2262.3 s).
- The hunting alone does not cause drops. Seg 33 has 156 presses and 125 Accel/Decel reversals (up to 17 in 3 s)
  with no drop, while segs 27 and 34 have 52 and 81 presses.
- Our frames reuse the wheel's counter by design: offsets `[1, 1, 0, None]` put two frames with the same counter on
  the bus in every burst, e.g. seg 34 ours ctr 0 (Decel), wheel ctr 0 (no press), ours ctr 0 again, 0.07 s before
  the state change. That happens on every burst, not only before drops.

## Implications

Nothing on the bus explains the two drops by itself. ACC left the engaged state on its own, with no driver input,
right after one of our Decel bursts, in a drive where ICBM sends hundreds of bursts. That is consistent with the
spoofed buttons occasionally upsetting the ACC module, but it is not proven. The hunting is a defect either way:
the set speed flaps 2-3 mph several times a second.

## Open questions

- Does a drive with "ACC follows openpilot" (`JvePilotPlanAcc`) off have no self-cancels? That is the cleanest test.
- Would hysteresis on the planned set speed stop the 68-71 mph flapping, and does that also soften the braking the
  user finds abrupt? The link to the braking is not measured.
- How did jvePilot pace `hybrid_acc_button` presses (rate, counter offsets) compared with this port?
