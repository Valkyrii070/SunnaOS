"""Exercise the OpenRouter callback on loopback with a stubbed key exchange."""
import base64
import hashlib
import http.client
import io
import os
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home):
    import huginn_ai as ai

    def check_signin(valid):
        replies, exchanges = [], []
        browser = None
        auth = {}

        def launch(url):
            nonlocal browser
            auth.update(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query))
            callback = urllib.parse.urlsplit(auth["callback_url"][0])
            state = auth.get("state", [""])[0]

            def visit():
                attempts = [(callback.path, "code=wrong"),
                            (callback.path, "code=wrong&state=wrong"),
                            ("/other", "code=wrong&state=" + state),
                            (callback.path, f"code=wrong&state={state}&state={state}"),
                            (callback.path, f"code=wrong&code=wrong&state={state}"),
                            (callback.path, "code=&state=" + state)]
                if valid:
                    attempts.append((callback.path, "code=right&state=" + state))
                for path, query in attempts:
                    conn = http.client.HTTPConnection("127.0.0.1", callback.port, timeout=1)
                    try:
                        conn.request("GET", path + "?" + query)
                        response = conn.getresponse()
                        response.read()
                        replies.append(response.status)
                    except OSError as err:
                        replies.append(str(err))
                        return
                    finally:
                        conn.close()

            browser = threading.Thread(target=visit, daemon=True)
            browser.start()

        def exchange(url, body, *_):
            exchanges.append((url, body))
            return io.BytesIO(b'{"key":"local-test-key"}')

        with patch.object(ai, "_open", exchange):
            try:
                result = ai.openrouter_signin(launch, timeout=1)
            except ai.Failed:
                result = None
            finally:
                if browser is not None:
                    browser.join(timeout=2)
        assert replies[:6] == [400, 400, 404, 400, 400, 400], replies
        assert len(auth["state"][0]) >= 32
        if valid:
            assert result == "local-test-key" and replies[6:] == [200], (result, replies)
            assert len(exchanges) == 1 and exchanges[0][1]["code"] == "right"
            verifier = exchanges[0][1]["code_verifier"]
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            assert auth["code_challenge"] == [challenge]
        else:
            assert result is None and not exchanges
        return auth["state"][0]

    assert check_signin(True) != check_signin(False)

print("OpenRouter callback state and path checks passed")
