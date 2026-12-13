#!/usr/bin/env python3
"""Screen Sharing, the compositor bug hunt's findings on its side (D-3, D-4): the certificate names the computer, lasts
two years and is made again near its end; its fingerprint is shown to read out with the address; and when the
compositor stops taking connections after ten failed attempts, the window says so and stops.
Usage: sharing_round2_test.py <kit root>  (not as root)"""
import base64
import datetime as dt
import hashlib
import os
import socket
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="sharing2-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps")]
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import huginn_sharing as hs  # noqa: E402
from cryptography import x509  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra)


# ---------------------------------------------------------------- the certificate
folder = Path(home) / "tls"
cert, key = hs.certificate(folder)
c = x509.load_pem_x509_certificate(cert.read_bytes())
host = socket.gethostname() or "huginn"
names = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
ok("the certificate names this computer (a subject alternative name)", host in names, names)
lasts = c.not_valid_after_utc - c.not_valid_before_utc
ok("…and lasts two years, not ten", dt.timedelta(days=700) < lasts < dt.timedelta(days=735), lasts)
ok("…its key private to you", oct(key.stat().st_mode & 0o777) == "0o600" and oct(folder.stat().st_mode & 0o777) == "0o700")
again, _ = hs.certificate(folder)
ok("…and the same one is used next time", again.read_bytes() == cert.read_bytes())

der = base64.b64decode("".join(l for l in cert.read_text().splitlines() if l and not l.startswith("-----")))
want = hashlib.sha256(der).hexdigest().upper()[:16]
fp = hs.fingerprint(cert)
ok("its fingerprint: the SHA-256's start, in groups to read out", fp.replace(" ", "") == want and len(fp.split()) == 4, fp)
ok("…nothing for a file that isn't there", hs.fingerprint(Path(home) / "none.pem") == "")

# an old one (ten years, no name in it, as made before): made again
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
old = Path(home) / "old"
old.mkdir()
k = rsa.generate_private_key(65537, 2048)
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
now = dt.datetime.now(dt.timezone.utc)
oc = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(1)
      .not_valid_before(now).not_valid_after(now + dt.timedelta(days=3650)).sign(k, hashes.SHA256()))
(old / "cert.pem").write_bytes(oc.public_bytes(serialization.Encoding.PEM))
(old / "key.pem").write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
was = (old / "cert.pem").read_bytes()
hs.certificate(old)
ok("a certificate made before (ten years, no name in it) is made again", (old / "cert.pem").read_bytes() != was)
# one about to end: made again
soon = Path(home) / "soon"
soon.mkdir()
sc = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(2)
      .not_valid_before(now - dt.timedelta(days=700)).not_valid_after(now + dt.timedelta(days=10))
      .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False).sign(k, hashes.SHA256()))
(soon / "cert.pem").write_bytes(sc.public_bytes(serialization.Encoding.PEM))
(soon / "key.pem").write_bytes((old / "key.pem").read_bytes())
was = (soon / "cert.pem").read_bytes()
hs.certificate(soon)
ok("…and one with ten days left", (soon / "cert.pem").read_bytes() != was)

# ---------------------------------------------------------------- ten failed attempts
s = hs.Sharing(demo=False)
calls = []


def fake_call(method, sig="", args=(), timeout=10000):
    calls.append(method)
    if method == "ShareStatus":
        return ('{"on":true,"output":"","port":3389,"size":[1920,1080],"viewers":[],"failed":10,"closed":true}',)
    return ()


s._call = fake_call
s._on, s._password = True, "abcd-efgh-jkmn"
s._look()
ok("the compositor stops taking connections after ten failed: the window stops sharing", not s._on and s._password == ""
   and "ShareStop" in calls, calls)
ok("…and says why, and what to do", "ten times" in s.why and "new password" in s.why, s.why)
# ---------------------------------------------------------------- choosing control and the clipboard; a password for one viewer
s = hs.Sharing(demo=False)
asked = {}


def fake_call2(method, sig="", args=(), timeout=10000):
    asked.setdefault(method, args)
    if method == "ShareStartWith":
        return ("",)
    if method == "ShareStatus":
        return (asked.get("status", '{"on":true,"viewers":["192.168.1.37"]}'),)
    return ()


s._call = fake_call2
s._server = True
ok("by default the viewer may use it and the clipboard isn't shared", s.control and not s.clipboard)
s.setControl(False)
s.setClipboard(True)
s.start()
args = asked.get("ShareStartWith", ())
ok("the choices go to the compositor with the password", s.sharing and len(args) == 8 and args[6] is False and args[7] is True, args)
s._look()
ok("…whoever connects is named", s.watching == ["192.168.1.37"])
asked["status"] = '{"on":true,"viewers":[],"closed":true,"why":"ended"}'
s._look()
ok("their session over (the password spent): sharing stops, and says why", not s.sharing and "192.168.1.37" in s.why and "one person" in s.why, s.why)
d = hs.Sharing(demo=True)
ok("the demo shows a fingerprint too", d.certPrint.count(" ") == 3)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
