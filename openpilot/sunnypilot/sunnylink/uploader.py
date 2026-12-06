#!/usr/bin/env python3
import json
import os
import random
import requests
import socket
import threading
import time
import traceback
from collections.abc import Iterator

from openpilot.cereal import log
import openpilot.cereal.messaging as messaging
from openpilot.sunnypilot.sunnylink.api import SunnylinkApi
from openpilot.sunnypilot.sunnylink import upload_tiers
from openpilot.common.utils import get_upload_stream
from openpilot.common.params import Params
from openpilot.common.realtime import set_core_affinity
from openpilot.common.hardware.hw import Paths
from openpilot.system.loggerd.xattr_cache import getxattr, setxattr
from openpilot.common.swaglog import cloudlog

NetworkType = log.DeviceState.NetworkType
UPLOAD_ATTR_NAME = 'user.sunny.upload'
UPLOAD_ATTR_VALUE = b'1'

MAX_UPLOAD_SIZES = {
  "qlog": 25*1e6,  # can't be too restrictive here since we use qlogs to find
  # bugs, including ones that can cause massive log sizes
  "qcam": 5*1e6,
}

allow_sleep = bool(os.getenv("UPLOADER_SLEEP", "1"))
force_wifi = os.getenv("FORCEWIFI") is not None
fake_upload = os.getenv("FAKEUPLOAD") is not None
# suspi: opcloud on the home LAN. Reachable (GET /lan-hello) = home tier: everything uploads, over the LAN.
LAN_HOST = os.getenv("SUNNYLINK_LAN_HOST", "")
HOME_CHECK_S = 60
# suspi: phone-hotspot subnets. Home and hotspot share the SSID, so an address in one of these = tethered tier.
TETHER_SUBNETS = upload_tiers.parse_subnets(os.getenv("SUNNYLINK_TETHER_SUBNETS", ""))


def local_ipv4() -> str:
  """Source address of the default route (a UDP connect sends nothing); "" when there is no route."""
  try:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
      s.connect(("1.1.1.1", 80))
      return s.getsockname()[0]
  except OSError:
    return ""


class FakeRequest:
  def __init__(self):
    self.headers = {"Content-Length": "0"}


class FakeResponse:
  def __init__(self):
    self.status_code = 200
    self.request = FakeRequest()


def get_directory_sort(d: str) -> list[str]:
  # ensure old format is sorted sooner
  o = ["0", ] if d.startswith("2024-") else ["1", ]
  return o + [s.rjust(10, '0') for s in d.rsplit('--', 1)]

def listdir_by_creation(d: str) -> list[str]:
  if not os.path.isdir(d):
    return []

  try:
    paths = [f for f in os.listdir(d) if os.path.isdir(os.path.join(d, f))]
    paths = sorted(paths, key=get_directory_sort)
    return paths
  except OSError:
    cloudlog.exception("listdir_by_creation failed")
    return []

def clear_locks(root: str) -> None:
  for logdir in os.listdir(root):
    path = os.path.join(root, logdir)
    try:
      for fname in os.listdir(path):
        if fname.endswith(".lock"):
          os.unlink(os.path.join(path, fname))
    except OSError:
      cloudlog.exception("clear_locks failed")


class Uploader:
  def __init__(self, dongle_id: str, root: str):
    self.dongle_id = dongle_id
    self.api = SunnylinkApi(dongle_id)
    self.root = root

    self.params = Params()

    # stats for last successfully uploaded file
    self.last_filename = ""

    # suspi: what uploads depends on the network tier (upload_tiers.py), not on comma's qlog/qcamera-only pick
    self.lan_api = SunnylinkApi(dongle_id)
    self.lan_api.api_host = LAN_HOST
    self._home = False
    self._home_checked = -HOME_CHECK_S
    self._tethered = False
    self._tether_checked = -HOME_CHECK_S

  def at_home(self) -> bool:
    """opcloud answers on the LAN host. Cached for HOME_CHECK_S."""
    if not LAN_HOST:
      return False
    now = time.monotonic()
    if now - self._home_checked >= HOME_CHECK_S:
      self._home_checked = now
      try:
        r = requests.get(f"{LAN_HOST}/lan-hello", timeout=2)
        self._home = r.ok and r.json().get("service") == "opcloud"
      except Exception:
        self._home = False
    return self._home

  def on_tether_subnet(self) -> bool:
    """The device's address is in a SUNNYLINK_TETHER_SUBNETS subnet. Cached for HOME_CHECK_S."""
    if not TETHER_SUBNETS:
      return False
    now = time.monotonic()
    if now - self._tether_checked >= HOME_CHECK_S:
      self._tether_checked = now
      self._tethered = upload_tiers.in_subnets(local_ipv4(), TETHER_SUBNETS)
    return self._tethered

  def list_upload_files(self, tier: str) -> Iterator[tuple[str, str, str]]:
    for logdir in listdir_by_creation(self.root):
      path = os.path.join(self.root, logdir)
      try:
        names = os.listdir(path)
      except OSError:
        continue

      if any(name.endswith(".lock") for name in names):
        continue

      for name in names:
        if not upload_tiers.allowed(tier, logdir, name):
          continue
        key = os.path.join(logdir, name)
        fn = os.path.join(path, name)
        # skip files already uploaded
        try:
          is_uploaded = getxattr(fn, UPLOAD_ATTR_NAME) == UPLOAD_ATTR_VALUE
        except OSError:
          cloudlog.event("uploader_getxattr_failed", key=key, fn=fn)
          # deleter could have deleted, so skip
          continue
        if is_uploaded:
          continue

        yield name, key, fn

  def next_file_to_upload(self, tier: str) -> tuple[str, str, str] | None:
    # lowest priority first; ties keep creation order (oldest segment first)
    return min(self.list_upload_files(tier), key=lambda f: upload_tiers.priority(os.path.dirname(f[1]), f[0]), default=None)

  def do_upload(self, key: str, fn: str, home: bool = False):
    api = self.lan_api if home else self.api
    url_resp = api.get(
      f"device/{self.dongle_id}/upload_url/",
      timeout=10,
      path=key,
      access_token=api.get_token(),
    )
    if url_resp.status_code == 412:
      return url_resp

    url_resp_json = json.loads(url_resp.text)
    url = url_resp_json['url']
    headers = url_resp_json['headers']
    cloudlog.debug("sunnylink upload_url %s | Headers: %s", url, headers)

    if fake_upload:
      return FakeResponse()

    stream = None
    try:
      compress = key.endswith('.zst') and not fn.endswith('.zst')
      stream, _ = get_upload_stream(fn, compress)
      response = requests.put(url, data=stream, headers=headers, timeout=10)
      return response
    finally:
      if stream:
        stream.close()

  def upload(self, name: str, key: str, fn: str, network_type: int, metered: bool, home: bool = False) -> bool:
    try:
      sz = os.path.getsize(fn)
    except OSError:
      cloudlog.exception("upload: getsize failed")
      return False

    cloudlog.event("upload_start", key=key, fn=fn, sz=sz, network_type=network_type, metered=metered)

    if sz == 0:
      # tag files of 0 size as uploaded
      success = True
    elif name in MAX_UPLOAD_SIZES and sz > MAX_UPLOAD_SIZES[name]:
      cloudlog.event("uploader_too_large", key=key, fn=fn, sz=sz)
      success = True
    else:
      start_time = time.monotonic()

      stat = None
      last_exc = None
      try:
        stat = self.do_upload(key, fn, home)
      except Exception as e:
        last_exc = (e, traceback.format_exc())

      if stat is not None and stat.status_code in (200, 201, 412):
        self.last_filename = fn
        dt = time.monotonic() - start_time
        if stat.status_code == 412:
          cloudlog.event("upload_ignored", key=key, fn=fn, sz=sz, network_type=network_type, metered=metered)
        else:
          content_length = int(stat.request.headers.get("Content-Length", 0))
          speed = (content_length / 1e6) / dt
          cloudlog.event("upload_success", key=key, fn=fn, sz=sz, content_length=content_length,
                         network_type=network_type, metered=metered, speed=speed)
        success = True
      elif stat is not None:  # 401, 403... Not sure why they were up to begin with
        success = False
        cloudlog.event("upload_failed with content", stat=stat, exc=last_exc, key=key, fn=fn, sz=sz, network_type=network_type, metered=metered,
                       error=stat.content.decode("utf-8"))
      else:
        success = False
        cloudlog.event("upload_failed", stat=stat, exc=last_exc, key=key, fn=fn, sz=sz, network_type=network_type, metered=metered)

    if success:
      # tag file as uploaded
      try:
        setxattr(fn, UPLOAD_ATTR_NAME, UPLOAD_ATTR_VALUE)
      except OSError:
        cloudlog.event("uploader_setxattr_failed", exc=last_exc, key=key, fn=fn, sz=sz)

    return success


  def step(self, network_type: int, metered: bool) -> bool | None:
    home = self.at_home()
    metered = metered or self.on_tether_subnet()
    d = self.next_file_to_upload(upload_tiers.tier(metered, home))
    if d is None:
      return None

    name, key, fn = d

    # qlogs and bootlogs need to be compressed before uploading
    if key.endswith(('qlog', 'rlog')) or (key.startswith('boot/') and not key.endswith('.zst')):
      key += ".zst"

    return self.upload(name, key, fn, network_type, metered, home)


def main(exit_event: threading.Event | None = None) -> None:
  if exit_event is None:
    exit_event = threading.Event()

  try:
    set_core_affinity([0, 1, 2, 3])
  except Exception:
    cloudlog.exception("failed to set core affinity")

  clear_locks(Paths.log_root())

  params = Params()
  dongle_id = params.get("SunnylinkDongleId")

  if dongle_id is None:
    cloudlog.info("uploader missing dongle_id")
    raise Exception("uploader can't start without dongle id")

  sm = messaging.SubMaster(['deviceState'])
  uploader = Uploader(dongle_id, Paths.log_root())

  backoff = 0.1
  while not exit_event.is_set():
    sm.update(0)
    offroad = params.get_bool("IsOffroad")
    network_type = sm['deviceState'].networkType if not force_wifi else NetworkType.wifi
    if network_type == NetworkType.none:
      if allow_sleep:
        time.sleep(60 if offroad else 5)
      continue

    success = uploader.step(sm['deviceState'].networkType.raw, sm['deviceState'].networkMetered)
    if success is None:
      backoff = 60 if offroad else 5
    elif success:
      backoff = 0.1
    else:
      cloudlog.info("upload backoff %r", backoff)
      backoff = min(backoff*2, 120)
    if allow_sleep:
      time.sleep(backoff + random.uniform(0, backoff))


if __name__ == "__main__":
  main()
