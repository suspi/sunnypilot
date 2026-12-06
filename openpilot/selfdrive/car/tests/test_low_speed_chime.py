from openpilot.cereal import log
from opendbc.car.structs import car
from openpilot.selfdrive.car.car_events import CarEvents

EventName = log.OnroadEvent.EventName
MIN_STEER = 17.5  # m/s, Pacifica Hybrid (HIGHER_MIN_STEERING_SPEED)


def step(ce: CarEvents, v_ego: float, acc: bool):
  CS = car.CarState.new_message(vEgo=v_ego, cruiseState={'enabled': acc, 'available': True})
  events = ce.update(CS, CS, car.CarControl.new_message())
  return events.has(EventName.belowSteerSpeed), ce.low_speed_silent


def test_below_steer_speed_chimes_only_when_dropping_with_acc():
  CP = car.CarParams.new_message(brand='chrysler', carFingerprint='CHRYSLER_PACIFICA_2019_HYBRID', minSteerSpeed=MIN_STEER)

  # dropping under the threshold with ACC engaged: alert, with sound
  ce = CarEvents(CP)
  step(ce, MIN_STEER + 5, acc=True)
  assert step(ce, MIN_STEER - 1, acc=True) == (True, False)
  # ACC cancelled and re-engaged while still slow: no more sound
  assert step(ce, MIN_STEER - 1, acc=False) == (True, True)
  assert step(ce, MIN_STEER - 1, acc=True) == (True, True)

  # dropping under the threshold with ACC off: alert, silent
  ce = CarEvents(CP)
  step(ce, MIN_STEER + 5, acc=False)
  assert step(ce, MIN_STEER - 1, acc=False) == (True, True)

  # engaging ACC while already slow (e.g. from a stop): silent
  ce = CarEvents(CP)
  step(ce, 5., acc=False)
  assert step(ce, 5., acc=True) == (True, True)
