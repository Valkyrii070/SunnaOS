//! The compositor on the session bus.
//!
//! It answers as `org.huginn.Compositor` at /org/huginn/Compositor, the same interface Huginn's earlier preview
//! compositor had, so the session daemon (huginn_sessiond.py: idle time, dimming, locking, the screen off) works
//! with it unchanged; and it adds what the shell needs from a compositor (bring an app's window forward, minimise or
//! close the window in front, the list of windows).
//!
//! It tells the shell (`org.huginn.Shell`) which window is in front and when Super, Super+Space and Print were
//! pressed, and the session daemon (`org.huginn.Session.Key`) about the volume, brightness, media and power keys.
//!
//! The bus lives on a thread of its own. Calls that need the compositor's state go to the event loop over a calloop
//! channel; the answer comes back over a std channel (waited for at most a second).

use std::{
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU64, Ordering},
        mpsc,
    },
    time::{Duration, Instant},
};

use smithay::reexports::calloop::channel::Sender as LoopSender;
use tracing::{info, warn};

use erased::Body as _;

/// What the bus asks of the compositor's event loop.
pub enum Request {
    Lock,
    /// The computer is about to sleep: lock, and say so once the lock screen is on screen (logind waits for that,
    /// so waking shows the lock screen at once instead of starting it then).
    LockForSleep(mpsc::Sender<()>),
    /// Awake again: someone woke it on purpose, so the screen comes on (it may have been switched off before the
    /// computer slept, and the key that woke it never reaches us) and the idle time starts again.
    Woke,
    /// Ctrl+V into the window that has the keyboard (clipboard history's pick)
    Paste,
    /// An app is starting: the busy pointer until its window appears.
    Launching,
    /// logind's "unlock the session" (`loginctl unlock-session`, from a text console if the lock screen ever can't).
    /// `console_since`: when the seat's active session started, if it's a local text console of the same person
    /// (`console_session`); None when it isn't (then the unlock is refused: see `unlock_now`).
    Unlock { console_since: Option<std::time::SystemTime> },
    Blank(bool),
    Windows(mpsc::Sender<String>),
    ActivateApp(Vec<String>, mpsc::Sender<bool>),
    WindowAction(String),
    /// Something done to one window, by the id the window list gives it: "activate", "minimise", "close",
    /// "toggle" (hide it if it's in front, else bring it forward), "maximise".
    WindowDo(u64, String),
    /// The shell's Overview: "close", "toggle", "activate:ID", "dim:ID,ID…"
    OverviewDo(String),
    /// Spaces: "switch:N", "add", "remove:N", "rename:N:name", "move:ID:N", "reorder:A:B"
    SpaceDo(String),
    /// Where the dock's tiles are, and how windows hide into them (JSON)
    DockLayout(String),
    /// Pictures of every screen (capture.rs): JSON, [{"path", "w", "h", "name", "x", "y", "lw", "lh"}]
    Capture(mpsc::Sender<String>),
    /// The screens, as kscreen-doctor -j lists them (displays.rs)
    Displays(mpsc::Sender<String>),
    /// One change to one screen ("mode.1920x1080@60000", "scale.1.25"…): "" when done, else why not
    ConfigureDisplay(String, String, mpsc::Sender<String>),
    /// Night light: the colour temperature, in kelvin (6500: off)
    NightLight(u32),
    /// An app (its bus name) is judging colour, or has stopped (displays.rs: night light can step aside)
    JudgeColour(String, bool),
    /// A small picture of one window, for the dock's window cards: JSON {"path", "w", "h"}, or ""
    WindowPicture(u64, mpsc::Sender<String>),
    /// Mice and touchpads (input.rs): JSON
    Pointers(mpsc::Sender<String>),
    /// One setting on one of them: device, setting, value (JSON): "" when done, else why not
    SetPointer(String, String, String, mpsc::Sender<String>),
    /// Settings changed the keyboard's layouts or key repeat
    ReloadInput,
    /// Settings changed accessibility (colour filters, sticky and bounce keys, Reduce Motion)
    ReloadAccess,
    /// The keyboard layouts and the one in use: JSON {"layouts": ["us", "de"], "names", "active"}
    KeyboardLayout(mpsc::Sender<String>),
    /// Use one of them by its place (-1: the next)
    SetKeyboardLayout(i32),
    /// Keys and the mouse from afar (afar.rs: Phone's remote control)
    Afar(crate::afar::Afar),
    /// Screen Sharing (rdp.rs): start (screen, port, name, password, certificate, key): "" when listening, else why
    /// not; stop; how it's going (JSON), which also keeps it going.
    #[cfg(feature = "rdp")]
    /// output, port, user, password, cert, key, control (the viewer may use it, not only see it), clipboard (shared
    /// both ways)
    ShareStart(String, u16, String, String, String, String, bool, bool, mpsc::Sender<String>),
    #[cfg(feature = "rdp")]
    ShareStop,
    #[cfg(feature = "rdp")]
    ShareStatus(mpsc::Sender<String>),
    /// Sign out: the apps are asked to close, then the compositor ends, and with it the session (so the sign-in
    /// screen comes back: ending it through logind takes SDDM's helper down too, which SDDM takes for a crash).
    SignOut,
}

/// What the compositor tells others over the bus.
#[derive(Debug, Clone)]
pub enum Outgoing {
    /// The window in front changed (caption, app, desktop file id, maximised): org.huginn.Shell.Active.
    Active(String, String, String, bool),
    /// Super on its own.
    Launcher,
    /// Super+Space (with nothing typed).
    Search,
    /// A key for the shell (org.huginn.Shell.Key): "today" (Super+T)…
    ShellKey(String),
    /// Print ("screen") and Shift+Print / Super+Shift+S ("choose").
    Screenshot(String),
    /// A hardware key, by the session daemon's name for it ("volumeUp", "playPause"…).
    Key(String),
    /// logind's LockedHint for this session.
    LockedHint(bool),
    /// The windows changed (JSON, as `Windows` gives them): org.huginn.Shell.Windows.
    Windows(String),
    /// The Overview opened (where each window is in it) or closed: org.huginn.Shell.Overview.
    Overview(String),
    /// A dragged window would snap there ("" none): org.huginn.Shell.SnapPreview.
    SnapPreview(String),
    /// After snapping one: the other half, and the windows that could fill it: org.huginn.Shell.SnapAssist.
    SnapAssist(String),
    /// Alt+Tab: the windows and the one picked ("" when it's over): org.huginn.Shell.Switcher.
    Switcher(String),
}

/// What the bus thread can read without asking the event loop.
#[derive(Clone)]
pub struct Shared {
    pub start: Instant,
    /// Milliseconds since `start` at the last touch of a key, the mouse or the screen.
    pub last_input_ms: Arc<AtomicU64>,
    /// Something asked not to be left idle (a video playing full screen: idle-inhibit).
    pub inhibited: Arc<AtomicBool>,
    pub locked: Arc<AtomicBool>,
}

impl Shared {
    pub fn new() -> Self {
        Shared {
            start: Instant::now(),
            last_input_ms: Arc::new(AtomicU64::new(0)),
            inhibited: Arc::new(AtomicBool::new(false)),
            locked: Arc::new(AtomicBool::new(false)),
        }
    }

    pub fn touched(&self) {
        self.last_input_ms
            .store(self.start.elapsed().as_millis() as u64, Ordering::Relaxed);
    }

    fn idle_ms(&self) -> u64 {
        if self.inhibited.load(Ordering::Relaxed) && !self.locked.load(Ordering::Relaxed) {
            return 0;
        }
        (self.start.elapsed().as_millis() as u64).saturating_sub(self.last_input_ms.load(Ordering::Relaxed))
    }
}

impl Default for Shared {
    fn default() -> Self {
        Self::new()
    }
}

// ------------------------------------------------------------------------------------------- who may ask
/// Who may drive the session from the bus (type and click, paste, start Screen Sharing, take pictures of the screen
/// or a window, change a screen, sign out; the window list and anything done to windows, spaces, the Overview or the
/// dock; screens off, night light, colour judging, mice and keyboard layouts, pausing shortcuts): Huginn's own
/// programs, run from where the system put them. (What's left open only reads or locks: idle time, locked, Lock,
/// frame stats, the screens', mice's and layouts' lists, the busy pointer, reading settings again.) Any program
/// the person ran could before, with no password and no prompt: the bus only keeps out other users.
///
/// A caller is Huginn's own when its program is one of Huginn's (/usr/bin/huginn*, /usr/libexec/huginn*,
/// /usr/lib/huginn*), or Python running a script from Huginn's own folders (/usr/share/huginn-apps, -shell, -os:
/// root's, not the person's), with nothing of its own slipped in (-c or -m, LD_PRELOAD, PYTHONPATH and the like).
/// That is not a wall against a program already running as the person and set on getting in (none exists on a
/// desktop without sandboxes), but it closes the open door, and every refusal is logged with the caller's process.
/// HUGINN_DEV=1 (running from a checkout) lets anyone.
pub(crate) fn huginn_program(pid: u32) -> bool {
    let Ok(exe) = std::fs::read_link(format!("/proc/{pid}/exe")) else { return false };
    let exe = exe.to_string_lossy().into_owned();
    if slipped_in(pid) {
        return false;
    }
    if ["/usr/bin/huginn", "/usr/libexec/huginn", "/usr/lib/huginn"].iter().any(|d| exe.starts_with(d)) {
        return true;
    }
    if !exe.starts_with("/usr/bin/python3") {
        return false;
    }
    let Ok(cmd) = std::fs::read(format!("/proc/{pid}/cmdline")) else { return false };
    let mut args = cmd.split(|b| *b == 0).skip(1);
    while let Some(arg) = args.next() {
        match arg {
            b"-c" | b"-m" | b"-" => return false,
            b"-W" | b"-X" => {
                args.next();
            }
            a if a.starts_with(b"-") => {}
            script => {
                let script = String::from_utf8_lossy(script);
                return ["/usr/share/huginn-apps/", "/usr/share/huginn-shell/", "/usr/share/huginn-os/"].iter().any(|d| script.starts_with(d))
                    && !script.contains("/../");
            }
        }
    }
    false
}

/// Code of its own slipped into a program by its environment (LD_PRELOAD, PYTHONPATH and the like).
pub(crate) fn slipped_in(pid: u32) -> bool {
    let env = std::fs::read(format!("/proc/{pid}/environ")).unwrap_or_default();
    const SLIPPED: [&str; 7] = ["LD_PRELOAD=", "LD_AUDIT=", "PYTHONPATH=", "PYTHONHOME=", "PYTHONSTARTUP=", "PYTHONINSPECT=", "PYTHONEXECUTABLE="];
    env.split(|b| *b == 0).any(|v| SLIPPED.iter().any(|k| v.starts_with(k.as_bytes()) && v.len() > k.len()))
}

/// Whether the caller of `what` is one of Huginn's own programs (huginn_program); refusals logged. A connection's
/// unique name is never used again on a bus, so the answer is kept for it.
async fn allowed(conn: &zbus::Connection, hdr: &zbus::message::Header<'_>, what: &str) -> zbus::fdo::Result<()> {
    static DEV: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    if *DEV.get_or_init(|| std::env::var("HUGINN_DEV").as_deref() == Ok("1")) {
        return Ok(());
    }
    static KNOWN: std::sync::Mutex<Option<std::collections::HashMap<String, bool>>> = std::sync::Mutex::new(None);
    let Some(sender) = hdr.sender().map(|s| s.to_string()) else {
        return Err(zbus::fdo::Error::AccessDenied("No caller to check.".into()));
    };
    let known = KNOWN.lock().ok().and_then(|k| k.as_ref().and_then(|k| k.get(&sender).copied()));
    let (ok, pid) = match known {
        Some(ok) => (ok, None),
        None => {
            let pid = conn
                .call_method(Some("org.freedesktop.DBus"), "/org/freedesktop/DBus", Some("org.freedesktop.DBus"), "GetConnectionUnixProcessID", &(sender.as_str(),))
                .await
                .ok()
                .and_then(|reply| reply.body().deserialize::<u32>().ok());
            let ok = pid.is_some_and(huginn_program);
            if let Ok(mut k) = KNOWN.lock() {
                let k = k.get_or_insert_with(Default::default);
                if k.len() > 512 {
                    k.clear();
                }
                k.insert(sender.clone(), ok);
            }
            (ok, pid)
        }
    };
    if ok {
        if matches!(what, "ShareStart" | "Capture" | "SignOut") {
            info!(what, sender, ?pid, "Asked by one of Huginn's programs");
        }
        Ok(())
    } else {
        warn!(what, sender, ?pid, "A program that isn't one of Huginn's asked: refused");
        Err(zbus::fdo::Error::AccessDenied(format!("Only Huginn's own programs may use {what}.")))
    }
}

struct Compositor {
    to_loop: LoopSender<Request>,
    shared: Shared,
}

impl Compositor {
    #[cfg(feature = "rdp")]
    #[allow(clippy::too_many_arguments)]
    fn share(&self, output: &str, port: u16, user: &str, password: &str, cert: &str, key: &str, control: bool, clipboard: bool) -> String {
        let (tx, rx) = mpsc::channel();
        let ask = Request::ShareStart(output.into(), port, user.into(), password.into(), cert.into(), key.into(), control, clipboard, tx);
        if self.to_loop.send(ask).is_err() {
            return "The compositor didn't answer.".into();
        }
        rx.recv_timeout(Duration::from_secs(8)).unwrap_or_else(|_| "The compositor didn't answer in time.".into())
    }
}

#[zbus::interface(name = "org.huginn.Compositor")]
impl Compositor {
    /// How long since anyone touched the computer, in milliseconds (0 while something keeps it awake).
    fn idle_time(&self) -> u64 {
        self.shared.idle_ms()
    }

    fn lock(&self) {
        let _ = self.to_loop.send(Request::Lock);
    }

    /// Settings › Keyboard shortcuts changed: read ~/.config/huginn/shortcuts.json again.
    fn reload_shortcuts(&self) {
        crate::shortcuts::load();
    }

    /// Settings is listening for the keys of a shortcut (true) or done (false): shortcuts wait meanwhile.
    async fn pause_shortcuts(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, on: bool) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "PauseShortcuts").await?;
        crate::shortcuts::pause(on);
        Ok(())
    }

    /// Clipboard history picked something: Ctrl+V into the window in front, once the history's panel has gone.
    async fn paste(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "Paste").await?;
        let _ = self.to_loop.send(Request::Paste);
        Ok(())
    }

    /// The shell started an app: the pointer shows it's busy (the realm's turning drop) until a new window
    /// appears, or for 8 seconds at most.
    fn launching(&self) {
        let _ = self.to_loop.send(Request::Launching);
    }

    fn locked(&self) -> bool {
        self.shared.locked.load(Ordering::Relaxed)
    }

    /// Screens off (true) or on again (false).
    async fn blank(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, off: bool) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "Blank").await?;
        let _ = self.to_loop.send(Request::Blank(off));
        Ok(())
    }

    /// Screen Sharing: this computer's screens over RDP (rdp.rs), only with Network Level Authentication, `user`
    /// and `password` (12 letters and digits or more), TLS with `cert` and `key` (PEM files). `output` "" is the
    /// first screen, "*" all of them side by side, else a screen's name (DP-1…). The viewer may use it (not only see
    /// and hear it); the clipboard isn't shared (ShareStartWith chooses both).
    /// "" when listening, else why not, in words for the person. It stops with `share_stop`, or when
    /// `share_status` hasn't been asked for 20 seconds.
    #[cfg(feature = "rdp")]
    #[allow(clippy::too_many_arguments)]
    async fn share_start(
        &self,
        #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection,
        output: &str,
        port: u16,
        user: &str,
        password: &str,
        cert: &str,
        key: &str,
    ) -> String {
        if allowed(conn, &hdr, "ShareStart").await.is_err() {
            return "Only Huginn's Screen Sharing can start sharing.".into();
        }
        self.share(output, port, user, password, cert, key, true, false)
    }

    /// ShareStart, choosing whether the viewer may use the computer (`control`; else they only see and hear it) and
    /// whether the clipboard is shared both ways (`clipboard`).
    #[cfg(feature = "rdp")]
    #[allow(clippy::too_many_arguments)]
    async fn share_start_with(
        &self,
        #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection,
        output: &str,
        port: u16,
        user: &str,
        password: &str,
        cert: &str,
        key: &str,
        control: bool,
        clipboard: bool,
    ) -> String {
        if allowed(conn, &hdr, "ShareStart").await.is_err() {
            return "Only Huginn's Screen Sharing can start sharing.".into();
        }
        self.share(output, port, user, password, cert, key, control, clipboard)
    }

    #[cfg(feature = "rdp")]
    fn share_stop(&self) {
        let _ = self.to_loop.send(Request::ShareStop);
    }

    /// {"on": false} or {"on": true, "output", "port", "viewers": [their addresses]}
    #[cfg(feature = "rdp")]
    async fn share_status(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection) -> String {
        // (asking keeps sharing on: only Huginn's own may)
        if allowed(conn, &hdr, "ShareStatus").await.is_err() {
            return "{\"on\":false}".into();
        }
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::ShareStatus(tx)).is_err() {
            return "{\"on\":false}".into();
        }
        rx.recv_timeout(Duration::from_secs(1)).unwrap_or_else(|_| "{\"on\":false}".into())
    }

    /// Keys and the mouse from afar (Phone's remote control; afar.rs), through the same paths as a real keyboard
    /// and mouse. The pointer moved by `dx`, `dy` (desktop pixels).
    async fn pointer_by(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, dx: f64, dy: f64) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "PointerBy").await?;
        let _ = self.to_loop.send(Request::Afar(crate::afar::Afar::By(dx, dy)));
        Ok(())
    }

    /// A mouse button (evdev code: 272 left, 273 right, 274 middle) pressed or let go.
    async fn pointer_button(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, button: u32, pressed: bool) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "PointerButton").await?;
        let _ = self.to_loop.send(Request::Afar(crate::afar::Afar::Button(button, pressed)));
        Ok(())
    }

    /// Smooth scrolling, in pixels: right and down are positive.
    async fn scroll(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, dx: f64, dy: f64) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "Scroll").await?;
        let _ = self.to_loop.send(Request::Afar(crate::afar::Afar::Scroll(dx, dy)));
        Ok(())
    }

    /// A key (evdev code) pressed or let go.
    async fn key(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, code: u32, pressed: bool) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "Key").await?;
        let _ = self.to_loop.send(Request::Afar(crate::afar::Afar::Key(code, pressed)));
        Ok(())
    }

    /// Characters, typed with the keys the layout in use has for them (one it hasn't is skipped).
    async fn type_text(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, text: &str) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "TypeText").await?;
        let text: String = text.chars().take(2000).collect();
        let _ = self.to_loop.send(Request::Afar(crate::afar::Afar::Text(text)));
        Ok(())
    }

    /// Pictures of the screens, for Print, the Screenshot app and the desktop portal: JSON, one entry per screen,
    /// [{"path": a raw picture in $XDG_RUNTIME_DIR (huginn_capture.py reads it), "w", "h" in pixels, "x", "y", "lw",
    /// "lh": where the screen is on the desktop}], or "" when it can't be done.
    async fn capture(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection) -> String {
        if allowed(conn, &hdr, "Capture").await.is_err() {
            return String::new();
        }
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::Capture(tx)).is_err() {
            return String::new();
        }
        // a slow computer (or a virtual one) can take a while to draw the screen again
        rx.recv_timeout(Duration::from_secs(15)).unwrap_or_default()
    }

    /// Frame times on each screen over the last second (frames.rs), for the frame-time display.
    fn frame_stats(&self) -> String {
        crate::frames::report()
    }

    /// The game stats overlay: the frames of the window a game plays in, per screen (frames.rs: game_report).
    fn game_stats(&self) -> String {
        crate::frames::game_report()
    }

    /// The screens, in kscreen-doctor's JSON (`kscreen-doctor -j`), for Settings › Displays.
    fn displays(&self) -> String {
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::Displays(tx)).is_err() {
            return String::new();
        }
        rx.recv_timeout(Duration::from_secs(1)).unwrap_or_default()
    }

    /// One change to one screen, as kscreen-doctor's "output.NAME.CHANGE" without "output.NAME.": "" when done,
    /// else why not, in words for the person.
    async fn configure_display(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, name: &str, change: &str) -> String {
        if allowed(conn, &hdr, "ConfigureDisplay").await.is_err() {
            return "Only Huginn's Settings can change a screen.".into();
        }
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::ConfigureDisplay(name.into(), change.into(), tx)).is_err() {
            return "The compositor didn't answer.".into();
        }
        rx.recv_timeout(Duration::from_secs(5)).unwrap_or_else(|_| "The compositor didn't answer.".into())
    }

    /// Night light: every screen's colour temperature, in kelvin (6500 or more: off). The session daemon sets it
    /// from Settings' schedule.
    async fn night_light(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, kelvin: u32) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "NightLight").await?;
        let _ = self.to_loop.send(Request::NightLight(kelvin));
        Ok(())
    }

    /// An app is judging colour (Easel's Curves or proofing, Clips' grading) or has stopped. It says so again every
    /// half a minute while it is: an app that quits without saying lets go by itself after 75 seconds.
    async fn judge_colour(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, on: bool) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "JudgeColour").await?;
        let who = hdr.sender().map(|s| s.to_string()).unwrap_or_default();
        let _ = self.to_loop.send(Request::JudgeColour(who, on));
        Ok(())
    }

    /// Mice and touchpads, as JSON: [{"sys", "name", "touchpad", "tap", "natural", "left", "speed", "dwt", "canDwt",
    /// "canTap"}] (Settings › Keyboard & Mouse).
    fn pointers(&self) -> String {
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::Pointers(tx)).is_err() {
            return String::new();
        }
        rx.recv_timeout(Duration::from_secs(1)).unwrap_or_default()
    }

    /// One setting on one mouse or touchpad ("tap", "natural", "left", "speed", "dwt"; the value as JSON): "" when
    /// done, else why not.
    async fn set_pointer(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, sys: &str, setting: &str, value: &str) -> String {
        if allowed(conn, &hdr, "SetPointer").await.is_err() {
            return "Only Huginn's Settings can change a mouse or touchpad.".into();
        }
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::SetPointer(sys.into(), setting.into(), value.into(), tx)).is_err() {
            return "The compositor didn't answer.".into();
        }
        rx.recv_timeout(Duration::from_secs(2)).unwrap_or_else(|_| "The compositor didn't answer.".into())
    }

    /// Sign out (the start menu, the session daemon).
    async fn sign_out(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "SignOut").await?;
        let _ = self.to_loop.send(Request::SignOut);
        Ok(())
    }

    /// Settings changed accessibility (kaccessrc, kwinrc, kdeglobals): read it again.
    fn reload_access(&self) {
        let _ = self.to_loop.send(Request::ReloadAccess);
    }

    /// Settings changed the keyboard (kxkbrc, kcminputrc): read it again.
    fn reload_input(&self) {
        let _ = self.to_loop.send(Request::ReloadInput);
    }

    /// The keyboard layouts and the one in use, as JSON: {"layouts": ["us", "de"], "names": […], "active": 0} (the top
    /// bar shows it when there's more than one).
    fn keyboard_layout(&self) -> String {
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::KeyboardLayout(tx)).is_err() {
            return String::new();
        }
        rx.recv_timeout(Duration::from_secs(1)).unwrap_or_default()
    }

    /// Use one of the keyboard layouts, by its place in the list (-1: the next one).
    async fn set_keyboard_layout(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, which: i32) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "SetKeyboardLayout").await?;
        let _ = self.to_loop.send(Request::SetKeyboardLayout(which));
        Ok(())
    }

    /// A small picture of one window (by the id the window list gives it), for the dock's window cards: JSON
    /// {"path": a raw picture in $XDG_RUNTIME_DIR, "w", "h"}, or "" (no such window, or it couldn't be drawn).
    async fn window_picture(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, id: &str) -> String {
        if allowed(conn, &hdr, "WindowPicture").await.is_err() {
            return String::new();
        }
        let Ok(id) = id.parse::<u64>() else { return String::new() };
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::WindowPicture(id, tx)).is_err() {
            return String::new();
        }
        rx.recv_timeout(Duration::from_secs(5)).unwrap_or_default()
    }

    /// The windows, as JSON: {"current": space, "spaces": [names], "windows": [{"id", "app", "title", "minimised",
    /// "active", "space", "x", "y", "w", "h"}]}. The shell is also told whenever this changes (Shell.Windows).
    async fn windows(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection) -> zbus::fdo::Result<String> {
        allowed(conn, &hdr, "Windows").await?;
        let (tx, rx) = mpsc::channel();
        if self.to_loop.send(Request::Windows(tx)).is_err() {
            return Ok("[]".into());
        }
        Ok(rx.recv_timeout(Duration::from_secs(1)).unwrap_or_else(|_| "{}".into()))
    }

    /// The Overview: "toggle", "close", "activate:ID", "dim:ID,ID…".
    async fn overview_do(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, action: &str) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "OverviewDo").await?;
        let _ = self.to_loop.send(Request::OverviewDo(action.to_string()));
        Ok(())
    }

    /// Spaces: "switch:N", "add", "remove:N", "rename:N:name", "move:ID:N", "reorder:A:B".
    async fn space_do(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, action: &str) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "SpaceDo").await?;
        let _ = self.to_loop.send(Request::SpaceDo(action.to_string()));
        Ok(())
    }

    /// Where a full-screen pop-up's glass is (the control centre's panel, Today's islands…): only that is blurred
    /// behind it. JSON [[x, y, w, h, radius, strength], …] in the surface's logical pixels; "[]" while none shows.
    async fn set_glass(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, namespace: &str, json: &str) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "SetGlass").await?;
        crate::look::set_glass(namespace, json);
        Ok(())
    }

    /// The dock: where its tiles are and how windows hide into them (JSON).
    async fn dock_layout(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, json: &str) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "DockLayout").await?;
        let _ = self.to_loop.send(Request::DockLayout(json.to_string()));
        Ok(())
    }

    /// Something done to one window, by its id in the window list (see `Request::WindowDo`).
    async fn window_do(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, id: &str, action: &str) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "WindowDo").await?;
        if let Ok(id) = id.parse::<u64>() {
            let _ = self.to_loop.send(Request::WindowDo(id, action.to_string()));
        }
        Ok(())
    }

    /// Bring forward (and un-minimise) the most recent window of an app, by any of its ids (desktop file id, app id,
    /// window class), separated by spaces. False when it has no window.
    async fn activate_app(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, ids: &str) -> zbus::fdo::Result<bool> {
        allowed(conn, &hdr, "ActivateApp").await?;
        let ids: Vec<String> = ids.split_whitespace().map(|s| s.to_lowercase()).collect();
        let (tx, rx) = mpsc::channel();
        if ids.is_empty() || self.to_loop.send(Request::ActivateApp(ids, tx)).is_err() {
            return Ok(false);
        }
        Ok(rx.recv_timeout(Duration::from_secs(1)).unwrap_or(false))
    }

    /// The window in front: "minimise", "close", "maximise".
    async fn window_action(&self, #[zbus(header)] hdr: zbus::message::Header<'_>, #[zbus(connection)] conn: &zbus::Connection, action: &str) -> zbus::fdo::Result<()> {
        allowed(conn, &hdr, "WindowAction").await?;
        let _ = self.to_loop.send(Request::WindowAction(action.to_string()));
        Ok(())
    }
}

/// Starts the bus thread. Returns where to send what the compositor wants to tell others.
pub fn start(to_loop: LoopSender<Request>, shared: Shared) -> mpsc::Sender<Outgoing> {
    let (tx, rx) = mpsc::channel::<Outgoing>();
    let logind_loop = to_loop.clone();
    std::thread::Builder::new()
        .name("logind".into())
        .spawn(move || watch_logind(logind_loop))
        .expect("can't start the logind thread");
    std::thread::Builder::new()
        .name("dbus".into())
        .spawn(move || {
            let iface = Compositor { to_loop, shared };
            let conn = match zbus::blocking::connection::Builder::session()
                .and_then(|b| b.name("org.huginn.Compositor"))
                .and_then(|b| b.serve_at("/org/huginn/Compositor", iface))
                .and_then(|b| b.build())
            {
                Ok(conn) => {
                    info!("On the session bus as org.huginn.Compositor");
                    conn
                }
                Err(err) => {
                    warn!(?err, "No session bus: the shell and the session daemon won't hear from the compositor");
                    for _ in rx {}
                    return;
                }
            };
            let system = zbus::blocking::Connection::system().ok();
            for msg in rx {
                let shell = |member: &str, body: &dyn erased::Body| body.send_to(&conn, "org.huginn.Shell", "/org/huginn/Shell", "org.huginn.Shell", member);
                let result = match &msg {
                    Outgoing::Active(caption, app, desktop, max) => {
                        shell("Active", &(caption.as_str(), app.as_str(), desktop.as_str(), *max))
                    }
                    Outgoing::Launcher => shell("ToggleLauncher", &()),
                    Outgoing::Search => shell("Search", &("",)),
                    Outgoing::ShellKey(what) => shell("Key", &(what.as_str(),)),
                    Outgoing::Screenshot(what) => shell("Screenshot", &(what.as_str(),)),
                    Outgoing::Windows(json) => shell("Windows", &(json.as_str(),)),
                    Outgoing::Overview(json) => shell("Overview", &(json.as_str(),)),
                    Outgoing::SnapPreview(json) => shell("SnapPreview", &(json.as_str(),)),
                    Outgoing::SnapAssist(json) => shell("SnapAssist", &(json.as_str(),)),
                    Outgoing::Switcher(json) => shell("Switcher", &(json.as_str(),)),
                    Outgoing::Key(name) => (name.as_str(),).send_to(
                        &conn,
                        "org.huginn.Session",
                        "/org/huginn/Session",
                        "org.huginn.Session",
                        "Key",
                    ),
                    Outgoing::LockedHint(on) => match &system {
                        Some(system) => (*on,).send_to(
                            system,
                            "org.freedesktop.login1",
                            "/org/freedesktop/login1/session/auto",
                            "org.freedesktop.login1.Session",
                            "SetLockedHint",
                        ),
                        None => Ok(()),
                    },
                };
                if let Err(err) = result {
                    // the shell may not be there yet (or restarting): nothing to do but say so quietly
                    tracing::debug!(?msg, %err, "bus call");
                }
            }
        })
        .expect("can't start the bus thread");
    tx
}

/// A "delay" inhibitor: logind waits (up to its InhibitDelayMaxSec, 5 s) for us to let go before the computer sleeps.
fn sleep_delay(system: &zbus::blocking::Connection) -> Option<zbus::zvariant::OwnedFd> {
    system
        .call_method(
            Some("org.freedesktop.login1"),
            "/org/freedesktop/login1",
            Some("org.freedesktop.login1.Manager"),
            "Inhibit",
            &("sleep", "Huginn", "The lock screen comes up before the computer sleeps", "delay"),
        )
        .ok()
        .and_then(|reply| reply.body().deserialize::<zbus::zvariant::OwnedFd>().ok())
}

/// logind: "lock the session" (`loginctl lock-session`, and anything else that asks logind) and going to sleep lock;
/// "unlock the session" unlocks.
fn watch_logind(to_loop: LoopSender<Request>) {
    let Ok(system) = zbus::blocking::Connection::system() else {
        warn!("No system bus: logind can't lock the session");
        return;
    };
    let session: Option<zbus::zvariant::OwnedObjectPath> = system
        .call_method(
            Some("org.freedesktop.login1"),
            "/org/freedesktop/login1",
            Some("org.freedesktop.login1.Manager"),
            "GetSession",
            &("auto",),
        )
        .ok()
        .and_then(|reply| reply.body().deserialize().ok());
    let Some(session) = session else {
        info!("Not in a logind session: only Super+L and the session daemon lock");
        return;
    };
    let rule = match zbus::MatchRule::builder()
        .msg_type(zbus::message::Type::Signal)
        .sender("org.freedesktop.login1")
        .map(|b| b.build())
    {
        Ok(rule) => rule,
        Err(err) => {
            warn!(%err, "can't listen to logind");
            return;
        }
    };
    let messages = match zbus::blocking::MessageIterator::for_match_rule(rule, &system, Some(16)) {
        Ok(m) => m,
        Err(err) => {
            warn!(%err, "can't listen to logind");
            return;
        }
    };
    let mut delay = sleep_delay(&system);
    for msg in messages.flatten() {
        let header = msg.header();
        let (Some(member), Some(path)) = (header.member(), header.path()) else {
            continue;
        };
        let ours = path.as_str() == session.as_str();
        let request = match member.as_str() {
            "Lock" if ours => Some(Request::Lock),
            "Unlock" if ours => Some(Request::Unlock { console_since: console_session(&system, &session) }),
            // going to sleep: locked first, unless Settings › Privacy & Security says not to (kscreenlockerrc, as KDE's);
            // the computer waits until the lock screen is up, then sleeps
            "PrepareForSleep" => {
                if msg.body().deserialize::<bool>().unwrap_or(false) {
                    if crate::input::kconfig("kscreenlockerrc", "Daemon", "LockOnResume").is_none_or(|v| v != "false") {
                        let (tx, rx) = mpsc::channel();
                        if to_loop.send(Request::LockForSleep(tx)).is_ok() {
                            let _ = rx.recv_timeout(Duration::from_millis(3500));
                        }
                    }
                    drop(delay.take()); // let go: sleep now
                } else {
                    delay = sleep_delay(&system); // awake again: ready for the next time
                    let _ = to_loop.send(Request::Woke);
                }
                None
            }
            _ => None,
        };
        if let Some(request) = request {
            let _ = to_loop.send(request);
        }
    }
}

/// When the session in front on our seat started, if it's a text console of the same person on this computer (not
/// our session, not over the network): someone at the keyboard who signed in there with the password.
fn console_session(system: &zbus::blocking::Connection, ours: &zbus::zvariant::OwnedObjectPath) -> Option<std::time::SystemTime> {
    const LOGIN1: &str = "org.freedesktop.login1";
    let sessions: Vec<(String, u32, String, String, zbus::zvariant::OwnedObjectPath)> = system
        .call_method(Some(LOGIN1), "/org/freedesktop/login1", Some("org.freedesktop.login1.Manager"), "ListSessions", &())
        .ok()?
        .body()
        .deserialize()
        .ok()?;
    let prop = |path: &str, name: &str| -> Option<zbus::zvariant::OwnedValue> {
        system
            .call_method(Some(LOGIN1), path, Some("org.freedesktop.DBus.Properties"), "Get", &("org.freedesktop.login1.Session", name))
            .ok()?
            .body()
            .deserialize::<zbus::zvariant::OwnedValue>()
            .ok()
    };
    let (_, uid, _, seat, _) = sessions.iter().find(|s| s.4.as_str() == ours.as_str())?;
    if seat.is_empty() {
        return None;
    }
    sessions.iter().filter(|s| s.4.as_str() != ours.as_str() && s.1 == *uid && s.3 == *seat).find_map(|s| {
        let path = s.4.as_str();
        let state = String::try_from(prop(path, "State")?).ok()?;
        let kind = String::try_from(prop(path, "Type")?).ok()?;
        let remote = bool::try_from(prop(path, "Remote")?).ok()?;
        let began = u64::try_from(prop(path, "Timestamp")?).ok()?;
        (state == "active" && kind == "tty" && !remote).then(|| std::time::UNIX_EPOCH + Duration::from_micros(began))
    })
}

/// A small helper so calls with differently typed bodies can share one closure.
mod erased {
    pub trait Body {
        fn send_to(&self, conn: &zbus::blocking::Connection, dest: &str, path: &str, iface: &str, member: &str) -> zbus::Result<()>;
    }
    impl<T: serde::Serialize + zbus::zvariant::DynamicType> Body for T {
        fn send_to(&self, conn: &zbus::blocking::Connection, dest: &str, path: &str, iface: &str, member: &str) -> zbus::Result<()> {
            conn.call_method(Some(dest), path, Some(iface), member, self).map(|_| ())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_huginns_programs_are_huginns() {
        // this test program isn't one of Huginn's (it runs from the build's target folder)
        assert!(!huginn_program(std::process::id()));
        // nor is a process that isn't there
        assert!(!huginn_program(u32::MAX));
    }
}
