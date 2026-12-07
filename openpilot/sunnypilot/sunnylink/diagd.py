#!/usr/bin/env python3
"""suspi: sunnylink_diagd -- store-and-forward diagnostics for opcloud's inbox.

Polls opcloud's diag inbox when there is a network, persists each request under
DIAG_ROOT, runs it, persists the result, and uploads results whenever it can.
The van has no battery, so every step is crash-safe: a request is persisted
before it runs, an interrupted run is marked as such on startup, and uploads
resume from per-file acks after a power cut.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time

import requests

from openpilot.cereal import log
import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.sunnylink.api import SunnylinkApi
from openpilot.sunnypilot.sunnylink import diag_catalog

NetworkType = log.DeviceState.NetworkType

POLL_S = 30
NO_NETWORK_POLL_S = 60
PRUNE_AGE_S = 7 * 86400
STALE_AGE_S = 30 * 86400
DISK_BUDGET = 1e9  # keep at most ~1 GB of local diag state
DIAG_ROOT = os.getenv("DIAG_ROOT", "/data/diag")
REQ_ID_RE = re.compile(r"^[0-9a-f]{32}$")
force_wifi = os.getenv("FORCEWIFI") is not None


def atomic_write_json(path: str, obj) -> None:
  tmp = path + ".tmp"
  with open(tmp, "w") as f:
    json.dump(obj, f)
    f.flush()
    os.fsync(f.fileno())
  os.replace(tmp, path)


def touch(path: str) -> None:
  fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o644)
  os.fsync(fd)
  os.close(fd)


def req_dirs():
  """Validated request dirs in DIAG_ROOT; anything else on disk is ignored."""
  if not os.path.isdir(DIAG_ROOT):
    return []
  out = []
  for req_id in os.listdir(DIAG_ROOT):
    if REQ_ID_RE.match(req_id) and os.path.isdir(os.path.join(DIAG_ROOT, req_id)):
      out.append(req_id)
  return out


def recover() -> None:
  # a power cut mid-run leaves a request dir without result.json (even without request.json, if it hit
  # between makedirs and the write); mark it so the agent knows why there is no output
  for req_id in req_dirs():
    d = os.path.join(DIAG_ROOT, req_id)
    if not os.path.isfile(os.path.join(d, "result.json")):
      try:
        atomic_write_json(os.path.join(d, "result.json"), {
          "status": "interrupted",
          "note": "device lost power or diagd restarted while this ran",
        })
      except OSError:
        cloudlog.exception("diagd recover failed for %s", req_id)


def run_request(request: dict) -> dict:
  result = {"status": "ok", "started_at": time.time()}
  if time.time() > request.get("expires_at", 0):
    result["status"] = "expired"
    result["finished_at"] = time.time()
    return result

  kind = request.get("kind")
  body = request.get("body") or {}
  try:
    if kind == "exec":
      try:
        argv = diag_catalog.build_argv(body["command"], body.get("args"))
        timeout = diag_catalog.timeout_s(body.get("timeout_s"))
      except (KeyError, ValueError) as e:
        result["status"], result["error"] = "error", str(e)
      else:
        result["argv"] = argv
        start = time.monotonic()
        try:
          p = subprocess.run(argv, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
          result["exit_code"] = p.returncode
          result["stdout"], result["stdout_truncated"] = diag_catalog.tail_bytes(p.stdout)
          result["stderr"], result["stderr_truncated"] = diag_catalog.tail_bytes(p.stderr)
        except subprocess.TimeoutExpired as e:
          result["status"], result["error"] = "error", "timeout"
          result["stdout"], result["stdout_truncated"] = diag_catalog.tail_bytes(e.stdout or b"")
          result["stderr"], result["stderr_truncated"] = diag_catalog.tail_bytes(e.stderr or b"")
        result["duration_s"] = time.monotonic() - start
    elif kind == "fetch":
      try:
        files, skipped = diag_catalog.resolve_fetch(body["paths"], body.get("max_bytes"))
      except ValueError as e:
        result["status"], result["error"] = "error", str(e)
      else:
        files_dir = os.path.join(DIAG_ROOT, request["id"], "files")
        os.makedirs(files_dir, exist_ok=True)
        out_files = []
        for name, real, size in files:
          try:
            # copy, never hardlink: the deleter may remove the original at any moment. Copy to a dotted
            # .part name first, so a power cut mid-copy never leaves a short file that gets uploaded.
            dest = os.path.join(files_dir, name)
            shutil.copyfile(real, os.path.join(files_dir, "." + name + ".part"))
            os.replace(os.path.join(files_dir, "." + name + ".part"), dest)
            out_files.append({"name": name, "path": real, "bytes": size})
          except OSError as e:
            skipped.append({"path": real, "reason": str(e)})
        result["files"], result["skipped"] = out_files, skipped
    else:
      result["status"], result["error"] = "error", f"unknown kind {kind!r}"
  except Exception:
    cloudlog.exception("diagd run_request failed for %s", request.get("id"))
    result["status"], result["error"] = "error", "internal error"

  result["finished_at"] = time.time()
  return result


def upload_one(api: SunnylinkApi, dongle_id: str, req_id: str, d: str) -> bool:
  token = api.get_token()

  acked = set()
  try:
    with open(os.path.join(d, "files_acked")) as f:
      acked = {line.strip() for line in f if line.strip()}
  except OSError:
    pass

  files_dir = os.path.join(d, "files")
  for name in sorted(os.listdir(files_dir)) if os.path.isdir(files_dir) else []:
    if name in acked or name.startswith("."):
      continue
    url = f"{api.api_host}/device/{dongle_id}/diag/{req_id}/files/{name}"
    with open(os.path.join(files_dir, name), "rb") as f:
      r = requests.put(url, data=f, headers={"Authorization": "JWT " + token}, timeout=(10, 300))
    if r.status_code == 404:
      return forget(d, req_id)
    if r.status_code != 200:
      cloudlog.event("diagd_file_upload_failed", req_id=req_id, name=name, code=r.status_code)
      return False
    with open(os.path.join(d, "files_acked"), "a") as f:
      f.write(name + "\n")
      f.flush()
      os.fsync(f.fileno())

  with open(os.path.join(d, "result.json")) as f:
    result = json.load(f)
  r = api.post(f"device/{dongle_id}/diag/{req_id}/result", json=result, timeout=30, access_token=token)
  if r is not None and r.status_code == 404:
    return forget(d, req_id)
  if r is None or r.status_code != 200:
    cloudlog.event("diagd_result_upload_failed", req_id=req_id, code=None if r is None else r.status_code)
    return False
  touch(os.path.join(d, "uploaded"))
  return True


def forget(d: str, req_id: str) -> bool:
  """opcloud no longer knows this request (its database was reset): mark it uploaded so it stops
  blocking newer results; prune() removes it later."""
  cloudlog.event("diagd_request_unknown_on_server", req_id=req_id)
  touch(os.path.join(d, "uploaded"))
  return True


def upload_pending(api: SunnylinkApi, dongle_id: str) -> None:
  pending = []
  for req_id in req_dirs():
    d = os.path.join(DIAG_ROOT, req_id)
    result = os.path.join(d, "result.json")
    if os.path.isfile(result) and not os.path.exists(os.path.join(d, "uploaded")):
      pending.append((os.path.getmtime(result), req_id, d))
  pending.sort()  # oldest first
  for _, req_id, d in pending:
    try:
      if not upload_one(api, dongle_id, req_id, d):
        break  # network trouble; retry the whole pass next loop
    except Exception:
      cloudlog.exception("diagd upload failed for %s", req_id)
      break


def poll_inbox(api: SunnylinkApi, dongle_id: str) -> None:
  r = api.get(f"device/{dongle_id}/diag/inbox", timeout=30, access_token=api.get_token())
  if r is None or r.status_code != 200:  # None: SunnylinkEnabled off == no connection
    return
  for request in r.json().get("requests", []):
    req_id = request.get("id", "")
    if not REQ_ID_RE.match(req_id):
      continue
    d = os.path.join(DIAG_ROOT, req_id)
    if os.path.isdir(d):
      continue  # ledger rule: a request already on disk is never run again
    if du() >= DISK_BUDGET:
      cloudlog.event("diagd_disk_budget_full", budget=DISK_BUDGET)
      return  # the rest waits until uploads drain and prune() frees space
    try:
      os.makedirs(d)
      # persist the request before running it, so a power cut mid-run is recoverable
      atomic_write_json(os.path.join(d, "request.json"), request)
      atomic_write_json(os.path.join(d, "result.json"), run_request(request))
      upload_pending(api, dongle_id)
    except Exception:
      cloudlog.exception("diagd failed handling request %s", req_id)


def du() -> int:
  total = 0
  for root, _, names in os.walk(DIAG_ROOT):
    for name in names:
      try:
        total += os.path.getsize(os.path.join(root, name))
      except OSError:
        pass
  return total


def prune() -> None:
  # results are on opcloud once uploaded; /data has ~11 GB free, so uploaded dirs go after a week. One that
  # never uploads (opcloud unreachable for a month) goes after 30 days, so it cannot hold the disk budget forever.
  now = time.time()
  for req_id in req_dirs():
    d = os.path.join(DIAG_ROOT, req_id)
    result = os.path.join(d, "result.json")
    if not os.path.isfile(result):
      continue
    age = now - os.path.getmtime(result)
    if age > STALE_AGE_S or (age > PRUNE_AGE_S and os.path.exists(os.path.join(d, "uploaded"))):
      shutil.rmtree(d, ignore_errors=True)


def main(exit_event: threading.Event | None = None) -> None:
  if exit_event is None:
    exit_event = threading.Event()

  params = Params()
  dongle_id = params.get("SunnylinkDongleId")
  if dongle_id is None:
    cloudlog.info("diagd missing dongle_id")
    raise Exception("diagd can't start without dongle id")

  api = SunnylinkApi(dongle_id)
  sm = messaging.SubMaster(['deviceState'])
  os.makedirs(DIAG_ROOT, exist_ok=True)
  recover()

  last_poll = 0.0
  while not exit_event.is_set():
    sm.update(0)
    network_type = sm['deviceState'].networkType if not force_wifi else NetworkType.wifi
    has_network = network_type != NetworkType.none
    interval = POLL_S if has_network else NO_NETWORK_POLL_S

    if has_network and time.monotonic() - last_poll >= interval:
      last_poll = time.monotonic()
      try:
        upload_pending(api, dongle_id)
        if du() < DISK_BUDGET:
          poll_inbox(api, dongle_id)
        prune()
      except Exception:
        cloudlog.exception("diagd loop iteration failed")

    # sleep in 1-second slices so exit_event stays responsive
    for _ in range(interval):
      if exit_event.is_set():
        break
      time.sleep(1)


if __name__ == "__main__":
  main()
