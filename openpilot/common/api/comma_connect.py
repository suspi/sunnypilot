from openpilot.common.api.base import BaseApi

# suspi: nothing talks to comma.ai. A dead local port (connection refused at once); env cannot re-enable it.
API_HOST = 'http://127.0.0.1:9'


class CommaConnectApi(BaseApi):
  def __init__(self, dongle_id):
    super().__init__(dongle_id, API_HOST)
    self.user_agent = "openpilot-"
