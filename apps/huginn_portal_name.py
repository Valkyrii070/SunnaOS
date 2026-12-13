"""Tell the desktop portal which app is asking, on the connection the question goes out on.

The portal keeps what the person allowed by app. It knows a sandboxed app by its sandbox; one of Sunna's own apps has to
say its name. Qt says it on Qt's own connection only, and Picker, the colour panel and Screenshot ask through GLib's. A
question from an app without a name shows as "Allow Apps to…", and one "Allow" there is kept for every program without a name.
"""
REGISTRY = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.host.portal.Registry")
PATIENCE_MS = 10000                                           # the portal may have to start first


def said_who(bus, then) -> None:
    """Says this app's name on `bus`, then calls then() once, also when the portal won't hear it (it's older, or it isn't there).
    Said before every question: the portal forgets names when it restarts, and answers a repeat with a harmless error."""
    from gi.repository import Gio, GLib
    from PySide6.QtGui import QGuiApplication
    name = QGuiApplication.desktopFileName()
    if not name:
        then()
        return

    def answered(source, result) -> None:
        try:
            source.call_finish(result)
        except GLib.Error:                                    # (said already, or no such door: the question still goes out)
            pass
        then()
    bus.call(*REGISTRY, "Register", GLib.Variant("(sa{sv})", (name, {})), None, Gio.DBusCallFlags.NONE, PATIENCE_MS, None, answered)
