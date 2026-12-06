# Plan: no comma API use on the 3X; sunnylink defaults point at our own server

## Context

The user found openpilot's stock uploader still running on the 3X: it sent qlog and qcamera to comma's API
(910 `upload_success` events in recent swaglogs, `daemon: uploader`, `OnroadUploads` on). An inventory of outbound
endpoints in device code (this session) found comma's API also polled by the UI and used by several features, and
sunnylink's hosts falling back to sunnypilot's servers when the env var is missing. The user chose to cut **all
comma API use** and to make the **sunnylink defaults** our own server. Model/mapd downloads and u-blox AssistNow
stay as they are.

What already holds (repo `suspi/sunnypilot`, branch `suspi`):
- Athena is off: `manage_athenad` commented out (`openpilot/system/manager/process_config.py:114`).
- Every comma API client takes its host from `API_HOST = os.getenv('API_HOST', 'https://api.commadotai.com')`
  (`openpilot/common/api/comma_connect.py:5`): stock uploader, registration, athenad, pigeond's token, navd/tiles
  fallback, UI prime state (`selfdrive/ui/lib/prime_state.py:68,94`), trips, firehose, pairing.
- athenad: `ATHENA_HOST = os.getenv('ATHENA_HOST', 'wss://athena.comma.ai')` (`system/athena/athenad.py:53`).
- Sunnylink: `API_HOST = os.getenv('SUNNYLINK_API_HOST', 'https://stg.api.sunnypilot.ai')`
  (`sunnypilot/sunnylink/api.py:14`), `SUNNYLINK_ATHENA_HOST = os.getenv(..., 'wss://athena.sunnylink.ai')`
  (`sunnypilot/sunnylink/athena/sunnylinkd.py:38`). `launch_env.sh:25-26` sets both to `op.cashewbucket.dev`.

## Decisions

1. **Stop now (device, reversible):** set `OnroadUploads=0` (`put_bool(..., block=True)`) when the proxy answers;
   the manager then stops the stock uploader while onroad (`process_config.py:100-104`). Logged in
   `/data/rollout-20261206.log`.
2. **Remove the stock uploader process:** comment out `process_config.py:160` with a `suspi:` note, as with
   `manage_athenad`. The module stays (tests and the sunnylink uploader's lineage use it).
3. **comma hosts fixed to a dead local port, env ignored:** `comma_connect.py:5` → `http://127.0.0.1:9`,
   `athenad.py:53` → `ws://127.0.0.1:9` (connection refused at once), with a `suspi:` comment. Covers every client
   above, including processes started outside `launch_env.sh`.
4. **Sunnylink defaults → our server:** `sunnylink/api.py:14` default `https://op.cashewbucket.dev`,
   `sunnylinkd.py:38` default `wss://op.cashewbucket.dev/ws`. Env still overrides (launch_env.sh sets the same).
5. **Test:** one test (manager tests dir): no managed process named `uploader`; comma `API_HOST`/`ATHENA_HOST` have
   no `comma`; sunnylink defaults (env unset) are `op.cashewbucket.dev`.
6. **Docs:** AGENTS.md Conventions: "No comma API use; sunnylink defaults are op.cashewbucket.dev" with the files
   that enforce it; final separate commit citing the step SHAs.

## Files

`openpilot/system/manager/process_config.py`, `openpilot/common/api/comma_connect.py`,
`openpilot/system/athena/athenad.py`, `openpilot/sunnypilot/sunnylink/api.py`,
`openpilot/sunnypilot/sunnylink/athena/sunnylinkd.py`, one new test, `AGENTS.md`. Device: param `OnroadUploads`.

## Out of scope

- Model-list/model downloads (sunnypilot GitHub), mapd install/update and its map data, u-blox AssistNow, the
  updater's `git fetch` of github.com/suspi, user-triggered fetches (SSH keys, OSM region list), Mapbox nav with
  own token. Kept at the user's choice.
- AGNOS-level traffic (NTP, connectivity check): not in this repo, not inventoried.
- A device-level hosts block: dropped ("doesn't need to be removed completely").
- Accepted consequences: no prime status, comma trips/firehose stats, or comma nav fallback; pairing with comma
  connect stops working.

## Subagents

None: five one-line edits, one small test, one device param. Briefing a cold agent costs more than the edits.
`/venice-review` runs over the diff at the end.

## Tool budget

~20 calls: edits (5), test write + run (3), commits/push (3), device param + checks (4, +2 proxy retries),
AGENTS + review (3). Over 30 = stop and report.

## Potential blockers

1. The 3X is reachable only through the flaky hotspot proxy; the code takes effect at its next boot, and the
   interim `OnroadUploads=0` stops the stock uploader only while onroad.
2. UI code that calls comma's API (prime state, trips, pairing) may handle a refused connection badly (error toast,
   retry loop, a crash in the settings UI like the earlier unknown-param fault). Check the exception paths when
   editing; a crash there would need a guard.

## Done when

- Test passes locally; commits pushed to `suspi`.
- On the device after a boot on the new commit: no `openpilot.system.loggerd.uploader` process, no new
  `daemon: uploader` events in swaglog, the UI runs without errors, the sunnylink uploader still reaches opcloud.
