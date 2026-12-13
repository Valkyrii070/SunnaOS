"""Check feed address policy and socket pinning against local HTTP stand-ins."""
import http.server
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))


class Feed(http.server.BaseHTTPRequestHandler):
    def do_GET(self):                                                 # noqa: N802
        if self.path == "/private":
            self.send_response(302)
            self.send_header("Location", f"http://private.test:{self.server.server_port}/feed")
        elif self.path == "/same":
            self.send_response(302)
            self.send_header("Location", "/feed")
        else:
            self.send_response(200)
        self.end_headers()
        if self.path == "/feed":
            self.wfile.write(b"<rss/>")

    def log_message(self, *_):
        pass


with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home):
    import huginn_extra as extra
    from huginn_feeds import Feeds

    with http.server.HTTPServer(("127.0.0.1", 0), Feed) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        public, private = f"http://public.test:{port}", f"http://private.test:{port}"
        dns, connected = [], []
        real_connect = socket.socket.connect
        addresses = {"public.test": ["93.184.216.34"], "private.test": ["192.168.1.34"], "mixed.test": ["93.184.216.34", "10.0.0.2"],
                     "mapped.test": ["::ffff:192.168.1.3"], "loop.test": ["127.0.0.1"], "shared.test": ["100.64.0.1"],
                     "multicast.test": ["239.1.2.3"], "linklocal.test": ["169.254.10.10"], "ula.test": ["fd00::2"]}

        def lookup(host, service, *_flags, **_):
            dns.append(host)
            if host in ("rebind.test", "redirect-rebind.test"):
                ips = ["93.184.216.34" if dns.count(host) == 1 else "192.168.1.34"]
            else:
                ips = addresses[host]
            return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, service))
                    for ip in ips]

        def connect(sock, address):
            connected.append(address)
            return real_connect(sock, ("127.0.0.1", port))

        def blocked(url, **options):
            before = len(connected)
            try:
                extra.fetch(url, timeout=2, **options)
            except OSError:
                return len(connected) - before
            raise AssertionError(f"Access to {url} should have been blocked")

        try:
            with patch.object(socket, "getaddrinfo", lookup), patch.object(socket.socket, "connect", connect), patch.dict(
                os.environ, no_proxy="*"
            ):
                assert extra.fetch(f"http://rebind.test:{port}/feed", timeout=2) == b"<rss/>"
                assert dns == ["rebind.test"] and connected == [("93.184.216.34", port)], (dns, connected)
                with patch.dict(os.environ, http_proxy="http://private.test:8888", no_proxy=""):
                    assert extra.fetch(public + "/feed") == b"<rss/>" and connected[-1] == ("93.184.216.34", port)
                for host in addresses.keys() - {"public.test"}:
                    assert blocked(f"http://{host}:{port}/feed") == 0, host
                assert blocked(public + "/private") == 1
                assert blocked(public + "/private", private_origin=extra.feed_origin(public)) == 1
                rebind = f"http://redirect-rebind.test:{port}"
                assert blocked(rebind + "/same", private_origin=extra.feed_origin(rebind)) == 1
                assert extra.fetch(private + "/same", timeout=2, private_origin=extra.feed_origin(private)) == b"<rss/>"
                assert blocked(private + "/feed", private_origin=extra.feed_origin(public)) == 0
                assert Feeds._get(None, public + "/feed")[:2] == (200, b"<rss/>")
                req = urllib.request.Request(public + "/same", headers={"Range": "bytes=0-0"})
                with extra.feed_open(req, timeout=2) as reply:
                    assert reply.geturl() == public + "/feed"

                podcast = extra.Podcasts(demo=True)
                podcast._demo = False
                episode = {"id": "e", "title": "Example", "url": public + "/same"}
                podcast._shows = [{"id": podcast._show, "title": "Example Show", "episodes": [episode]}]

                def run_now(work, then):
                    try:
                        result = work()
                    except OSError as err:
                        result = err
                    then(result)

                podcast.bg = run_now
                podcast.play("e")
                assert podcast.now["url"] == public + "/feed"
                episode["url"] = public + "/private"
                podcast.play("e")
                assert podcast.now["url"] == public + "/feed"
        finally:
            server.shutdown()
            thread.join(timeout=2)

    if shutil.which("openssl"):
        key, cert = Path(home) / "server.key", Path(home) / "server.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-noenc", "-days", "1", "-subj", "/CN=public.test",
                        "-addext", "subjectAltName=DNS:public.test", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        with http.server.HTTPServer(("127.0.0.1", 0), Feed) as server:
            server.socket = context.wrap_socket(server.socket, server_side=True)
            port = server.server_port
            addresses["other.test"] = addresses["public.test"]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(socket, "getaddrinfo", lookup), patch.object(socket.socket, "connect", connect):
                    assert blocked(f"https://public.test:{port}/feed") == 1
                    with patch.dict(os.environ, SSL_CERT_FILE=str(cert)):
                        assert extra.fetch(f"https://public.test:{port}/feed") == b"<rss/>"
                        assert blocked(f"https://other.test:{port}/feed") == 1
            finally:
                server.shutdown()
                thread.join(timeout=2)

print("Feed redirects, address policy and socket pinning passed")
