"""suspi: nothing talks to comma.ai, and sunnylink defaults to our own server (opcloud)."""
import importlib

import openpilot.common.api.comma_connect as comma_connect
import openpilot.sunnypilot.sunnylink.api as sunnylink_api
import openpilot.sunnypilot.sunnylink.athena.sunnylinkd as sunnylinkd
import openpilot.system.athena.athenad as athenad
from openpilot.system.manager.process_config import managed_processes


def test_no_comma_hosts_and_sunnylink_defaults_are_ours(monkeypatch):
  assert "uploader" not in managed_processes
  assert "manage_athenad" not in managed_processes

  # fixed, whatever the environment says
  monkeypatch.setenv("API_HOST", "https://api.commadotai.com")
  monkeypatch.setenv("ATHENA_HOST", "wss://athena.comma.ai")
  for mod, host in ((comma_connect, "API_HOST"), (athenad, "ATHENA_HOST")):
    assert "comma" not in getattr(importlib.reload(mod), host)

  monkeypatch.delenv("SUNNYLINK_API_HOST", raising=False)
  monkeypatch.delenv("SUNNYLINK_ATHENA_HOST", raising=False)
  assert importlib.reload(sunnylink_api).API_HOST == "https://op.cashewbucket.dev"
  assert importlib.reload(sunnylinkd).SUNNYLINK_ATHENA_HOST == "wss://op.cashewbucket.dev/ws"
