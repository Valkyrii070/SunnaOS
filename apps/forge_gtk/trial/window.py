"""One visible WebView. Adwaita owns the tab selection, CodeMirror the states."""
import json
import os
import queue
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
gi.require_version("Soup", "3.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Soup, WebKit

from channel import ORIGIN, POLICY, receive, resource
from results import ROOT

PAGE = ORIGIN + "index.html"
FILES = ("player.gd", "camera.gd")


def serve(request):
    entry = resource(request.get_uri())
    data = (ROOT / entry[0]).read_bytes() if entry else b""
    stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
    response = WebKit.URISchemeResponse.new(stream, len(data))
    response.set_status(200 if entry else 404, None)
    headers = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
    headers.append("Content-Security-Policy", POLICY)
    response.set_http_headers(headers)
    response.set_content_type((entry[1] if entry else "text/plain") + "; charset=utf-8")
    request.finish_with_response(response)


def policy(view, decision, kind):
    if kind == WebKit.PolicyDecisionType.RESPONSE:
        return False
    if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION or decision.get_navigation_action().get_request().get_uri() != PAGE:
        decision.ignore()
        return True
    return False


def editor():
    context = WebKit.WebContext.new()
    context.register_uri_scheme("forge-editor", serve)
    view = WebKit.WebView(web_context=context, network_session=WebKit.NetworkSession.new_ephemeral())
    settings = view.get_settings()
    settings.set_enable_developer_extras(os.getenv("FORGE_DEBUG_WEB") == "1")
    settings.set_enable_write_console_messages_to_stdout(True)
    settings.set_allow_file_access_from_file_urls(False)
    settings.set_allow_universal_access_from_file_urls(False)
    settings.set_enable_webgl(False)
    settings.set_enable_webaudio(False)
    settings.set_javascript_can_open_windows_automatically(False)
    view.connect("decide-policy", policy)
    return view


class Window:
    def __init__(self):
        self.app = Adw.Application(application_id="org.huginn.ForgeTrial", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.events = queue.Queue()
        self.copies = {}
        self.warned = False
        self.switch_req = 0
        self.collect = False

    def run(self, driver):
        self.app.connect("activate", self.open, driver)
        self.app.run([])

    def open(self, app, driver):
        self.window = Adw.ApplicationWindow(application=app, title="Forge trial", default_width=960, default_height=680)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.window.set_content(box)
        box.append(Adw.HeaderBar())
        # Empty page widgets act as selectors. Keeping the view mounted prevents
        # focus and composition from being reset by a widget reparent.
        self.tabs = Adw.TabView()
        self.tabs.set_shortcuts(Adw.TabViewShortcuts(0))
        self.pages = {}
        for name in FILES:
            page = self.tabs.append(Gtk.Box())
            page.set_title(name)
            self.pages[name] = page
        self.tabs.connect("close-page", lambda *_: True)
        self.tabs.connect("notify::selected-page", self.selected)
        self.bar = Adw.TabBar(view=self.tabs, autohide=False, sensitive=False)
        box.append(self.bar)
        box.append(self.tabs)
        self.status = Gtk.Label(label="Starting the editor…")
        box.append(self.status)
        self.view = editor()
        self.view.set_vexpand(True)
        box.append(self.view)
        manager = self.view.get_user_content_manager()
        manager.connect("script-message-received::forge", self.message)
        manager.register_script_message_handler("forge", None)
        self.view.connect("web-process-terminated", lambda _, why: self.error(str(why)))
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.window.add_controller(keys)
        self.window.present()
        self.view.grab_focus()
        self.view.load_uri(PAGE)
        threading.Thread(target=driver, daemon=True).start()

    def key(self, controller, key, code, modifiers):
        handled = time.monotonic()
        char = Gdk.keyval_to_unicode(key)
        if self.collect and char and chr(char).isprintable() and not modifiers & (
                Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
            self.events.put(dict(type="key", stamp=controller.get_current_event_time(), handled=handled))
        return False

    def selected(self, tabs, spec):
        name = tabs.get_selected_page().get_title()
        self.send("show", name, req=self.switch_req)
        self.switch_req = 0

    def switch(self, name, req):
        self.switch_req = req
        self.tabs.set_selected_page(self.pages[name])

    def send(self, kind, name, **fields):
        payload = json.dumps(dict(v=1, type=kind, doc=name, **fields))
        args = GLib.Variant("a{sv}", {"msg": GLib.Variant("s", payload)})
        self.view.call_async_javascript_function("forge.receive(msg)", -1, args, None, None, None, self.sent)

    def sent(self, view, result):
        try:
            view.call_async_javascript_function_finish(result)
        except GLib.Error as exc:
            self.error(str(exc))

    def error(self, reason):
        self.events.put(dict(type="error", text=reason))

    def message(self, manager, value):
        try:
            msg = receive(value.to_string(), self.copies)
        except (ValueError, OverflowError, RecursionError):
            if not self.warned:
                print("Dropped an invalid page message", flush=True)
                self.warned = True
            return
        msg["received"] = time.monotonic()
        kind = msg["type"]
        if kind == "wants":
            items = [{"label": f"member_{i:03d}", "type": "variable"} for i in range(200)]
            self.send("answer", msg["doc"], req=msg["req"], items=items)
        elif kind == "command":
            action = msg["id"]
            self.status.set_text("Action: " + action)
            if action in ("next", "previous"):
                self.switch(FILES[1] if msg["doc"] == FILES[0] else FILES[0], 0)
            elif action == "save":
                self.send("flush", msg["doc"], req=0)
                msg["flush"] = True
            elif action == "palette":
                self.status.set_text("Command palette opened (trial stub)")
        elif kind == "flushed" and msg["req"] == 0:
            self.status.set_text(f"Save stub — flushed v{msg['version']}")
        if kind in ("paint", "listed") or (kind == "changed" and self.collect):
            self.next_frame(msg)
        self.events.put(msg)

    def next_frame(self, msg):
        clock = self.view.get_frame_clock()

        def painted(clock):
            end = time.monotonic()
            epoch_ms = time.time_ns() / 1e6
            clock.disconnect(handler)
            # Presentation feedback can still be pending when GTK finishes painting.
            timings = clock.get_current_timings()
            presentation = timings.get_presentation_time() if timings else 0
            self.events.put(dict(type="frame", source=msg, end=end, epoch_ms=epoch_ms,
                                 frame=clock.get_frame_time(), presentation=presentation or None))

        handler = clock.connect("after-paint", painted)
        self.view.queue_draw()
