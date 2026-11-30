# Plan: self-hosted sunnylink endpoint at op.cashewbucket.dev (remote settings)

## Context

sunnylink is sunnypilot's cloud: a device registers its comma keypair, then `sunnylinkd` keeps a websocket open
over which the server sends JSON-RPC calls (`getParamsMetadata`, `getParams`, `saveParams`, …). In this fork
`manage_sunnylinkd` is commented out (`3699932e5`), so nothing talks to the device remotely. The user wants their
own endpoint instead of sunnypilot's servers, first for **remote settings** only, hosted **on Daystrom**, with the
web UI behind **Cloudflare Access**, at `op.cashewbucket.dev`.

Device side needs almost nothing: both hosts are env vars already
(`sunnylink/api.py:14` `SUNNYLINK_API_HOST`, `sunnylink/athena/sunnylinkd.py:38` `SUNNYLINK_ATHENA_HOST`; the WS
URI is used as-is, `sunnylinkd.py:286`). The work is the server.

Facts checked this session:
- Device (192.168.1.247) runs `/data/builds/sunnypilot` at `e193835`, `SunnylinkEnabled=0`,
  `SunnylinkDongleId=4f6c2ffb2bba841a` (registered with sunnypilot's server), `DongleId=1195ba9026894524`,
  key `/persist/comma/id_rsa` (RS256).
- Registration is skipped while `SunnylinkDongleId` is set (`api.py:77`), so the device must have it cleared once
  to register with our server.
- Cloudflare: `/workspace/secrets/cf-tokens/api-token.txt` can read/write DNS for `cashewbucket.dev`, the
  `Daystrom` tunnel's remote config (ingress currently: invite/request/ef/eliteforcerecon/thumbs →
  `100.85.12.100:<port>`), and Access apps (team `suspi.cloudflareaccess.com`, one-time-PIN IdP, existing app
  `replay.piezachan.wedding` with an email allow policy to copy). No `op.cashewbucket.dev` record exists.
- Port 1391 is free on Daystrom.

## Decisions

- **New repo `suspi/opcloud`** (private, `/workspace/repos/opcloud`), not inside the 2 GB sunnypilot tree, so the
  auto-updater deploys a small checkout.
- **Python + aiohttp + PyJWT[crypto]** in its own container image (deps in its Dockerfile; not the admin image).
  One `server.py` (~300 lines), one `static/index.html` (vanilla JS), SQLite file for device keys
  (`/data/opcloud.db` on a volume). Container port 1391, compose with autoupdate labels.
- **Endpoints**
  - `POST /v2/pilotauth/` — query params as `api.py:100` sends them. Verify `register_token` with the sent
    `public_key`; accept only `comma_dongle_id` in env `ALLOWED_COMMA_DONGLE_IDS` (=`1195ba9026894524`); store
    key; return `{"device_id": sha256(pubkey)[:16]}` (idempotent, re-register of same key returns same id).
  - `GET /device/<id>/roles`, `/device/<id>/users` → `[]` (stops `SunnylinkState` 404 noise; cosmetic).
  - `GET /ws` — device websocket. `Authorization: Bearer <jwt>`; verify against stored key for `identity`.
    Messages: a device **call** (`forwardLogs`, `storeStats`) gets `{"result":{"success":true}}` and is dropped;
    a **response** resolves the pending future by `id`.
  - `/ui/` (page) and `/ui/api/devices`, `/ui/api/<id>/rpc` — UI sends `{method, params}`; server forwards to the
    device WS and awaits the reply (15 s timeout). **Method allowlist**: `getParamsMetadata`, `getParams`,
    `saveParams`, `getVersion`, `getMessage` (service `deviceState` only). No `startLocalProxy`.
  - **Server-side drive guard**: before forwarding `saveParams`, call `getMessage deviceState`; refuse if
    `started`. (The device's `saveParams` has no onroad check, `sunnylinkd.py:238`.)
- **Web UI**: render `getParamsMetadata` (gzip+base64 → `DecompressionStream`), panels → sections → items, widgets
  `toggle`/`multiple_button`/`option`/`info`; values from `getParams`; evaluate the rule types listed in
  `sunnylink/docs/README.md` (`offroad_only`, `not_engaged`, `capability`, `param`, `param_compare`, `not`,
  `any`, `all`) to grey out rows; `blocked` items read-only; save sends one `saveParams`.
- **Cloudflare**: DNS `op` CNAME → `<tunnel-id>.cfargotunnel.com` (proxied); add ingress
  `op.cashewbucket.dev → http://100.85.12.100:1391` before the catch-all (save current config to
  `/workspace/work/opcloud/tunnel-config-before.json` first); Access self-hosted app on
  `op.cashewbucket.dev/ui` with the same email allow policy as the wedding app. Device paths stay public, JWT-gated.
- **Device (sunnypilot repo)**: `launch_env.sh` exports `SUNNYLINK_API_HOST=https://op.cashewbucket.dev` and
  `SUNNYLINK_ATHENA_HOST=wss://op.cashewbucket.dev/ws`; uncomment `manage_sunnylinkd` in
  `system/manager/process_config.py:170` (athenad stays off). Once on the device: `SunnylinkEnabled=1`, remove
  `SunnylinkDongleId` (old value saved to `/workspace/work/opcloud/device-params-before.txt`).
- Uploader, backups, SSH tunnel, pairing QR (`API_HOST/sso`): **out of scope**.

## Steps (one commit each)

1. **opcloud server + test** — `server.py`, `Dockerfile`, `compose.yaml`, `README.md`, `AGENTS.md`,
   `test_server.py` (one test: generate an EC key, register, open the WS as a fake device that answers
   `getParams`, call `/ui/api/<id>/rpc`, assert the round trip and that `saveParams` is refused while
   `started`). Venice drafts `server.py` and the test from this spec; I check and commit.
2. **Web UI** — `static/index.html`. Venice drafts from the schema shape (`settings_ui.json` top keys
   `panels`, `vehicle_settings`) and the rule table.
3. **Deploy on Daystrom** — build, run on 1391, register autoupdate labels per
   `/workspace/repos/claude-rescue/autoupdate/AGENTS.md`.
4. **Cloudflare** — DNS, tunnel ingress, Access app (API with `api-token.txt`; undo = restore saved config,
   delete record/app).
5. **sunnypilot device change** — `launch_env.sh` + `process_config.py`, commit, push main.
6. **Device rollout** — SSH: save params, `git fetch && git checkout origin/main` in `/data/builds/sunnypilot`,
   set params, reboot **only if offroad** (`/data/params/d/IsOnroad` not 1), else leave for the user.
7. **AGENTS.md** (both repos) citing step SHAs.

Tool budget: ~10 calls per step, ≤2 Venice drafts per file, 1 retry; over that I stop and report.

## Verification

- Step 1: `python -m pytest test_server.py -v` inside the opcloud image.
- Step 4: `curl -s -o /dev/null -w '%{http_code}' https://op.cashewbucket.dev/ui/` → 302 to Access;
  `POST /v2/pilotauth/` without a valid token → 4xx.
- Step 6 end-to-end: server log shows registration + WS connect for the device; open
  `https://op.cashewbucket.dev/ui/` in the browser, panels render with current values; flip a harmless toggle
  (e.g. `QuietMode`) and confirm on the device with `cat /data/params/d/QuietMode`, then flip it back.
  Device sidebar shows sunnylink online (`LastSunnylinkPingTime` updating).

## Done when

The device keeps a WS to op.cashewbucket.dev, the Access-protected page shows and edits its settings, saves are
refused while driving, and nothing else on the device changed.
