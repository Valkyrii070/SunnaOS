"""AI address policy, using a local fake HTTP server and no provider accounts."""
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run this test as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_ai as ai


def refused(call):
    try:
        call()
    except ai.Failed as err:
        assert "HTTPS" in str(err) and "this computer" in str(err), str(err)
    else:
        raise AssertionError("An unsafe AI address was accepted")


with patch.object(ai, "get_key", return_value="fake-key"):
    for provider, field in (("custom", "url"), ("azure", "endpoint")):
        for bad in ("http://example.test", "http://localhost.example.test", "http://localhost@example.test", "https:///missing"):
            refused(lambda: ai._endpoint(provider, {provider: {field: bad}}))
        assert ai._endpoint(provider, {provider: {field: "https://example.test"}})[0].startswith("https://")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302 if self.path == "/redirect" else 200)
        if self.path == "/redirect":
            self.send_header("Location", "http://remote.example.test/receive")
        self.end_headers()

    def log_message(self, *_):
        pass


with HTTPServer(("127.0.0.1", 0), Handler) as server:
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        local = f"http://127.0.0.1:{server.server_port}"
        with ai._open(local, None, {"Authorization": "Bearer fake-key"}) as response:
            assert response.status == 200
        refused(lambda: ai._open(local + "/redirect", None, {"Authorization": "Bearer fake-key"}))
    finally:
        server.shutdown()
        worker.join()
print("AI address policy passes.")
