#!/usr/bin/env python3
"""Messages as one inbox (asked for in testing on the PC, 2026-11-29: "different from Matrix", then "drop Discord, focus
on phone texts, Telegram, Signal"): the phone's texts as chats (through Phone's link; names from Contacts; read, sent
through the phone, new ones to a number), each chat saying which service it's on (from its bridge's state, else its
people's addresses), the strip showing all of them or one, Services listing what can be connected (no Discord), and
connecting one opening a chat with its bridge. Then the window (demo).
Usage: messages_services_test.py <kit root>  (not as root; no server or phone is reached)"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="messages-svc-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

if not WINDOW:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra)


def settle(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def model_checks():
    import huginn_messages as hm
    me = "@astrid:huginn.example"
    ok("a chat's service from its people: Telegram's, Signal's, WhatsApp's; Discord isn't one any more", [hm.network_of([me, u], "", me) for u in (
        "@telegram_123:huginn.example", "@signal_5f1c:huginn.example", "@whatsapp_4790:huginn.example", "@discord_8812:huginn.example")]
       == ["telegram", "signal", "whatsapp", "matrix"] and "discord" not in hm.NETWORKS)
    ok("…from its bridge's own word first (and Facebook's is Messenger)", hm.network_of([me, "@ingrid:matrix.org"], "facebook", me) == "messenger"
       and hm.network_of([me, "@telegram_1:x"], "signal", me) == "signal")
    ok("…and plain Matrix otherwise (a name like a bridge's on someone else isn't one)", hm.network_of([me, "@ingrid:matrix.org", "@telegramfan:matrix.org"], "", me) == "matrix")

    vcf = Path(home) / "d/huginn/contacts.vcf"
    vcf.parent.mkdir(parents=True, exist_ok=True)
    vcf.write_text("BEGIN:VCARD\nVERSION:3.0\nFN:Rosa Lind\nTEL;TYPE=CELL:+1 (718) 555-0142\nEND:VCARD\n")
    m = hm.Messages(demo=True)
    nets = {n["id"]: n for n in m.networks}
    ok("the demo's chats: texts first, then Matrix, Signal, Telegram", [n["id"] for n in m.networks] == ["texts", "matrix", "signal", "telegram"]
       and nets["telegram"]["unread"] == 1 and nets["texts"]["unread"] == 1, m.networks)
    texts = {r["name"]: r for r in m.rooms if r["network"] == "texts"}
    ok("texts: a number in Contacts by its name, one that isn't by its number", set(texts) == {"Rosa Lind", "+46701234567"} and texts["Rosa Lind"]["unread"] == 1, list(texts))
    m.open(texts["Rosa Lind"]["id"])
    thread = m.thread
    ok("…a conversation: theirs and mine, in order, read once open", [t["body"] for t in thread] == ["Landed! Grabbing my bag", "I'm parked by door 3", "On my way out now"]
       and thread[1]["mine"] and not thread[0]["mine"] and thread[0]["name"] == "Rosa Lind" and m.current["unread"] == 0 and m.current["deviceName"] == "Astrid's Pixel")
    m.send("Be right there")
    ok("…a text sent through the phone", m.thread[-1]["body"] == "Be right there" and m.thread[-1]["mine"])
    ok("…no files as texts (said so)", m.sendFile("/etc/hostname") is None)
    ok("a phone number starts a text: the conversation there is opened", m.startChat("+46 70 123 45 67") == "" and m.current["name"] == "+46701234567")
    ok("…or a new one", m.startChat("+1 555 0100") == "" and m.current["id"] == "sms:pixel:new:15550100" and m.current["network"] == "texts")
    m._state = "signin"
    ok("with texts, the inbox shows without a Matrix account", m.inbox and [x["id"] for x in m.services if x["needsMatrix"]][:1] == ["signal"]
       and m.connectService("signal", "") != "")
    m._state = "ready"
    calls = []
    pt = hm.PhoneTexts(lambda: calls.append("changed"))
    pt._bus = object()
    pt._call = lambda method, args=None, sig=None, timeout=3000: ('{"p": {"name": "Pixel", "here": true, "threads": []}}',) if method == "Texts" else (True, "Sent.")
    pt.read()
    ok("Phone's link read over D-Bus, and a change passed on", pt.data == {"p": {"name": "Pixel", "here": True, "threads": []}} and calls == ["changed"])
    ok("…and a text sent through it", pt.send("p", "+15550100", "hi") == (True, "Sent."))
    m.showOnly("telegram")
    ok("one service at a time", [r["name"] for r in m.rooms] == ["Magnus"] and m.only == "telegram")
    m.showOnly("nonsense")
    ok("…or all of them", {r["network"] for r in m.rooms} == {"texts", "matrix", "signal", "telegram"} and len(m.rooms) == 8 and m.only == "", len(m.rooms))
    svc = {s["id"]: s for s in m.services}
    ok("Services: texts (through Phone), Matrix (an account), the bridged ones; no Discord", list(svc)[:4] == ["texts", "matrix", "signal", "telegram"]
       and "discord" not in svc and svc["texts"]["how"] == "phone" and svc["texts"]["connected"] and svc["matrix"]["how"] == "account"
       and svc["telegram"]["connected"] and not svc["whatsapp"]["connected"] and "Linked devices" in svc["whatsapp"]["note"])
    said = []
    m.said.connect(lambda t, bad: said.append(t))
    ok("connecting: the usual bridge on your own server", m.connectService("whatsapp", "") == "" and "@whatsappbot:huginn.example" in said[-1], said)
    ok("…or one you name; nonsense refused", m.connectService("whatsapp", "@wa:bridges.example") == "" and "@wa:bridges.example" in said[-1]
       and m.connectService("whatsapp", "not an address") != "" and m.connectService("carrier-pigeon", "") != "")

    class Room:
        room_id = "!x"

    class Ev:
        type = "m.bridge"
        source = {"content": {"protocol": {"id": "Telegram", "displayname": "Telegram"}}}
    asyncio.run(m._on_unknown(Room(), Ev()))
    ok("a room's m.bridge state is heard", m._bridges.get("!x") == "telegram")


# ---------------------------------------------------------------- the window (demo)
import huginn_app as ha  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402


def items(item):
    for k in item.childItems():
        yield k
        yield from items(k)


def checks(engine):
    root = engine.rootObjects()[0]
    ctx = qmlContext(root)

    def ev(code):
        x = QQmlExpression(ctx, root, code)
        v = x.evaluate()
        if x.hasError():
            raise RuntimeError(f"{code}: {x.error().toString()}")
        return v[0] if isinstance(v, tuple) else v

    def find(name):
        return next((k for k in items(root.contentItem()) if k.objectName() == name), None)
    settle(500)
    ok("the window: the services along the top, texts among them", find("filters").property("visible") and find("only-telegram") is not None
       and find("only-texts") is not None and find("only-discord") is None)
    badge = find("net-!r3")
    ok("…a Telegram chat's face says Telegram", badge is not None and badge.property("visible") and find("net-!r1").property("visible") is False)
    ev("Backend.showOnly('telegram')")
    settle(150)
    ok("…one service: the strip shows its chats", find("strip").property("count") == 1)
    ev("Backend.showOnly('')")
    ev("Backend.open('!r3')")
    settle(150)
    ok("the Services button is there", find("servicesBtn") is not None)
    ev("Backend.open(Backend.rooms.filter(function (r) { return r.network === 'texts' })[0].id)")
    settle(150)
    ok("a text conversation: through which phone, no Leave, Text… to write", ev("texting") is True and find("writer").property("placeholder").startswith("Text ")
       and json.loads(ev("JSON.stringify(Backend.current.deviceName)")) == "Astrid's Pixel")
    ev("Backend.open('!r3')")
    settle(100)
    ok("…the chat says where it is", json.loads(ev("JSON.stringify(Backend.current.networkName)")) == "Telegram")
    ev("sheet = { kind: 'services' }")
    settle(150)
    ok("Services: the sheet lists them, with Connect", find("services").property("visible") and find("connect-whatsapp") is not None)
    ok("no QML complaints", not heard, heard[:4])
    QGuiApplication.instance().quit()


def run(engine):
    try:
        checks(engine)
    except Exception as err:                                       # noqa: BLE001
        import traceback
        traceback.print_exc()
        ok("the window checks ran through", False, repr(err))
        QGuiApplication.instance().quit()


heard = []


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        self.warnings.connect(lambda ws: heard.extend(w.toString() for w in ws if "propagateSize" not in w.toString()))
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


if not WINDOW:
    model_checks()
    import subprocess
    out = subprocess.run([sys.executable, __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=240).stdout
    print(out.rsplit("\n", 2)[0] if out.strip() else "FAIL the window checks didn't run")
    last = out.strip().splitlines()[-1] if out.strip() else "0 passed, 1 failed"
    w_ok, w_bad = int(last.split()[0]), int(last.split()[2])
    passed, failed = passed + w_ok, failed + w_bad
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 24 else 0)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "messages", "--demo", "--shot", os.path.join(home, "shot.png")]
os.environ["HUGINN_SHOT_DELAY"] = "600000"
try:
    ha.main()
except SystemExit:
    pass
print(f"{passed} passed, {failed} failed")
