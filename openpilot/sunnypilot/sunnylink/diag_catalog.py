"""suspi: the whitelist behind sunnylink_diagd (opcloud's diagnostics inbox).

An agent's `exec` request names an entry here and passes arguments; it can never send a shell string. Each
entry builds a fixed argv from validated arguments. `fetch` requests may only read files under FETCH_ROOTS.

Pure module (no openpilot imports), so the tests run anywhere. Adding a command is one entry in CATALOG.
"""
import glob
import os
import re

NICE = ["nice", "-n", "19", "ionice", "-c3"]
DEFAULT_TIMEOUT_S = 60
MAX_TIMEOUT_S = 600
OUTPUT_CAP = 1024 * 1024          # keep the last 1 MB of stdout and of stderr
FILE_CAP = 90 * 1000 * 1000       # Cloudflare refuses request bodies over 100 MB
DEFAULT_FETCH_CAP = 200 * 1000 * 1000
MAX_FETCH_FILES = 200

FETCH_ROOTS = ("/data/log/", "/data/media/0/realdata/", "/data/community/crashes/")
FETCH_FILES = ("/data/scons_lock_cleanup.log",)

UNIT_RE = re.compile(r"^[\w@.-]{1,64}$")
PARAM_RE = re.compile(r"^\w{1,64}$")


def _lines(args, default=200, maximum=5000) -> str:
  n = args.get("lines", default)
  if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= maximum:
    raise ValueError(f"lines must be an integer 1..{maximum}")
  return str(n)


def _no_args(build):
  def wrapped(args):
    if args:
      raise ValueError(f"takes no arguments, got {sorted(args)}")
    return build()
  return wrapped


def _dmesg(args):
  return ["sh", "-c", 'sudo -n dmesg -T | tail -n "$1"', "dmesg", _lines(args)]


def _journal(args):
  argv = ["journalctl", "--no-pager", "-n", _lines(args)]
  unit = args.get("unit")
  if unit is not None:
    if not isinstance(unit, str) or not UNIT_RE.match(unit):
      raise ValueError("unit must match " + UNIT_RE.pattern)
    argv += ["-u", unit]
  return argv


def _param(args):
  name = args.get("name")
  if not isinstance(name, str) or not PARAM_RE.match(name):
    raise ValueError("name must match " + PARAM_RE.pattern)
  return ["cat", "/data/params/d/" + name]


def _manager_tmux(args):
  return ["tmux", "capture-pane", "-p", "-S", "-" + _lines(args), "-t", "comma"]


def _swaglog_tail(args, log_dir="/data/log"):
  n = _lines(args)
  logs = sorted(glob.glob(os.path.join(log_dir, "swaglog.*")), key=os.path.getmtime)
  if not logs:
    raise ValueError(f"no swaglog files in {log_dir}")
  return ["tail", "-n", n, logs[-1]]


def _ls(args):
  path = args.get("path")
  if not isinstance(path, str) or not allowed_path(path, files=False):
    raise ValueError(f"path must be under one of {FETCH_ROOTS}")
  return ["ls", "-la", path]


CATALOG = {
  "uptime": _no_args(lambda: ["uptime"]),
  "free": _no_args(lambda: ["free", "-m"]),
  "df": _no_args(lambda: ["df", "-h"]),
  "ps": _no_args(lambda: ["ps", "aux", "--sort=-%cpu"]),
  "top": _no_args(lambda: ["top", "-bn1"]),
  "dmesg": _dmesg,
  "journal": _journal,
  "ip_addr": _no_args(lambda: ["ip", "addr"]),
  "ip_route": _no_args(lambda: ["ip", "route"]),
  "nmcli": _no_args(lambda: ["nmcli", "-t", "device", "status"]),
  "git_state": _no_args(lambda: ["sh", "-c", "git -C /data/openpilot log -5 --oneline && git -C /data/openpilot status -sb"]),
  "param": _param,
  "manager_tmux": _manager_tmux,
  "swaglog_tail": _swaglog_tail,
  "ls": _ls,
}


def build_argv(command, args=None) -> list[str]:
  """The argv for a catalog entry, under nice/ionice. ValueError when the command or an argument is not allowed."""
  if command not in CATALOG:
    raise ValueError(f"unknown command {command!r}; allowed: {sorted(CATALOG)}")
  if args is None:
    args = {}
  if not isinstance(args, dict):
    raise ValueError("args must be an object")
  return NICE + CATALOG[command](args)


def timeout_s(value) -> int:
  if value is None:
    return DEFAULT_TIMEOUT_S
  if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_TIMEOUT_S:
    raise ValueError(f"timeout_s must be an integer 1..{MAX_TIMEOUT_S}")
  return value


def allowed_path(path: str, roots=FETCH_ROOTS, files=FETCH_FILES) -> bool:
  """realpath of path is one of the allowed files or inside an allowed root (symlinks and .. resolved)."""
  real = os.path.realpath(path)
  if files and real in files:
    return True
  return any(real == root.rstrip("/") or real.startswith(root) for root in roots)


def resolve_fetch(paths, max_bytes=None, roots=FETCH_ROOTS, files=FETCH_FILES):
  """Expand fetch globs to [(upload name, real path, size)], plus a list of skipped paths with reasons.
  ValueError for a path outside the allowed roots. Newest files first: when a glob matches more than the caps
  allow (2500 swaglogs on the 3X), the recent ones are what an agent wants. Files over FILE_CAP, and files past
  the request's byte budget, are skipped rather than truncated; files past MAX_FETCH_FILES are one summary entry."""
  if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
    raise ValueError("paths must be a non-empty list of strings")
  budget = DEFAULT_FETCH_CAP if max_bytes is None else max_bytes
  if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
    raise ValueError("max_bytes must be a positive integer")

  found = []
  for pattern in paths:
    if not (allowed_path(pattern.split("*")[0], roots, ()) or allowed_path(pattern, roots, files)):
      raise ValueError(f"{pattern} is outside {roots + tuple(files)}")
    for p in sorted(glob.glob(pattern)):
      real = os.path.realpath(p)
      if not allowed_path(real, roots, files):
        raise ValueError(f"{p} resolves outside the allowed roots")
      try:
        if os.path.isfile(real) and real not in [f[1] for f in found]:
          st = os.stat(real)
          found.append((p, real, st.st_size, st.st_mtime))
      except OSError:  # removed between glob and stat (the deleter, log rotation)
        continue
  found.sort(key=lambda f: f[3], reverse=True)

  # The files sent are one unbroken newest-first stretch: the first file that would pass MAX_FETCH_FILES or the
  # byte budget ends it, and everything older is one summary entry (not 2000 lines). A single file that could
  # never fit (over FILE_CAP or the whole budget) is skipped on its own and does not end the stretch.
  out, skipped, used, names = [], [], 0, set()
  for i, (p, real, size, _) in enumerate(found):
    if size > FILE_CAP or size > budget:
      skipped.append({"path": p, "reason": f"over {min(FILE_CAP, budget)} bytes"})
      continue
    if len(out) >= MAX_FETCH_FILES or used + size > budget:
      rest = found[i:]
      reason = f"more than {MAX_FETCH_FILES} files" if len(out) >= MAX_FETCH_FILES else "over the request's max_bytes"
      skipped.append({"path": f"{len(rest)} older files, newest {p}", "reason": reason})
      break
    name = upload_name(real, names)
    names.add(name)
    out.append((name, real, size))
    used += size
  return out, skipped


def upload_name(real: str, taken=()) -> str:
  """A flat file name for the server (^[A-Za-z0-9._-]{1,128}$): the path's last components joined with '__'."""
  parts = [re.sub(r"[^A-Za-z0-9._-]", "_", s) for s in real.strip("/").split("/")]
  name = "__".join(parts[-2:])[-120:].lstrip(".") or "file"
  base, i = name, 1
  while name in taken:
    name, i = f"{base}.{i}", i + 1
  return name


def tail_bytes(data: bytes, cap: int = OUTPUT_CAP) -> tuple[str, bool]:
  """The last `cap` bytes as text, and whether anything was cut."""
  cut = len(data) > cap
  return data[-cap:].decode("utf-8", errors="replace"), cut
