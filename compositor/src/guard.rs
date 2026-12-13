//! A compositor panic: logged in full, and survived where Rust can (backlog 34).
//!
//! Any panic, on any thread, is logged with where it happened and a backtrace to stderr, which the session keeps in
//! ~/.local/share/huginn/session.log and problem reports read. A panic in the event loop's own Rust work (drawing,
//! input, timers, screens coming and going, D-Bus calls) skips what it was doing and the screens are drawn again;
//! three in a minute means something is broken for good, and the session ends as it would have.
//!
//! A panic while an app's request is handled ends that app only (`dispatch_each`, backlog 39): it is disconnected
//! with all its windows, the screens are drawn again, and the session goes on. That needs wayland-rs's own Wayland
//! server rather than libwayland (Smithay's `use_system_lib`, off: Cargo.toml), whose C code calls Rust through
//! `extern "C"` functions a panic can't unwind through. A surface's locks left poisoned by such a panic are still
//! usable (the patch in third_party/smithay), so taking the app's surfaces down doesn't panic again.
//! What a catch can't put right: whatever the panicking code had half changed stays so (a window half placed; a
//! poisoned lock makes the next use panic too, and the strike count then ends it); a lost graphics card; a panic
//! while unwinding (an abort). The build must keep the default `panic = "unwind"` (Cargo.toml sets no `panic`): with
//! "abort" nothing could be caught.

use smithay::reexports::wayland_server::{
    Display,
    backend::{ClientId, DisconnectReason},
};
use std::any::Any;
use std::collections::VecDeque;
use std::ffi::CString;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::time::{Duration, Instant};

/// What a panic said, as text.
pub fn said(payload: &(dyn Any + Send)) -> &str {
    if let Some(s) = payload.downcast_ref::<&str>() {
        s
    } else if let Some(s) = payload.downcast_ref::<String>() {
        s
    } else {
        "(no message)"
    }
}

/// Every panic, on any thread, caught or not: in full to stderr. (Not through `tracing`: that may be what panicked.)
/// The backtrace first and the one-line summary last, so the end of the log says what happened.
pub fn install_hook() {
    std::panic::set_hook(Box::new(|info| {
        let thread = std::thread::current();
        let at = info.location().map(|l| format!("{}:{}", l.file(), l.line())).unwrap_or_else(|| "?".into());
        let trace = std::backtrace::Backtrace::force_capture();
        #[allow(clippy::disallowed_macros)]
        {
            eprintln!("huginn-compositor: backtrace of the panic below:\n{trace}");
            eprintln!(
                "huginn-compositor: PANIC in thread '{}' at {at}: {}",
                thread.name().unwrap_or("?"),
                said(info.payload())
            );
        }
    }));
}

/// Counts panics: more than `limit` within `window` and it's time to give up.
pub struct Strikes {
    limit: usize,
    window: Duration,
    times: VecDeque<Instant>,
}

impl Strikes {
    pub fn new(limit: usize, window: Duration) -> Self {
        Strikes { limit, window, times: VecDeque::new() }
    }

    /// One more panic at `now`: true to carry on, false when there have been too many lately.
    pub fn carry_on(&mut self, now: Instant) -> bool {
        while self.times.front().is_some_and(|t| now.duration_since(*t) > self.window) {
            self.times.pop_front();
        }
        self.times.push_back(now);
        self.times.len() <= self.limit
    }
}

/// Runs one round of the event loop. A panic in it is skipped (the hook has logged it) and comes back as its
/// message, unless there have been too many lately: then it goes on up and the session ends.
pub fn catch<R>(strikes: &mut Strikes, f: impl FnOnce() -> R) -> Result<R, String> {
    match catch_unwind(AssertUnwindSafe(f)) {
        Ok(r) => Ok(r),
        Err(p) if !strikes.carry_on(Instant::now()) => {
            tracing::error!("Too many panics lately: ending the session");
            std::panic::resume_unwind(p)
        }
        Err(p) => Err(said(&*p).to_owned()),
    }
}

/// One round of the apps' requests, each app's in turn, so that a panic while one app's request is handled ends
/// that app only (backlog 39): it's logged (`who` names it, while it's still there), sent a protocol error and
/// disconnected, and its windows and other objects are taken down. Returns how many apps were disconnected.
/// (This needs wayland-rs's own server: through libwayland a panic here couldn't be caught. Cargo.toml.)
pub fn dispatch_each<D: 'static>(display: &mut Display<D>, data: &mut D, mut who: impl FnMut(&mut D, &ClientId) -> String) -> usize {
    let mut ids = Vec::new();
    display.backend().handle().with_all_clients(|id| ids.push(id));
    let mut gone = 0;
    for id in ids {
        // (an error is the app having nothing to say, or having gone: wayland-rs disconnects it itself)
        let Err(p) = catch_unwind(AssertUnwindSafe(|| display.backend().dispatch_single_client(data, id.clone()))) else {
            continue;
        };
        let what = said(&*p).to_owned();
        let name = catch_unwind(AssertUnwindSafe(|| who(data, &id))).unwrap_or_else(|_| "an app".into());
        tracing::error!("A panic while a request from {name} was handled ({what}): that app is disconnected, the session goes on");
        disconnect(display, data, &id, &what);
        gone += 1;
    }
    gone
}

/// An app whose request panicked: told why (wl_display's "implementation" error) and disconnected, then its objects
/// destroyed at once (wayland-rs does that when it next dispatches the app), so nothing of it is left half done.
fn disconnect<D: 'static>(display: &mut Display<D>, data: &mut D, id: &ClientId, what: &str) {
    let handle = display.backend().handle();
    let message = CString::new(format!("the compositor failed while handling a request: {what}").replace('\0', " ")).unwrap_or_default();
    let mut wl_display = None; // (always object 1)
    let _ = handle.with_all_objects_for(id.clone(), |o| wl_display = wl_display.take().or((o.protocol_id() == 1).then_some(o)));
    match wl_display {
        Some(wl_display) => handle.post_error(wl_display, 3, message), // 3: wl_display.error.implementation
        None => handle.kill_client(id.clone(), DisconnectReason::ConnectionClosed),
    }
    if catch_unwind(AssertUnwindSafe(|| display.backend().dispatch_single_client(data, id.clone()))).is_err() {
        tracing::error!("Taking that app's windows down panicked too: what was left of them is dropped");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::reexports::wayland_server::{
        Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource,
        backend::ClientData,
        protocol::{wl_compositor::{self, WlCompositor}, wl_surface::{self, WlSurface}},
    };
    use smithay::wayland::compositor::{self as surfaces, CompositorClientState, CompositorHandler, CompositorState};
    use std::io::{Read, Write};
    use std::os::unix::net::UnixStream;
    use std::sync::Arc;

    #[test]
    fn strikes_count_only_recent_panics() {
        let mut s = Strikes::new(2, Duration::from_secs(60));
        let t = Instant::now();
        assert!(s.carry_on(t));
        assert!(s.carry_on(t + Duration::from_secs(1)));
        assert!(!s.carry_on(t + Duration::from_secs(2)), "a third within the minute is too many");
        let mut s = Strikes::new(2, Duration::from_secs(60));
        assert!(s.carry_on(t));
        assert!(s.carry_on(t + Duration::from_secs(30)));
        assert!(s.carry_on(t + Duration::from_secs(91)), "the first two are over a minute old by then");
    }

    #[test]
    fn a_panic_is_skipped_until_there_are_too_many() {
        let mut s = Strikes::new(2, Duration::from_secs(60));
        assert_eq!(catch(&mut s, || panic!("plain")).unwrap_err(), "plain");
        assert_eq!(catch(&mut s, || panic!("with {}", 2)).unwrap_err(), "with 2");
        assert_eq!(catch(&mut s, || 5).unwrap(), 5);
        let third = catch_unwind(AssertUnwindSafe(|| catch(&mut s, || panic!("third"))));
        assert_eq!(said(&*third.unwrap_err()), "third", "the third in a minute goes on up, as it was");
    }

    // A tiny compositor for the tests: wl_compositor, whose create_surface panics for one chosen app.
    #[derive(Default)]
    struct Toy {
        surfaces: usize,
        destroyed: usize,
        panic_for: Option<ClientId>,
    }
    #[derive(Default)]
    struct Nobody(CompositorClientState);
    impl ClientData for Nobody {}
    impl GlobalDispatch<WlCompositor, ()> for Toy {
        fn bind(_: &mut Toy, _: &DisplayHandle, _: &Client, new: New<WlCompositor>, _: &(), init: &mut DataInit<'_, Toy>) {
            init.init(new, ());
        }
    }
    impl Dispatch<WlCompositor, ()> for Toy {
        fn request(toy: &mut Toy, client: &Client, _: &WlCompositor, req: wl_compositor::Request, _: &(), _: &DisplayHandle, init: &mut DataInit<'_, Toy>) {
            if let wl_compositor::Request::CreateSurface { id } = req {
                if toy.panic_for.as_ref() == Some(&client.id()) {
                    panic!("a bad request (a test)");
                }
                init.init(id, ());
                toy.surfaces += 1;
            }
        }
    }
    impl Dispatch<WlSurface, ()> for Toy {
        fn request(_: &mut Toy, _: &Client, _: &WlSurface, _: wl_surface::Request, _: &(), _: &DisplayHandle, _: &mut DataInit<'_, Toy>) {}
        fn destroyed(toy: &mut Toy, _: ClientId, _: &WlSurface, _: &()) {
            toy.destroyed += 1;
        }
    }

    /// One request on the wire: object, opcode, arguments (32-bit words).
    fn request(app: &mut UnixStream, object: u32, opcode: u32, args: &[u32]) {
        let mut words = vec![object, ((8 + 4 * args.len() as u32) << 16) | opcode];
        words.extend_from_slice(args);
        app.write_all(&words.iter().flat_map(|w| w.to_ne_bytes()).collect::<Vec<u8>>()).unwrap();
    }
    /// An app that binds wl_compositor (as object 3) and makes a surface (4).
    fn connect<D: 'static>(display: &mut Display<D>, toy: &mut D) -> (UnixStream, ClientId) {
        let (mut app, ours) = UnixStream::pair().unwrap();
        let id = display.handle().insert_client(ours, Arc::new(Nobody::default())).unwrap().id();
        request(&mut app, 1, 1, &[2]); // wl_display.get_registry → 2
        dispatch_each(display, toy, |_, _| "an app".into());
        display.flush_clients().unwrap();
        let name = heard(&mut app)[2]; // wl_registry.global(name, …), the only global
        let mut bind = vec![name, 14]; // wl_registry.bind(name, "wl_compositor", 1, new id 3)
        bind.extend(b"wl_compositor\0\0\0".chunks(4).map(|c| u32::from_ne_bytes(c.try_into().unwrap())));
        bind.extend([1, 3]);
        request(&mut app, 2, 0, &bind);
        request(&mut app, 3, 0, &[4]); // wl_compositor.create_surface → 4
        (app, id)
    }
    /// Everything the compositor has sent an app, as 32-bit words (until it's quiet, or the connection closed).
    fn heard(app: &mut UnixStream) -> Vec<u32> {
        app.set_read_timeout(Some(Duration::from_millis(200))).unwrap();
        let mut bytes = Vec::new();
        let mut buf = [0u8; 4096];
        while let Ok(n) = app.read(&mut buf) {
            if n == 0 {
                break;
            }
            bytes.extend_from_slice(&buf[..n]);
        }
        bytes.chunks(4).map(|c| u32::from_ne_bytes(c.try_into().unwrap())).collect()
    }

    #[test]
    fn a_panicking_request_disconnects_only_that_app() {
        let mut display = Display::<Toy>::new().unwrap();
        let dh = display.handle();
        dh.create_global::<Toy, WlCompositor, ()>(1, ());
        let mut toy = Toy::default();
        let (mut bad, bad_id) = connect(&mut display, &mut toy);
        let (mut good, good_id) = connect(&mut display, &mut toy);
        assert_eq!(dispatch_each(&mut display, &mut toy, |_, _| "an app".into()), 0);
        assert_eq!(toy.surfaces, 2, "both apps made a surface");

        // the bad app's next request panics: only it goes, its surface with it
        toy.panic_for = Some(bad_id.clone());
        request(&mut bad, 3, 0, &[5]);
        let mut named = Vec::new();
        let gone = dispatch_each(&mut display, &mut toy, |_, id| {
            named.push(id.clone());
            "the bad app".into()
        });
        assert_eq!(gone, 1);
        assert_eq!(named, vec![bad_id.clone()], "the log names the app whose request panicked");
        assert!(dh.backend_handle().get_client_data(bad_id).is_err(), "the bad app is disconnected");
        assert_eq!(toy.destroyed, 1, "its surface was destroyed with it");
        let told = heard(&mut bad);
        // wl_display (1) event 0, error(object, code 3: implementation, message)
        assert!(told.windows(4).any(|w| w[0] == 1 && w[1] & 0xffff == 0 && w[3] == 3), "it was told why: {told:?}");

        // the other app carries on: another surface, and a wl_display.sync answered
        request(&mut good, 3, 0, &[5]);
        request(&mut good, 1, 0, &[6]); // wl_display.sync → callback 6
        assert_eq!(dispatch_each(&mut display, &mut toy, |_, _| "an app".into()), 0);
        display.flush_clients().unwrap();
        assert!(dh.backend_handle().get_client_data(good_id).is_ok());
        assert_eq!(toy.surfaces, 3);
        assert!(heard(&mut good).windows(2).any(|w| w[0] == 6 && w[1] & 0xffff == 0), "its sync was answered (wl_callback.done)");

        // and the session takes a new app as before
        let (_new, new_id) = connect(&mut display, &mut toy);
        assert_eq!(dispatch_each(&mut display, &mut toy, |_, _| "an app".into()), 0);
        assert!(dh.backend_handle().get_client_data(new_id).is_ok());
        assert_eq!(toy.surfaces, 4);
        assert_eq!(toy.destroyed, 1, "nobody else's surfaces went");
    }

    // Smithay's own surfaces, whose commit panics for one chosen app inside the surface's lock, poisoning it.
    struct Real {
        compositor: CompositorState,
        commits: usize,
        destroyed: usize,
        panic_for: Option<ClientId>,
    }
    impl CompositorHandler for Real {
        fn compositor_state(&mut self) -> &mut CompositorState {
            &mut self.compositor
        }
        fn client_compositor_state<'a>(&self, client: &'a Client) -> &'a CompositorClientState {
            &client.get_data::<Nobody>().unwrap().0
        }
        fn new_surface(&mut self, surface: &WlSurface) {
            surfaces::add_destruction_hook(surface, |real: &mut Real, _| real.destroyed += 1);
        }
        fn commit(&mut self, surface: &WlSurface) {
            if surface.client().map(|c| c.id()) == self.panic_for {
                surfaces::with_states(surface, |_| panic!("a bad commit, inside the surface's lock (a test)"));
            }
            self.commits += 1;
        }
    }
    smithay::delegate_dispatch2!(Real);

    #[test]
    fn a_panic_inside_a_surface_lock_does_not_spread() {
        let mut display = Display::<Real>::new().unwrap();
        let compositor = CompositorState::new::<Real>(&display.handle());
        let mut real = Real { compositor, commits: 0, destroyed: 0, panic_for: None };
        let (mut bad, bad_id) = connect(&mut display, &mut real);
        let (mut good, good_id) = connect(&mut display, &mut real);
        assert_eq!(dispatch_each(&mut display, &mut real, |_, _| "an app".into()), 0);

        real.panic_for = Some(bad_id.clone());
        request(&mut bad, 4, 6, &[]); // wl_surface.commit
        assert_eq!(dispatch_each(&mut display, &mut real, |_, _| "the bad app".into()), 1);
        assert!(display.backend().handle().get_client_data(bad_id).is_err());
        assert_eq!(real.destroyed, 1, "its surface was taken down in full, poisoned lock and all");

        request(&mut good, 4, 6, &[]);
        assert_eq!(dispatch_each(&mut display, &mut real, |_, _| "an app".into()), 0);
        assert!(display.backend().handle().get_client_data(good_id).is_ok());
        assert_eq!((real.commits, real.destroyed), (1, 1), "the other app's surface works and is still there");
    }
}
