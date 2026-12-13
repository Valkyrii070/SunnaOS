//! Who gets the Wayland globals that see or steer everything: reading and setting the clipboard without a window
//! (data-control), typing as the keyboard (virtual-keyboard, input-method) and pictures of the screen or a window
//! (image-copy-capture and its sources). Every client could bind them before, sandboxed (Flatpak) ones too.
//!
//! Now a client gets them only when, as it connects (the kernel's word for which process it is, SO_PEERCRED):
//!  * it isn't sandboxed (it didn't come through a security context: Flatpak's apps do), and
//!  * it is one of Huginn's own programs (dbus.rs `huginn_program`, the same test the compositor's bus uses), or a
//!    system program that does this work for the person: the screen-sharing portal (D-Bus starts it), the on-screen
//!    keyboard, an input method; or wl-copy / wl-paste started by one of Huginn's programs or the session's own
//!    script (Clipboard history, Look Up and Phone keep the clipboard with them).
//!
//! Sandboxed apps are kept out for certain. For a program already running unsandboxed as the person this, like the
//! bus's test, closes the open door rather than building a wall (it could start one of those programs with code of
//! its own slipped in some other way); LD_PRELOAD and the like are refused. HUGINN_DEV=1 lets any unsandboxed client.

use std::os::fd::AsRawFd;

use smithay::reexports::wayland_server::Client;

use crate::state::ClientState;

/// System programs trusted wherever they're started from (all root's, where the system put them).
const SYSTEM: [&str; 3] = ["/usr/libexec/xdg-desktop-portal-wlr", "/usr/bin/squeekboard", "/usr/bin/fcitx5"];
/// Helpers trusted when one of Huginn's own programs (or the session's script) started them.
const HELPERS: [&str; 2] = ["/usr/bin/wl-copy", "/usr/bin/wl-paste"];

/// The global filter: the client was found trusted when it connected.
pub fn privileged(client: &Client) -> bool {
    client.get_data::<ClientState>().is_some_and(|s| s.privileged && s.security_context.is_none())
}

/// The filter for the list of windows (titles and apps): anyone but sandboxed apps.
pub fn unsandboxed(client: &Client) -> bool {
    client.get_data::<ClientState>().is_none_or(|s| s.security_context.is_none())
}

/// A new connection on the compositor's own socket: is the process at the other end trusted?
pub fn privileged_peer(stream: &impl AsRawFd) -> bool {
    let dev = std::env::var("HUGINN_DEV").as_deref() == Ok("1");
    let ok = dev || peer_pid(stream).is_some_and(privileged_pid);
    if ok && !dev {
        tracing::info!(pid = ?peer_pid(stream), "A trusted program connected: clipboard, typing and screen pictures allowed");
    }
    ok
}

/// The process that connected, as the kernel says (not as the client says).
fn peer_pid(stream: &impl AsRawFd) -> Option<u32> {
    let mut cred = libc::ucred { pid: 0, uid: 0, gid: 0 };
    let mut len = std::mem::size_of::<libc::ucred>() as libc::socklen_t;
    // SAFETY: a valid socket fd, and a buffer of the size given
    let r = unsafe {
        libc::getsockopt(stream.as_raw_fd(), libc::SOL_SOCKET, libc::SO_PEERCRED, (&raw mut cred).cast(), &mut len)
    };
    (r == 0 && cred.pid > 0).then_some(cred.pid as u32)
}

fn exe(pid: u32) -> Option<String> {
    std::fs::read_link(format!("/proc/{pid}/exe")).ok().map(|p| p.to_string_lossy().into_owned())
}

fn privileged_pid(pid: u32) -> bool {
    if crate::dbus::huginn_program(pid) {
        return true;
    }
    if crate::dbus::slipped_in(pid) {
        return false;
    }
    let Some(exe) = exe(pid) else { return false };
    decide(&exe, || parent(pid).is_some_and(|p| crate::dbus::huginn_program(p) || session_script(p)))
}

/// A program by its path: a trusted system one, or a helper whose parent is Huginn's (asked only then).
fn decide(exe: &str, huginn_parent: impl FnOnce() -> bool) -> bool {
    SYSTEM.contains(&exe) || (HELPERS.contains(&exe) && huginn_parent())
}

fn parent(pid: u32) -> Option<u32> {
    let status = std::fs::read_to_string(format!("/proc/{pid}/status")).ok()?;
    status.lines().find_map(|l| l.strip_prefix("PPid:")).and_then(|p| p.trim().parse().ok())
}

/// The session's script (/usr/libexec/huginn-session-apps keeps Clipboard history's wl-paste going), run by sh.
fn session_script(pid: u32) -> bool {
    let cmdline = std::fs::read(format!("/proc/{pid}/cmdline")).unwrap_or_default();
    exe(pid).is_some_and(|e| is_session_script(&e, &cmdline)) && !crate::dbus::slipped_in(pid)
}

fn is_session_script(exe: &str, cmdline: &[u8]) -> bool {
    ["/usr/bin/dash", "/usr/bin/bash"].contains(&exe)
        && cmdline.split(|b| *b == 0).nth(1).is_some_and(|s| s.starts_with(b"/usr/libexec/huginn") && !s.windows(3).any(|w| w == b"/.."))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn system_programs_and_helpers() {
        assert!(decide("/usr/libexec/xdg-desktop-portal-wlr", || false));
        assert!(decide("/usr/bin/squeekboard", || false));
        // wl-copy / wl-paste only when Huginn started them
        assert!(decide("/usr/bin/wl-paste", || true));
        assert!(!decide("/usr/bin/wl-paste", || false));
        // anything else, or the same name somewhere the person can write, is not
        assert!(!decide("/home/me/xdg-desktop-portal-wlr", || true));
        assert!(!decide("/usr/bin/python3.13", || true));
        assert!(!decide("/usr/bin/grim", || true));
    }

    #[test]
    fn session_script_only_huginns() {
        assert!(is_session_script("/usr/bin/dash", b"/bin/sh\0/usr/libexec/huginn-session-apps\0--services\0"));
        assert!(!is_session_script("/usr/bin/dash", b"/bin/sh\0/home/me/huginn-session-apps\0"));
        assert!(!is_session_script("/usr/bin/dash", b"/bin/sh\0/usr/libexec/huginn/../../../home/me/x\0"));
        assert!(!is_session_script("/usr/bin/python3.13", b"python3\0/usr/libexec/huginn-session-apps\0"));
        assert!(!is_session_script("/usr/bin/dash", b"/bin/sh\0-c\0/usr/libexec/huginn-session-apps\0"));
    }

    #[test]
    fn this_test_is_not_trusted() {
        // cargo's test program is none of these
        assert!(!privileged_pid(std::process::id()));
        assert!(!privileged_pid(u32::MAX));
        let (a, _b) = std::os::unix::net::UnixStream::pair().unwrap();
        assert_eq!(peer_pid(&a), Some(std::process::id()));
    }
}
