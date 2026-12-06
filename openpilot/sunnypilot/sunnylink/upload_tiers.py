"""Offload upload tiers for suspi's sunnylink uploader.

This module defines the network-tier policy used by suspi's offload
uploader: on a tethered (metered) connection only non-video logs are sent,
on any other unmetered connection rlog and the low-res qcamera are added, and on the
home LAN everything in the log directory is fair game.
"""

import ipaddress

TETHERED = "tethered"
UNMETERED = "unmetered"
HOME = "home"

_VIDEO_NAMES = frozenset((
    "qcamera.ts",
    "fcamera.hevc",
    "ecamera.hevc",
    "dcamera.hevc",
))

_SPECIAL_LOGDIRS = frozenset(("crash", "boot"))


def tier(metered: bool, home: bool) -> str:
  """Resolve the current upload tier; home wins over metered."""
  if home:
    return HOME
  if metered:
    return TETHERED
  return UNMETERED


def parse_subnets(spec: str) -> list[ipaddress.IPv4Network]:
  """Comma-separated CIDRs (SUNNYLINK_TETHER_SUBNETS) -> networks; blank entries are skipped."""
  return [ipaddress.IPv4Network(part.strip(), strict=False) for part in spec.split(",") if part.strip()]


def in_subnets(address: str, subnets: list[ipaddress.IPv4Network]) -> bool:
  """Whether an IPv4 address lies in one of the subnets. The home Wi-Fi and the phone hotspot share an SSID,
  so tethering is told apart by the address the hotspot hands out."""
  try:
    ip = ipaddress.IPv4Address(address)
  except ValueError:
    return False
  return any(ip in net for net in subnets)


def allowed(tier: str, logdir: str, name: str) -> bool:
  """Whether a file may be uploaded at the given tier."""
  if logdir in _SPECIAL_LOGDIRS:
    return True

  if name in ("qlog", "qlog.zst"):
    return True

  if name in ("rlog", "rlog.zst"):
    return tier in (UNMETERED, HOME)

  if name == "qcamera.ts":
    return tier in (UNMETERED, HOME)

  if name in _VIDEO_NAMES:
    return tier == HOME

  if name.endswith(".lock"):
    return False

  return tier == HOME


def priority(logdir: str, name: str) -> int:
  """Upload priority; lower values upload first."""
  if logdir in _SPECIAL_LOGDIRS:
    return 0

  if name in ("qlog", "qlog.zst"):
    return 1
  if name in ("rlog", "rlog.zst"):
    return 2
  if name == "qcamera.ts":
    return 3
  if name == "fcamera.hevc":
    return 4
  if name == "ecamera.hevc":
    return 5
  if name == "dcamera.hevc":
    return 6
  return 9
