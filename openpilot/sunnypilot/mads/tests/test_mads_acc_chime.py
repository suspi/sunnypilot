from types import SimpleNamespace

from openpilot.cereal import log, custom
from openpilot.selfdrive.selfdrived.events import ET, Events
from openpilot.sunnypilot.mads.mads import ModularAssistiveDrivingSystem
from openpilot.sunnypilot.selfdrive.selfdrived.events import EventsSP

EventName = log.OnroadEvent.EventName
EventNameSP = custom.OnroadEventSP.EventName


def chime(mads_enabled: bool, enabled: bool, enabled_prev: bool, alert_types: list, events: Events | None = None):
  fake = SimpleNamespace(
    enabled=mads_enabled, events=events or Events(), events_sp=EventsSP(),
    selfdrive=SimpleNamespace(enabled=enabled, enabled_prev=enabled_prev,
                              state_machine=SimpleNamespace(current_alert_types=alert_types)))
  ModularAssistiveDrivingSystem.acc_engagement_chime(fake)  # type: ignore[arg-type]
  return fake.events_sp.names


def test_acc_engage_and_disengage_chime_while_mads_steers():
  # ACC set while MADS already steers: pcmEnable was dropped, so the chime comes from lkasEnable
  assert chime(True, True, False, [ET.ENABLE, ET.WARNING]) == [EventNameSP.lkasEnable]
  # ACC cancelled / brake while MADS keeps steering: disengage chime
  assert chime(True, False, True, [ET.USER_DISABLE, ET.WARNING]) == [EventNameSP.lkasDisable]

  # no doubles: unified engagement kept pcmEnable, which already chimes
  events = Events()
  events.add(EventName.pcmEnable)
  assert chime(True, True, False, [ET.ENABLE], events) == []
  # nothing when MADS is off, or without a state change
  assert chime(False, False, True, [ET.USER_DISABLE]) == []
  assert chime(True, True, True, [ET.WARNING]) == []
  # an immediate/soft disable has its own alert
  assert chime(True, False, True, [ET.IMMEDIATE_DISABLE]) == []
