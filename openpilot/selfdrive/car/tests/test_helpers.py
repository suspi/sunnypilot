from openpilot.cereal import custom
from openpilot.selfdrive.car.helpers import convert_carControlSP


def test_convert_carControlSP_ignores_icbm_diagnostic_fields():
  # selfdrived fills diagnostic fields on the shared ICBM struct that the car-side dataclass lacks;
  # converting must not raise (it crashed card on 63fbbfec0, so nothing could engage).
  cc_sp = custom.CarControlSP.new_message()
  icbm = cc_sp.init('intelligentCruiseButtonManagement')
  icbm.vTarget = 30.0
  icbm.vCruiseCluster = 70.0
  icbm.planMean = 30.1
  out = convert_carControlSP(cc_sp.as_reader())
  assert out.intelligentCruiseButtonManagement.vTarget == 30.0
