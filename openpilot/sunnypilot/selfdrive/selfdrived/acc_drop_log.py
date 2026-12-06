"""
suspi: tag every stock-ACC disengage with its cause, and keep the rlog of the ones nobody asked for.

On 2026-12-06 the Pacifica's ACC turned itself off twice at ~70 mph with no driver input, and finding those drops
took a scan of every qlog (docs/research/2026-12-06_0157_acc-self-cancels-drive-0000028b.md). Each drop now writes an
`acc_drop` cloudlog event (logMessage in qlog and rlog). A self-cancel at speed also gets `user.preserve` on the
current segment, so the deleter keeps it and the two before it (system/loggerd/deleter.py). No alert is shown.
"""
import math
import os

from opendbc.car.structs import car
from openpilot.cereal import custom
from openpilot.common.hardware.hw import Paths
from openpilot.common.swaglog import cloudlog
from openpilot.system.loggerd.uploader import listdir_by_creation
from openpilot.system.loggerd.xattr_cache import setxattr
from openpilot.system.loggerd.deleter import PRESERVE_ATTR_NAME, PRESERVE_ATTR_VALUE

ButtonType = car.CarState.ButtonEvent.Type
ICBM = custom.IntelligentCruiseButtonManagement
SEND_BUTTON_NAMES = {v: k for k, v in ICBM.SendButtonState.schema.enumerants.items()}
STATE_NAMES = {v: k for k, v in ICBM.IntelligentCruiseButtonManagementState.schema.enumerants.items()}

CAUSE_WINDOW = 1.0         # s; a cancel press or brake this recent explains the drop
PRESERVE_MIN_SPEED = 10.0  # m/s; self-cancels below this are not worth a preserved segment


class AccDropLogger:
  def __init__(self, preserve: bool = True):
    self.preserve_enabled = preserve
    self.prev_enabled = False
    self.last_cancel_t = -math.inf
    self.last_brake_t = -math.inf
    self.last_press_t = -math.inf
    self.last_press = "none"

  def update(self, CS, t: float, icbm) -> str | None:
    """Call once per selfdrived step with monotonic time t. Returns the drop cause, or None."""
    if any(be.type == ButtonType.cancel for be in CS.buttonEvents):
      self.last_cancel_t = t
    if CS.brakePressed:
      self.last_brake_t = t
    if icbm.cruise_button != ICBM.SendButtonState.none:
      self.last_press_t = t
      self.last_press = SEND_BUTTON_NAMES.get(icbm.cruise_button, str(icbm.cruise_button))

    cause = None
    if self.prev_enabled and not CS.cruiseState.enabled:
      if not CS.cruiseState.available:  # ACC switched off (main button) or unavailable: not a self-cancel
        cause = "main_off"
      elif t - self.last_cancel_t <= CAUSE_WINDOW:
        cause = "cancel_button"
      elif t - self.last_brake_t <= CAUSE_WINDOW:
        cause = "brake"
      else:
        cause = "self"
      preserved = cause == "self" and CS.vEgo >= PRESERVE_MIN_SPEED and self.preserve_enabled and self._preserve()
      since_press = round(t - self.last_press_t, 3) if math.isfinite(self.last_press_t) else None
      cloudlog.event("acc_drop", cause=cause, v_ego=round(CS.vEgo, 2), cruise_available=CS.cruiseState.available,
                     v_cruise_cluster=icbm.v_cruise_cluster, icbm_state=STATE_NAMES.get(icbm.state, str(icbm.state)),
                     icbm_v_target=icbm.v_target, last_icbm_press=self.last_press, since_icbm_press=since_press,
                     preserved=preserved)
    self.prev_enabled = CS.cruiseState.enabled
    return cause

  @staticmethod
  def _preserve() -> bool:
    root = Paths.log_root()
    # segment dirs only (<route>--<n>): boot/ and crash/ sort after the routes
    dirs = [d for d in listdir_by_creation(root) if d.rpartition('--')[2].isdigit() and '--' in d]
    if not dirs:
      return False
    path = os.path.join(root, dirs[-1])
    try:
      setxattr(path, PRESERVE_ATTR_NAME, PRESERVE_ATTR_VALUE)
      return True
    except OSError:
      cloudlog.exception(f"acc_drop: preserving {path} failed")
      return False
