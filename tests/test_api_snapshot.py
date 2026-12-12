"""Beta 6.4 local API smoke test; run with: python -m unittest discover -s tests -v"""
import json
import threading
import time
import unittest
from urllib.request import urlopen

from server import App, make_server


class DummyCollector:
    def __init__(self):
        self.calls = 0
        self.pauses = []

    def sample(self):
        self.calls += 1
        return {"seq": self.calls, "cpu": {"load": 12.5}, "disks": []}

    def set_paused(self, value):
        self.pauses.append(value)


class ApiSnapshotTests(unittest.TestCase):
    def test_data_endpoint_returns_preencoded_latest_snapshot(self):
        collector = DummyCollector()
        app = App(collector, "web")
        srv = make_server(app)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            deadline = time.time() + 3
            while app.latest is None and time.time() < deadline:
                time.sleep(0.02)
            with urlopen(f"http://127.0.0.1:{srv.server_port}/api/data", timeout=2) as response:
                body = response.read()
                data = json.loads(body)
                self.assertEqual(response.status, 200)
                self.assertEqual(data["cpu"]["load"], 12.5)
                self.assertEqual(body, app.latest_json)
                self.assertIn("application/json", response.headers.get("Content-Type", ""))
        finally:
            app.stop_evt.set()
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
