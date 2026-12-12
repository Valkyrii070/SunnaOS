"""Account redirect policy using only mock HTTP replies and fake credentials."""
import io
import os
import sys
import urllib.error
from pathlib import Path
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run this test as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from huginn_accounts import AccountError, Web


class Reply(io.BytesIO):
    status = 200
    headers = {}


def requests(start, redirects):
    seen = []

    def open_request(req, timeout):
        seen.append(req)
        if len(seen) <= len(redirects):
            target = redirects[len(seen) - 1]
            raise urllib.error.HTTPError(req.full_url, 307, "Redirect", {"Location": target}, io.BytesIO())
        return Reply()

    with patch("urllib.request.build_opener") as opener:
        opener.return_value.open.side_effect = open_request
        try:
            Web(lambda: {"Authorization": "Bearer fake"}).call(
                "PROPFIND", start, b"fake form secret", {"X-Token": "fake"}, depth="0")
        except AccountError:
            pass
    return seen


start = "https://a.test.co.uk/start"
same = requests(start, ["/next"])
assert len(same) == 2 and same[1].get_header("Authorization") == "Bearer fake"
assert same[1].data == b"fake form secret"
cross = requests(start, ["https://b.test.co.uk/next", start])
assert len(cross) == 3
assert all(req.get_header("Authorization") is None and req.get_header("X-token") is None and req.data is None for req in cross[1:])
assert len(requests("https://localhost/start", ["http://localhost/next"])) == 1
assert len(requests("http://localhost.example.test/start", [])) == 0
print("Account redirect policy passes.")
