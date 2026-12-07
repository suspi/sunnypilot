# Plan: inbox-style diagnostics channel between agents, opcloud and the 3X

## Context

The 3X's internet in the van is flaky. Today an agent can reach it in two ways, and both need a live connection at
that moment: the SSH proxy (opcloud `ssh_proxy.py`, port 1392) and the settings RPC (`server.py` `ui_rpc`). The
user wants a store-and-forward channel instead:

1. An agent leaves a request on opcloud: fetch some logs, or run a diagnostic command.
2. The 3X picks requests up whenever it has a connection, runs them on its own, and keeps the results on `/data`.
3. It drops the results in opcloud's inbox on its next connection.
4. The agent reads them from opcloud when they arrive.

The device code is **suspi/sunnypilot** (branch `suspi`), the build that runs on the 3X (sunnypilot `AGENTS.md`,
Device). The server is **suspi/opcloud**.

## Decisions (the user's answers, 2026-12-06)

- **Trust: server token only.** The agent API needs `Authorization: Bearer <agent token>`. The token is created
  once at `/data/agent-token` in the opcloud data volume (`/workspace/work/opcloud/data/agent-token`, chmod 600),
  the same way `load_secret` creates `upload-secret`. The 3X trusts whatever opcloud hands it. The device-side
  command whitelist (below) limits what that can be.
- **Commands run whether the car is driving or not, but only from a whitelist.** `exec` requests name an entry of a
  catalog in the device repo, never a raw shell string. Each entry has a fixed argv and validated arguments. Commands
  run under `nice -n 19` / `ionice -c3` with a timeout (default 60 s, max 600 s) and capped output.
- This replaces the opcloud invariant "never anything that runs code on the device" with: **the RPC allowlist stays
  as it is; the only code that runs on the device through opcloud is a whitelisted diag catalog entry, run by the
  device's own `diagd`.** The opcloud AGENTS.md invariant is rewritten to say so.

## Design

### Request kinds

- `exec`: `{command: <catalog name>, args: {...}, timeout_s}` returns `{exit_code, stdout, stderr, duration_s}`.
  stdout and stderr are capped at the last 1 MB each.
- `fetch`: `{paths: [glob, ...], max_bytes}` returns files.
  - Globs must resolve (realpath) under `/data/log/`, `/data/media/0/realdata/` or `/data/community/crashes/`, or
    be `/data/scons_lock_cleanup.log`.
  - Each file is capped at 90 MB (Cloudflare's 100 MB request-body limit), and a request at 200 MB by default.
- Every request has `expires_at` (default 24 h after creation). opcloud stops offering it after that and marks it
  `expired`, so a command queued on Monday doesn't run on Friday.

### Starting whitelist (`diag_catalog.py`)

- `uptime`, `free` (`-m`), `df` (`-h`), `ps` (`aux --sort=-%cpu`), `top` (`-bn1`)
- `dmesg` (`sudo dmesg -T`, last `lines` ≤ 5000)
- `journal` (`journalctl --no-pager -n lines [-u unit]`, unit `^[\w@.-]+$`)
- `ip_addr`, `ip_route`, `nmcli` (`-t device status`)
- `git_state` (`git -C /data/openpilot log -5 --oneline` + `status -sb`)
- `param` (`cat /data/params/d/<name>`, name `^\w+$`)
- `manager_tmux` (`tmux capture-pane -p -S -<lines> -t comma`)
- `swaglog_tail` (last `lines` of the newest `/data/log/swaglog.*`)
- `ls` (`ls -la` of a path under the fetch roots)

The catalog is a dict in one module. Adding an entry is a one-line commit plus a device pull.

### opcloud (new module `diag.py`, installed from `create_app` like `drives.install`)

- sqlite table `diag_requests`: id (uuid4 hex), device_id, kind, body JSON, created_at, expires_at, status
  (`pending` | `done` | `expired`), result_at.
- Results are stored at `/data/diag/<id>/result.json` plus `files/<name>`. That is
  `/workspace/work/opcloud/data/diag/<id>/` from this container, so agents can also read them off disk.
- Agent routes (Bearer token, `hmac.compare_digest`):
  - `POST /agent/api/diag` returns `{id}`. `device_id` is optional and defaults to the only registered device.
  - `GET /agent/api/diag` lists requests (latest 50).
  - `GET /agent/api/diag/{id}` returns the request, its status, `result.json` and the file list.
  - `GET /agent/api/diag/{id}/files/{name}` returns one file.
- Device routes (device JWT through the existing `auth_jwt_header(..., "JWT")`, the same auth `drives.py` uses):
  - `GET /device/{id}/diag/inbox` returns that device's pending, unexpired requests.
  - `PUT /device/{id}/diag/{req}/files/{name}` takes a streamed upload (`.part` then rename, the
    `drives.upload_handler` pattern), with the name validated.
  - `POST /device/{id}/diag/{req}/result` stores `result.json` and sets status `done`. A repeat POST is idempotent.
- `server.py` gains only the import and the install line.

### Device (suspi/sunnypilot, new process `sunnylink_diagd`)

- `openpilot/sunnypilot/sunnylink/diag_catalog.py` is pure, with no openpilot imports: the catalog,
  argument validation, the fetch-path check and output capping. It is unit-testable anywhere.
- `openpilot/sunnypilot/sunnylink/diagd.py` runs this loop:
  1. Poll `diag/inbox` every 30 s while there is a network (60 s with none). It uses `SunnylinkApi` and
     `get_token()`, as `uploader.py` does.
  2. Persist each new request to `/data/diag/<id>/request.json`. A local ledger (the dir exists) means a request
     never runs twice.
  3. Run requests one at a time. Write `result.json` (and `files/`) atomically.
  4. Upload every result not yet acked: files first, then the result POST. Write `uploaded` on 200.
  5. On start, a request dir with no `result.json` (power cut mid-run) gets a result with
     `status: "interrupted"`. It is not rerun.
  6. Prune uploaded dirs older than 7 days. If `/data/diag` exceeds 1 GB, stop fetching new requests until uploads
     drain.
- `system/manager/process_config.py` adds `PythonProcess("sunnylink_diagd", ..., and_(always_run, sunnylink_ready_shim))`.
  The change is Python only and adds no new params, so no prebuilt rebuild is needed.

### Agent side

- `/workspace/tools/c3x-diag.py` (line-2 summary, `tools/reindex.sh`). It reads the token file and talks to
  `http://192.168.1.111:1391`. It has five subcommands: `exec <name> [k=v ...]`, `fetch <glob>...`, `list`,
  `show <id>`, and `wait <id> [--timeout]`, which polls until the request is done and prints or saves the results.

## Files

- opcloud: `diag.py` (new), `server.py` (2 lines), `test_server.py` (one test), `compose.yaml` (mount `diag.py`),
  `README.md`, `AGENTS.md` (invariant rewrite, state).
- sunnypilot: `openpilot/sunnypilot/sunnylink/diag_catalog.py`, `diagd.py`,
  `tests/test_diag_catalog.py` (new); `system/manager/process_config.py`; `AGENTS.md`.
- workspace: `tools/c3x-diag.py`, `tools/README.md` (reindex); memory `comma-3x-access` (one line on the channel).

## Out of scope (go to Next actions if wanted)

- Cancelling a queued request (expiry covers stale ones).
- Device-side signature checks (the user chose server token only).
- A UI page for the inbox.
- Pushing a "check inbox now" nudge over the websocket.
- Using the LAN host for large fetches at home.

## Steps (one commit each)

1. opcloud `diag.py` + install + one end-to-end test: an agent submits; a fake device polls, uploads a file, posts
   the result; the agent reads it back; an expired request is not offered; a bad token gets 401. Run with the README
   test command.
2. opcloud deploy: compose mount, then push main. The autoupdate restarts the container. Check `healthz`, plus a
   401 on `/agent/api/diag` without the token.
3. sunnypilot `diag_catalog.py` + `test_diag_catalog.py`: argv building, rejected args, path escapes, capping.
   Run with `tools/py.sh -m pytest`.
4. sunnypilot `diagd.py` + process_config. Push `suspi`.
5. `tools/c3x-diag.py` + reindex.
6. Rollout on the 3X (needs it online): `git fetch && git checkout` the new commit in `/data/openpilot`, then
   restart the manager. End to end: `c3x-diag exec uptime`, `c3x-diag fetch '/data/log/swaglog.*'`.
   Also check that a request made while the device is offline is run after it reconnects.
7. Docs: opcloud README/AGENTS, sunnypilot AGENTS, memory. One final commit per repo citing the step SHAs.

## Subagents

- Venice (`/venice-code`) drafts `diag.py` and `diagd.py` from this spec, with `drives.py`, `uploader.py` and
  `base.py` attached. I review and commit.
- `/venice-review` runs over both repos' diffs before done.
- I write the catalog, the tests and the CLI myself. They are short, and briefing a cold model would cost about as
  much as writing them.

## Tool budget

About 70 tool calls:

| Step | Calls | Step | Calls |
|---|---|---|---|
| 1 | ~15 | 5 | ~6 |
| 2 | ~5 | 6 | ~12 |
| 3 | ~8 | 7 | ~8 |
| 4 | ~10 | review | ~6 |

Venice gets at most 2 retries per module. Going well past that means I am missing something; I stop and say so.

## Potential blockers

1. **The 3X is reachable only while the van is powered.** Steps 1-5 don't need it. Step 6 waits for the device;
   until then the feature is "built, rollout pending", the same as earlier sunnylink work.
2. **Whitelisted commands may not run as `comma` on AGNOS.** `sudo dmesg` may need a tty or password, and
   `journalctl` may be unreadable without the `systemd-journal` group. An entry that fails on the device is fixed
   or dropped during step 6, not worked around.

## Done when

- An agent in this container queues an `exec` and a `fetch` while the 3X is offline. The 3X runs both after it
  reconnects. `c3x-diag wait` prints the output and saves the fetched file under
  `/workspace/work/opcloud/data/diag/<id>/files/`.
- The opcloud test passes, the catalog tests pass, and both repos and the AGENTS.md files are pushed.
