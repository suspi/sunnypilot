"""suspi: AccDropLogger tags each ACC drop with its cause and preserves only self-cancels at speed."""
import os
from types import SimpleNamespace

from opendbc.car.structs import car
from openpilot.sunnypilot.selfdrive.selfdrived.acc_drop_log import ICBM, AccDropLogger
from openpilot.system.loggerd.deleter import PRESERVE_ATTR_NAME, PRESERVE_ATTR_VALUE

ButtonEvent = car.CarState.ButtonEvent
ButtonType = car.CarState.ButtonEvent.Type


def make_cs(enabled: bool, v_ego: float = 30.0, cancel: bool = False, brake: bool = False, available: bool = True) -> car.CarState:
  CS = car.CarState()
  CS.vEgo = v_ego
  CS.brakePressed = brake
  CS.cruiseState.enabled = enabled
  CS.cruiseState.available = available
  CS.buttonEvents = [ButtonEvent(pressed=True, type=ButtonType.cancel)] if cancel else []
  return CS


ICBM_STUB = SimpleNamespace(cruise_button=ICBM.SendButtonState.decrease, state=ICBM.IntelligentCruiseButtonManagementState.decreasing,
                            v_cruise_cluster=70, v_target=69)


def drop(logger: AccDropLogger, available_after: bool = True, **before) -> str | None:
  logger.update(make_cs(True, **before), 10.0, ICBM_STUB)
  return logger.update(make_cs(False, available=available_after), 10.5, ICBM_STUB)


class TestAccDropLogger:
  def test_cause_classification(self) -> None:
    assert drop(AccDropLogger(preserve=False), cancel=True) == "cancel_button"
    assert drop(AccDropLogger(preserve=False), brake=True) == "brake"
    assert drop(AccDropLogger(preserve=False)) == "self"
    assert drop(AccDropLogger(preserve=False), available_after=False) == "main_off"
    assert AccDropLogger(preserve=False).update(make_cs(True), 10.0, ICBM_STUB) is None

  def test_preserves_newest_segment_only_on_self_cancel(self, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LOG_ROOT", str(tmp_path))
    for d in ("boot", "crash", "0000028b--cf2a53ec50--9", "0000028b--cf2a53ec50--10"):
      os.mkdir(tmp_path / d)
    newest = str(tmp_path / "0000028b--cf2a53ec50--10")

    drop(AccDropLogger(), cancel=True)
    assert PRESERVE_ATTR_NAME not in os.listxattr(newest)

    assert drop(AccDropLogger()) == "self"
    assert os.getxattr(newest, PRESERVE_ATTR_NAME) == PRESERVE_ATTR_VALUE
    assert PRESERVE_ATTR_NAME not in os.listxattr(str(tmp_path / "0000028b--cf2a53ec50--9"))
