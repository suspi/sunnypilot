import pytest

from openpilot.sunnypilot.sunnylink.upload_tiers import (
  HOME,
  TETHERED,
  UNMETERED,
  allowed,
  priority,
  tier,
)


class TestTier:
  def test_truth_table(self):
    assert tier(metered=True, home=True) == HOME
    assert tier(metered=True, home=False) == TETHERED
    assert tier(metered=False, home=True) == HOME
    assert tier(metered=False, home=False) == UNMETERED


class TestAllowed:
  def test_table(self):
    # (tier, logdir, name, expected)
    cases = [
      # crash/ and boot/ files: every tier
      (TETHERED, "crash", "rlog.zst", True),
      (UNMETERED, "crash", "qcamera.ts", True),
      (HOME, "boot", "rlog", True),
      (TETHERED, "boot", "qlog.zst", True),

      # qlog / qlog.zst: every tier
      (TETHERED, "2026-12-05--21-00-00--3", "qlog", True),
      (UNMETERED, "2026-12-05--21-00-00--3", "qlog", True),
      (HOME, "2026-12-05--21-00-00--3", "qlog", True),
      (TETHERED, "00000012--abcdef0123--3", "qlog.zst", True),
      (UNMETERED, "00000012--abcdef0123--3", "qlog.zst", True),
      (HOME, "00000012--abcdef0123--3", "qlog.zst", True),

      # rlog.zst: unmetered and home only
      (TETHERED, "2026-12-05--21-00-00--3", "rlog.zst", False),
      (UNMETERED, "2026-12-05--21-00-00--3", "rlog.zst", True),
      (HOME, "2026-12-05--21-00-00--3", "rlog.zst", True),

      # qcamera.ts (low-res): unmetered and home only
      (TETHERED, "2026-12-05--21-00-00--3", "qcamera.ts", False),
      (UNMETERED, "2026-12-05--21-00-00--3", "qcamera.ts", True),
      (HOME, "2026-12-05--21-00-00--3", "qcamera.ts", True),

      # fcamera.hevc: home only
      (TETHERED, "00000012--abcdef0123--3", "fcamera.hevc", False),
      (UNMETERED, "00000012--abcdef0123--3", "fcamera.hevc", False),
      (HOME, "00000012--abcdef0123--3", "fcamera.hevc", True),

      # *.lock: never allowed outside crash/boot
      (TETHERED, "2026-12-05--21-00-00--3", "x.lock", False),
      (UNMETERED, "2026-12-05--21-00-00--3", "x.lock", False),
      (HOME, "2026-12-05--21-00-00--3", "x.lock", False),
    ]

    for t, logdir, name, expected in cases:
      assert allowed(t, logdir, name) is expected, (t, logdir, name)

  def test_unknown_names_home_only(self):
    assert allowed(TETHERED, "2026-12-05--21-00-00--3", "foo") is False
    assert allowed(UNMETERED, "2026-12-05--21-00-00--3", "foo") is False
    assert allowed(HOME, "2026-12-05--21-00-00--3", "foo") is True
    assert allowed(HOME, "2026-12-05--21-00-00--3", "dcamera.hevc.lock") is False


class TestPriority:
  def test_ordering(self):
    logdir = "2026-12-05--21-00-00--3"
    order = [
      ("qlog", 1),
      ("qlog.zst", 1),
      ("rlog", 2),
      ("rlog.zst", 2),
      ("qcamera.ts", 3),
      ("fcamera.hevc", 4),
      ("ecamera.hevc", 5),
      ("dcamera.hevc", 6),
    ]
    for name, expected in order:
      assert priority(logdir, name) == expected

    values = [priority(logdir, name) for name, _ in order]
    assert values == sorted(values)

  def test_crash_boot_first(self):
    assert priority("crash", "rlog.zst") == 0
    assert priority("boot", "qcamera.ts") == 0
    assert priority("crash", "anything") < priority("2026-12-05--21-00-00--3", "qlog")

  def test_unknown_last(self):
    logdir = "2026-12-05--21-00-00--3"
    assert priority(logdir, "foo") == 9
    assert priority(logdir, "foo") > priority(logdir, "dcamera.hevc")
