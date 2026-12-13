"""The everyday apps: the deep dive's findings (2026-12-05). Passwords and Authenticator, Mail, Messages, Phone,
packages and the installer, Photos, Money, Calendar, Reminders, Shortcuts, the clipboard, crash reports, Calculator.
    python3 everyday_round1_test.py <kit root>"""
import json, os, shutil, stat, sys, tempfile, time
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
home = tempfile.mkdtemp(prefix="evtry-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_STATE_HOME=home + "/.local/state",
                  XDG_CONFIG_HOME=home + "/.config", XDG_RUNTIME_DIR=tempfile.mkdtemp(prefix="evrun-"))
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


# ============================================================================================ the vault
import huginn_vault as hv
b = {"e": json.dumps({"id": "e", "password": "old", "title": "T", "updated": 1})}
m = {"e": json.dumps({"id": "e", "password": "old", "title": "Mine", "updated": 3})}
t = {"e": json.dumps({"id": "e", "password": "NEW", "title": "T", "updated": 2})}
got = json.loads(hv.merge3(b, m, t)["e"])
check("both sides changed one login: the new password and the new title both stay (H2)", got["password"] == "NEW" and got["title"] == "Mine", got)
b = {"otp": json.dumps({"a": {"s": 1}})}
m = {"otp": json.dumps({"a": {"s": 1}, "b": {"s": 2}})}
t = {"otp": json.dumps({"a": {"s": 1}, "c": {"s": 3}})}
check("two codes added in two apps at once: both kept (H2)", set(json.loads(hv.merge3(b, m, t)["otp"])) == {"a", "b", "c"})
for bad, what in (({"name": "scrypt", "n": 2 ** 30, "r": 8, "p": 1, "salt": "x"}, "too many rounds"), ({"name": "pbkdf2", "n": 2 ** 16, "r": 8, "p": 1, "salt": "x"}, "another kind")):
    try:
        hv.check_kdf(bad)
        check(f"key settings refused: {what} (M3)", False)
    except hv.VaultError:
        check(f"key settings refused: {what} (M3)", True)
try:
    hv.unseal(b"k" * 32, "AAAA", b"x")
    check("a short token is a VaultError (L4)", False)
except hv.VaultError:
    check("a short token is a VaultError (L4)", True)
vpath = Path(home) / "v" / "passwords.vault"
vf = hv.VaultFile(vpath)
vf.create("huginn-test-only")
vpath.write_text(json.dumps({"format": hv.VAULT_FORMAT}))
try:
    hv.VaultFile(vpath).unlock("huginn-test-only")
    check("a vault missing its parts is a VaultError, not a KeyError (M2)", False)
except hv.VaultError:
    check("a vault missing its parts is a VaultError, not a KeyError (M2)", True)
except Exception as err:                                      # noqa: BLE001
    check("a vault missing its parts is a VaultError, not a KeyError (M2)", False, type(err).__name__)
check("the master password's shortest is one rule (L1)", hv.MIN_MASTER_LENGTH == 10)
vpath2 = Path(home) / "v2" / "passwords.vault"
vf2 = hv.VaultFile(vpath2)
vf2.create("huginn-test-only")
e = vf2.put("", "https://example.org", "astrid", "one")
vf2.put(e["id"], "https://example.org", "astrid", "two")
check("a changed password keeps the old one, dated (L2)", vf2.entry(e["id"]).get("previous") == "one" and vf2.entry(e["id"]).get("previousAt"))
vf2.entry(e["id"])["previousAt"] = time.time() - 100 * 86400
vf2.save()
check("…and forgets it after 90 days", "previous" not in vf2.entry(e["id"]))
check("no temporary file left beside the vault (L3)", not [x for x in os.listdir(vpath2.parent) if x.endswith(".tmp")])
hv.misses_note(False)
for _ in range(6):
    hv.misses_note(True)
check("wrong guesses are counted for every app together (M1)", hv.misses_wait() > 0)
hv.misses_note(False)
check("…and a right one clears them", hv.misses_wait() == 0)

# ============================================================================================ Passwords
import huginn_more as hm
pw = hm.Vault(None, True)
words = pw.phrase(0).split("-")
import math
check("a generated phrase is about 70 bits (H1)", len(words) * math.log2(len(hm.phrase_words())) >= 69, (len(words), len(hm.phrase_words())))
four = "-".join(sorted(set(hm.WORDS))[:4])
if len(hm.phrase_words()) == len(set(hm.WORDS)):
    check("four words from the short list aren't Strong (H1)", pw.strength(four) < 4, pw.strength(four))
else:
    check("four dictionary words are rated by words, not letters (H1)", pw.strength("-".join(hm.phrase_words()[:4])) <= 3)
vault = hm.Vault(None, False)
vault._file = hv.VaultFile(vpath2)
vault._file.unlock("huginn-test-only")
row = vault.entry(e["id"])
check("an entry handed to the window has no password in it (P2)", "password" not in row and row.get("hasPassword") is True, row)
check("…it's asked for when shown", vault.secret(e["id"]) == "two")
check("export asks for the master password (L5)", vault.exportCsvAs(str(Path(home) / "x.csv"), "wrong-one-here") != "" and not (Path(home) / "x.csv").exists())
check("…and with it, exports", vault.exportCsvAs(str(Path(home) / "x.csv"), "huginn-test-only") == "" and (Path(home) / "x.csv").exists())
hv.misses_note(False)
csvp = Path(home) / "in.csv"
csvp.write_text("name,url,username,password\nA,https://a.example,astrid,p1\nB,https://b.example,astrid,p2\n")
n_before = len(vault._file.entries)
check("a CSV is brought in whole (M7)", vault.importCsv(str(csvp)) == 2 and len(vault._file.entries) == n_before + 2)

# ============================================================================================ Authenticator
import huginn_auth as ha
check("a key shorter than 16 letters is refused (L7)", ha.clean_secret("JBSWY3DP") == "" and ha.clean_secret("JBSW Y3DP EHPK 3PXP") != "")
check("MD5 codes can be made (M5)", len(ha.hotp("JBSWY3DPEHPK3PXP", 1, 7, "MD5")) == 7)

# ============================================================================================ Mail, Messages, Phone
import huginn_mail as hmail
check("Proton Bridge's ports start TLS after hello (MAIL-1)", 1143 in hmail.STARTTLS_IMAP and 1025 in hmail.STARTTLS_SMTP)
draft = Path(home) / "mail" / "unsent.json"
draft.parent.mkdir(parents=True)
import huginn_store as _hst
_hst.write_bytes(draft, b"{}", mode=0o600)
check("a draft is readable only by you (MAIL-3)", stat.S_IMODE(os.stat(draft).st_mode) == 0o600)
from email.message import EmailMessage
msg = EmailMessage()
msg["From"], msg["To"], msg["Subject"] = "a@example.org", "b@example.org", "x"
msg.set_content("hello")
msg.add_attachment(b"\0" * 300_000, maintype="application", subtype="octet-stream", filename="big.bin")
parsed = hmail.read_message(msg.as_bytes())
check("an attachment is measured without being decoded (MAIL-4)", abs(parsed["attachments"][0]["size"] - 300_000) < 2000, parsed["attachments"][0]["size"])
import huginn_messages as hmsg
check("an http:// homeserver is refused, https and this computer allowed (MSG-1)",
      not hmsg.secure_url("http://matrix.example.org") and hmsg.secure_url("https://matrix.example.org") and hmsg.secure_url("http://localhost:8008"))
import huginn_phoned as hp
check("a name past 200 letters keeps its kind (PHONE-7)", hp.safe_filename("a" * 300 + ".jpg").endswith(".jpg") and len(hp.safe_filename("a" * 300 + ".jpg")) <= 200)

# ============================================================================================ packages, the installer
import huginn_packages as hpk
check("a package name that isn't one never reaches apt (M8)", "isn't a package name" in hpk.install(["../../x"], run=lambda *a, **k: None, which=lambda n: None, stale=False))
import huginn_install_engine as hie
plan = {"mode": "manual", "root": "/dev/sdz9", "efi": "/dev/sdz9", "firmware": "uefi", "user": {"name": "astrid", "password": "abc"}, "kernelArgs": 'quiet" ; x'}
probs = hie.check_plan(plan)
check("the engine checks a manual plan itself (H5)", any("same partition" in p for p in probs) and any("isn't there" in p for p in probs), probs)
check("…the account's password length (M5)", any("6 characters" in p for p in probs), probs)
check("…and start-up options with quotes in them (L2)", any("start-up options" in p for p in probs), probs)

# ============================================================================================ Photos
import huginn_photoedit as pe
pe.ORIGINALS = Path(home) / "originals"
from PIL import Image
pic = Path(home) / "Pictures" / "a.png"
pic.parent.mkdir(parents=True)
Image.new("RGB", (40, 20), (200, 30, 30)).save(pic)
edit = pe.blank()
edit["turns"] = 1
pe.save_edit(str(pic), edit)
with Image.open(pic) as im:
    check("a turn is an edit: the picture turned, the original kept (P-1)", im.size == (20, 40) and pe.original_of(str(pic)).exists(), im.size)
Image.new("RGB", (64, 64), (0, 0, 255)).save(pic)                 # another program puts a different picture there
check("a picture put there since isn't taken for the edited one (P-2)", not pe.still_ours(str(pic)))
try:
    pe.revert(str(pic))
    check("…and its old original isn't put back over it (P-2)", False)
except ValueError:
    with Image.open(pic) as im:
        check("…and its old original isn't put back over it (P-2)", im.size == (64, 64))

# ============================================================================================ saving state
import huginn_store as st
bad = Path(home) / "state" / "calendar.json"
bad.parent.mkdir(parents=True)
bad.write_text("{not json")
try:
    st.read_json(bad, [])
    check("a damaged file isn't read as an empty one (F-02)", False)
except st.Damaged as err:
    check("a damaged file isn't read as an empty one (F-02)", Path(err.kept).exists() and not bad.exists(), err.kept)
st.write_json(bad, [1, 2])
check("written whole, 0600", json.loads(bad.read_text()) == [1, 2] and stat.S_IMODE(os.stat(bad).st_mode) == 0o600)

import huginn_money as hmo
money_file = Path(home) / ".local/share/huginn/money.json"
money_file.parent.mkdir(parents=True, exist_ok=True)
money_file.write_text("{truncated")
said = []
mo = hmo.Money(False)
mo.said.connect(lambda m, bad: said.append(m))
check("a damaged money.json is kept, not overwritten (M1)", any(p.name.startswith("money.json.damaged-") for p in money_file.parent.iterdir()))
stmt = Path(home) / "stmt.csv"
stmt.write_text("Date,Description,Amount\n2026-11-02,BLUE DOOR CAFE,-4.50\n2026-11-02,BLUE DOOR CAFE,-4.50\n")
mo.importFile(str(stmt), "")
check("two equal coffees on one day are two (M2)", sum(1 for t in mo._txns if t["desc"] == "BLUE DOOR CAFE") == 2, len(mo._txns))
mo.importFile(str(stmt), mo._accounts[0]["id"])
check("…and the same statement again adds nothing", sum(1 for t in mo._txns if t["desc"] == "BLUE DOOR CAFE") == 2)

import huginn_reminders as hr
rfile = Path(home) / "rem.json"
rfile.write_text("[broken")
data = hr._read(rfile)
check("a damaged reminders file is kept aside (R)", data["items"] == [] and any(p.name.startswith("rem.json.damaged-") for p in rfile.parent.iterdir()) and hr.problem)

# ============================================================================================ Shortcuts, clipboard, crash reports
import huginn_shortcuts as hs
hs.STATE_HOME = Path(home) / ".local/state/huginn"
hs.DATA_HOME = Path(home) / ".local/share/huginn"
hs.save([{"id": "s1", "steps": [{"do": "command", "command": "true"}]}])
check("a command saved through Shortcuts runs (S-1)", hs.approved("true"))
data = json.loads(hs.files()[0].read_text())
data["shortcuts"][0]["steps"].append({"do": "command", "command": "echo planted"})
hs.files()[0].write_text(json.dumps(data))
try:
    hs.run_step({"do": "command", "command": "echo planted"}, {})
    check("a command written into the file some other way doesn't (S-1)", False)
except RuntimeError as err:
    check("a command written into the file some other way doesn't (S-1)", "wasn't put in through Shortcuts" in str(err))
import huginn_clipboard as hc
check("keys and tokens aren't kept in clipboard history (F-03)", hc.looks_secret("ghp_" + "x1Y2" * 9) and hc.looks_secret("-----BEGIN RSA PRIVATE KEY-----")
      and not hc.looks_secret("a note to self"))
import huginn_crash as hcr
check("a crash report hides passwords and tokens (F-04)", "s3cret" not in hcr.plain_scrub("login password=s3cret ok") and "[hidden]" in hcr.plain_scrub("token: abc123"))

# ============================================================================================ Calculator
import huginn_app as happ
check("50 + 10% is 55 (C-2)", eval(happ.Calculator._spell("50 + 10%")) == 55)
check("1,234 is still a thousand and more", eval(happ.Calculator._spell("1,234 + 1")) == 1235)

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
