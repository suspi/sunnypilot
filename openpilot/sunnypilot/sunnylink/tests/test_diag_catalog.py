import os

import pytest

from openpilot.sunnypilot.sunnylink import diag_catalog as dc


class TestBuildArgv:
  def test_entries_build_under_nice(self):
    assert dc.build_argv("df") == dc.NICE + ["df", "-h"]
    assert dc.build_argv("journal", {"lines": 50, "unit": "comma.service"})[-6:] == \
      ["journalctl", "--no-pager", "-n", "50", "-u", "comma.service"]
    assert dc.build_argv("param", {"name": "SunnylinkEnabled"})[-1] == "/data/params/d/SunnylinkEnabled"

  @pytest.mark.parametrize("command,args", [
    ("rm", {}),                                    # not in the catalog
    ("df", {"x": 1}),                              # no-arg entry given args
    ("journal", {"unit": "a; rm -rf /"}),          # shell metacharacters
    ("journal", {"lines": 10**6}),                 # over the cap
    ("journal", {"lines": True}),
    ("param", {"name": "../../etc/shadow"}),
    ("ls", {"path": "/etc"}),
    ("ls", {"path": "/data/log/../../etc"}),
    ("df", "nope"),
  ])
  def test_rejected(self, command, args):
    with pytest.raises(ValueError):
      dc.build_argv(command, args)

  def test_timeout(self):
    assert dc.timeout_s(None) == dc.DEFAULT_TIMEOUT_S
    with pytest.raises(ValueError):
      dc.timeout_s(dc.MAX_TIMEOUT_S + 1)


class TestFetch:
  def test_globs_caps_and_escapes(self, tmp_path):
    root = tmp_path / "log"
    root.mkdir()
    (root / "swaglog.1").write_bytes(b"a" * 10)
    (root / "swaglog.2").write_bytes(b"b" * 10)
    (root / "big").write_bytes(b"c" * 30)
    for i, name in enumerate(("swaglog.1", "swaglog.2", "big")):
      os.utime(root / name, (1000 + i, 1000 + i))
    outside = tmp_path / "secret"
    outside.write_text("x")
    os.symlink(outside, root / "link")
    roots = (str(root) + "/",)

    files, skipped = dc.resolve_fetch([str(root / "swaglog.*"), str(root / "big")], max_bytes=25, roots=roots, files=())
    assert [f[2] for f in files] == [10, 10]
    assert [s["path"] for s in skipped] == [str(root / "big")]
    assert [f[0] for f in files] == ["log__swaglog.2", "log__swaglog.1"]  # newest first

    with pytest.raises(ValueError):
      dc.resolve_fetch([str(tmp_path / "secret")], roots=roots, files=())
    with pytest.raises(ValueError):
      dc.resolve_fetch([str(root / "link")], roots=roots, files=())

  def test_file_cap_keeps_newest_and_summarizes(self, tmp_path, monkeypatch):
    monkeypatch.setattr(dc, "MAX_FETCH_FILES", 2)
    for i in range(5):
      (tmp_path / f"f{i}").write_bytes(b"x")
      os.utime(tmp_path / f"f{i}", (1000 + i, 1000 + i))
    files, skipped = dc.resolve_fetch([str(tmp_path / "f*")], roots=(str(tmp_path) + "/",), files=())
    assert [f[0].split("__")[-1] for f in files] == ["f4", "f3"]
    assert len(skipped) == 1 and skipped[0]["path"].startswith("3 older files")

    files, skipped = dc.resolve_fetch([str(tmp_path / "f*")], max_bytes=3, roots=(str(tmp_path) + "/",), files=())
    assert len(files) == 2  # MAX_FETCH_FILES (2) hit first
    monkeypatch.setattr(dc, "MAX_FETCH_FILES", 200)
    files, skipped = dc.resolve_fetch([str(tmp_path / "f*")], max_bytes=3, roots=(str(tmp_path) + "/",), files=())
    assert [f[0].split("__")[-1] for f in files] == ["f4", "f3", "f2"]
    assert skipped == [{"path": f"2 older files, newest {tmp_path / 'f1'}", "reason": "over the request's max_bytes"}]

  def test_tail_bytes(self):
    assert dc.tail_bytes(b"abcdef", 3) == ("def", True)
    assert dc.tail_bytes(b"ab", 3) == ("ab", False)
