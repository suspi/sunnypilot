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

## Implications

The self-cancels come from the car side of the bus: either the ACC module dropping out by itself, or our spoofed
button frames upsetting it. They cannot be told apart from the qlog.

## Open questions

- In the rlog of segs 27 and 34: what did the wheel's `CRUISE_BUTTONS` and our `sendcan` frames carry in the second
  before the drop (counter clashes, a distance or speed press), and what do DAS_3/DAS_4 say about ACC state?
- Does a second self-cancel line up with an Auto Follow distance change or an ICBM press? If yes, test a drive with
  Auto Follow off.
