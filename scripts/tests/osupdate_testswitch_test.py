#!/usr/bin/env python3
"""Software Update's HTTPS-only rule can't be switched off from the environment (audit F01). HUGINN_OSUPDATE_TEST used
to let plain http through; this sets it, copies the updater to where an installed system keeps it, and checks that http
is still refused before anything is asked of the network. Nothing here touches the network.
Usage: osupdate_testswitch_test.py <kit root>"""
import importlib.util, os, shutil, sys, tempfile
from pathlib import Path
from unittest.mock import patch

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = Path(tempfile.mkdtemp(prefix="osupdate-switch-"))
os.environ.update(HOME=str(home), HUGINN_OSUPDATE_TEST="1")

passed = failed = 0
def ok(what, cond, extra=""):
    global passed, failed
    if cond: passed += 1
    else:
        failed += 1
        print("FAIL", what, extra)

def load(path: Path, name: str):
    sys.path[:0] = [str(path.parent)]
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(path.parent))

installed = home / "usr/share/huginn-apps"                       # where build.sh puts apps/ on an installed system
installed.mkdir(parents=True)
for name in ("huginn_osupdate.py", "huginn_store.py"):
    shutil.copy(KIT / "apps" / name, installed / name)

for where, mod in (("installed", load(installed / "huginn_osupdate.py", "osupdate_installed")),
                   ("source checkout", load(KIT / "apps/huginn_osupdate.py", "osupdate_checkout"))):
    asked = []
    def opener(req, *a, **k):
        asked.append(getattr(req, "full_url", req))
        raise OSError("the network was asked")
    for url in ("http://example.org/x", "ftp://example.org/x", "file:///etc/shadow", "HTTP://example.org/x"):
        why = ""
        with patch.object(mod.urllib.request, "urlopen", opener):
            try:
                mod.fetch(url)
            except mod.Problem as err:
                why = str(err)
        ok(f"{where}: {url.split(':')[0]} is refused with the switch set", "only fetched over HTTPS" in why, why)
    ok(f"{where}: the network wasn't asked for any of them", not asked, asked)
    ok(f"{where}: the updater reads no test switch", "HUGINN_OSUPDATE_TEST" not in Path(mod.__file__).read_text(encoding="utf-8"))

shutil.rmtree(home, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
