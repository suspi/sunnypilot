# Plan: drive datastore on Daystrom, offloaded from the 3X by network tier

## Context

Today nothing from a drive leaves the 3X for our side. opcloud keeps only a `devices` table (`server.py` `init_db`)
and discards the device's `storeStats`/`forwardLogs` calls. Drives stay in `/data/media/0/realdata/` on the device
(`common/hardware/hw.py:21`). The device's `deleter` removes the oldest segments when free space drops below
5 GB or 10% (`system/loggerd/deleter.py:13-14`).

The device already has the machinery. `sunnylink_uploader` (`openpilot/sunnypilot/sunnylink/uploader.py`) asks
`SUNNYLINK_API_HOST`, which is opcloud already, for `GET device/<id>/upload_url/?path=<key>`, then PUTs the file
to the returned `{url, headers}` and marks it with the xattr `user.sunny.upload` (`:142-166, :214-220`). opcloud
doesn't implement that endpoint, and the uploader:
- runs only on unmetered networks (`sunnylink/utils.py:25-27`);
- picks only qlog, qcamera and crash/boot files (`:87-88, :129-140`).

The user wants every drive kept on Daystrom, offloaded in three tiers:

| Network (as the device sees it) | What uploads |
|---|---|
| Tethered: `deviceState.networkMetered` true (Wi-Fi marked metered in the 3X's network settings, `common/hardware/comma/hardware.py:216-234`), or the device's IPv4 address is in `SUNNYLINK_TETHER_SUBNETS` | non-video logs only: `qlog`, `crash/`, `boot/` |
| Other unmetered internet | the above + `rlog` + low-res `qcamera.ts` |
| Home LAN (opcloud reachable at its LAN address) | everything, including `qcamera.ts`, `fcamera.hevc`, `ecamera.hevc`, `dcamera.hevc`, sent over the LAN |

Storage: a new Unraid share `/mnt/user/openpilot`.

## Decisions

- **Server: opcloud** (suspi/opcloud). New module `drives.py`, installed from `create_app` the same way
  `ssh_proxy.install` is (no `from server import`, because `server.py` runs as `__main__`).
  - `GET /device/{id}/upload_url/?path=<key>`: device auth via the existing `auth_jwt_header(..., "JWT")`
    (`BaseApi` sends `Authorization: JWT <token>`, `common/api/base.py:58`). The key is validated against the
    device's naming (`<route>--<seg>/<file>` or `crash|boot/<file>`, no `..`). The reply is
    `{"url": "<scheme>://<request host>/upload/<id>/<key>?exp=..&sig=..", "headers": {}}`. The URL uses the host
    the device asked, so a LAN request gets a LAN PUT URL. The signature is HMAC-SHA256 over id, key and expiry
    (1 h), with the secret from `UPLOAD_SECRET_FILE` (generated once into the data volume).
  - `PUT /upload/{id}/{key}`: check the signature, stream the body (no full read into memory; the container cap
    is 256 MB) to `/drives/<id>/<key>.part`, fsync, rename, return 200. A repeat PUT overwrites.
  - `GET /lan-hello` → `{"service": "opcloud"}`, the device's home check.
  - compose: mount `/mnt/user/openpilot:/drives`.
- **Device: suspi/sunnypilot**, branch `suspi`.
  - New pure module `openpilot/sunnypilot/sunnylink/upload_tiers.py`:
    `tier(metered: bool, home: bool) -> "tethered" | "unmetered" | "home"`, and
    `allowed(tier, logdir, name) -> bool`, which applies the table above.
  - `sunnylink/uploader.py`:
    - `list_upload_files`/`next_file_to_upload` take the tier and offer every allowed file, in priority order
      crash/boot < qlog < rlog < qcamera < full cameras (replacing the qlog/qcamera-only pick).
    - At home, the upload URL is requested from `SUNNYLINK_LAN_HOST` (a second `SunnylinkApi` instance with
      `api_host` set to it).
    - The home check is `GET <SUNNYLINK_LAN_HOST>/lan-hello`, 2 s timeout, cached 60 s.
    - `MAX_UPLOAD_SIZES` stays.
  - `sunnylink/utils.py` `use_sunnylink_uploader`: drop the `not NetworkMetered` gate, so tethered uploads run
    (limited by the tier).
  - `launch_env.sh`: `SUNNYLINK_LAN_HOST=http://192.168.1.111:1391`.
  - On the device: `EnableSunnylinkUploader=1` (its Settings toggle exists, `ui/sunnypilot/layouts/settings/sunnylink.py:181`).
- **Decided (2026-12-06):** tethering is detected by IP address, not by SSID. The home Wi-Fi and the phone hotspot
  share the SSID `TSSEN`, so a per-SSID metered flag cannot tell them apart. `launch_env.sh` sets
  `SUNNYLINK_TETHER_SUBNETS` (comma-separated CIDRs, first `10.113.146.0/24`, the hotspot's subnet on 2026-12-06);
  the uploader treats an address inside one of them as metered, checked with the home check (60 s cache). The
  user chose a listed subnet over "every non-home address is tethered"; if the phone picks a new hotspot subnet,
  add it to the list.
- **Decided (2026-12-05):** the "other unmetered internet" tier also uploads the low-res `qcamera.ts`; full-res
  video stays home-only.

## Files

- suspi/opcloud: `drives.py` (new), `server.py` (install call, env), `compose.yaml` (mount, env), `test_server.py`
  (one test: upload_url → PUT → file on disk; bad signature 403; `../` key 400), `README.md`, `AGENTS.md`.
- suspi/sunnypilot: `openpilot/sunnypilot/sunnylink/upload_tiers.py` (new) + `tests/test_upload_tiers.py`,
  `sunnylink/uploader.py`, `sunnylink/utils.py`, `launch_env.sh`, `AGENTS.md`.
- Unraid: the `openpilot` share, created in the Unraid web UI (browser; I ask you to log in if the browser isn't).

## Out of scope

A web view for browsing or replaying drives; deleting drives from the device after offload (the deleter keeps
doing its job); the stock comma `uploader` (it uses your comma dongle id with comma's API,
`system/loggerd/uploader.py:141`: whether it uploads today gets checked and reported, not changed); retention on
Daystrom; the `ws_proxy_recv` fix.

## Implementation (one commit each)

1. Create the `openpilot` share in the Unraid web UI.
2. opcloud `drives.py` + wiring + test; pytest green in `opcloud-runtime`. **Venice** (`ask-venice.sh`) drafts
   `drives.py` and the test from this spec; I review, fit and commit.
3. opcloud compose mount/env + docs; push, `docker compose up -d`, curl `/lan-hello` from the LAN.
4. sunnypilot `upload_tiers.py` + test (Venice drafts both), the uploader/utils/launch_env changes (by me: small
   edits to existing code); push.
5. Device rollout when the 3X is online (through the SSH proxy):
   - record the current params and commit (revert = `git checkout 4cdefa1`);
   - check out the new commit (Python and shell only, so no rebuild);
   - set `EnableSunnylinkUploader=1`;
   - reboot only if offroad.
6. AGENTS.md in both repos, citing the step SHAs.

Tool budget: about 8 calls per step, about 10 for step 5; at most 2 Venice drafts per file, 1 retry, 9router on a
second wrong draft. Over that, I stop and report.

## Potential blockers

1. **Cloudflare request-body limit** on the remote path (100 MB per request on the Free plan, from memory and
   unverified for this account). rlog.zst per one-minute segment should be far below it, but that is an estimate,
   not measured. If an upload is refused, it is logged as `upload_failed` and retried at home over the LAN.
2. **The Unraid share needs the web UI with a logged-in browser.** If the browser isn't logged in, I stop at step
   1 and ask you to log in (or create the share).
- Also: the 3X is offline now (van off since 21:28), so steps 5 and on wait for it.

## Verification / done when

- opcloud pytest passes (existing 2 tests + the upload test).
- sunnypilot `test_upload_tiers.py` passes on the device venv (`/usr/local/venv/bin/python -m pytest`).
- `curl http://192.168.1.111:1391/lan-hello` → `{"service": "opcloud"}`.
- On the device, at home: `/mnt/user/openpilot/2b289e178932856e/<route>--<seg>/` fills with `qlog.zst`, `rlog.zst`
  and the `.hevc`/`.ts` files; the swaglog shows `upload_success` events; sizes match the device's files.
- The tethered and unmetered-away tiers are checked by running `allowed()` in the test (no drive needed).
  The first real tethered drive confirms that only qlog/crash/boot arrive.
