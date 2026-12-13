//! Pictures of the screen: for apps through ext-image-copy-capture (screen sharing through the desktop portal,
//! screenshot tools), and for Huginn itself over the bus (`Capture`: Print, the Screenshot app and the portal's
//! Screenshot).
//!
//! A request waits on its output until the output is next drawn; the backend then hands the same elements it drew
//! to `serve`, which draws them again into a buffer of their own and copies that out. The cursor is drawn only when
//! asked for (sharing usually wants it, a screenshot doesn't). Huginn's own go to files, written off the drawing thread
//! (pictures.rs).

use std::{
    cell::RefCell,
    path::PathBuf,
    sync::{Arc, Mutex, mpsc},
    time::{Duration, Instant},
};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            Bind, Color32F, ExportMem, Offscreen, Renderer, TextureMapping,
            damage::OutputDamageTracker,
            element::RenderElement,
            gles::GlesRenderbuffer,
        },
    },
    output::Output,
    utils::{Rectangle, Size, Transform},
    wayland::{
        image_copy_capture::{CaptureFailureReason, Frame},
        shm,
    },
};
use tracing::warn;

use crate::pictures::Picture;

/// One output's picture: Argb8888 rows (B, G, R, A in memory), `stride` bytes apart.
pub struct Shot {
    pub w: i32,
    pub h: i32,
    pub stride: usize,
    pub bytes: Vec<u8>,
}

/// How long whoever asked for a `Capture` waits for it (dbus.rs): a slow computer (or a virtual one) can take a while
/// to draw the screen again.
pub const CAPTURE_WAIT: Duration = Duration::from_secs(15);

/// Everything a bus `Capture` is waiting for: one picture per output, then the answer.
pub struct Collect(Mutex<Collecting>);

struct Collecting {
    left: usize,
    parts: Vec<String>,
    tx: mpsc::Sender<String>,
    asked: Instant,
    /// the files written, taken away again if no one is waiting any more
    files: Vec<PathBuf>,
}

impl Collect {
    /// The answer goes to `tx` once `screens` pictures are there (or have failed).
    pub fn new(screens: usize, tx: mpsc::Sender<String>) -> Arc<Self> {
        Arc::new(Collect(Mutex::new(Collecting { left: screens, parts: Vec::new(), tx, asked: Instant::now(), files: Vec::new() })))
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, Collecting> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// Whoever asked has stopped waiting.
    fn late(&self) -> bool {
        self.lock().asked.elapsed() >= CAPTURE_WAIT
    }

    /// One screen's picture, complete, with what's said about it; or None: it couldn't be made. (From the writing
    /// thread, or the drawing one.)
    fn add(&self, picture: Option<(PathBuf, String)>) {
        let mut c = self.lock();
        if let Some((path, about)) = picture {
            c.files.push(path);
            c.parts.push(about);
        }
        c.left = c.left.saturating_sub(1);
        if c.left == 0 && c.tx.send(format!("[{}]", c.parts.join(","))).is_ok() {
            c.files.clear(); // (theirs now, to read and take away)
        }
    }
}

impl Drop for Collecting {
    /// Never answered (a screen unplugged before it was drawn), or no one there to hear it.
    fn drop(&mut self) {
        for f in &self.files {
            let _ = std::fs::remove_file(f);
        }
    }
}

#[derive(Default)]
struct Pending {
    frames: Vec<(Frame, bool)>,
    shots: Vec<(Arc<Collect>, String)>,
}

fn pending(output: &Output) -> &RefCell<Pending> {
    output.user_data().insert_if_missing(|| RefCell::new(Pending::default()));
    output.user_data().get::<RefCell<Pending>>().unwrap()
}

/// At most this many frames wait for one screen (or for windows, all told): a client asking again and again for a
/// screen that isn't being drawn (off, asleep) used to grow the queue, and the buffers it holds, without end.
const MOST_WAITING: usize = 16;
/// The largest picture of a window made, each way (a client's huge window would otherwise be a multi-GB allocation,
/// and a failed allocation ends the compositor).
const MOST_SIDE: i32 = 8192;

/// An app's frame, filled the next time `output` is drawn (with the cursor if `cursor`).
pub fn ask_frame(output: &Output, frame: Frame, cursor: bool) {
    let mut p = pending(output).borrow_mut();
    if p.frames.len() >= MOST_WAITING {
        frame.fail(CaptureFailureReason::Unknown);
        return;
    }
    p.frames.push((frame, cursor));
}

/// Huginn's own picture of `output`, described as JSON by `name` (its place on the desktop) once taken.
pub fn ask_shot(output: &Output, collect: Arc<Collect>, name: String) {
    let mut p = pending(output).borrow_mut();
    // (a screen that's off isn't drawn: those who stopped waiting for it make way)
    p.shots.retain(|(c, _)| !c.late());
    if p.shots.len() >= MOST_WAITING {
        collect.add(None);
        return;
    }
    p.shots.push((collect, name));
}

pub fn wanted(output: &Output) -> bool {
    let p = pending(output).borrow();
    !p.frames.is_empty() || !p.shots.is_empty()
}

/// The size of `output`'s pictures, in pixels, the right way up.
pub fn size_of(output: &Output) -> Option<Size<i32, smithay::utils::Buffer>> {
    let mode = output.current_mode()?;
    let size = output.current_transform().transform_size(mode.size);
    Some(Size::from((size.w, size.h)))
}

/// Draw what's waiting on `output`. `elements` are what was just drawn on it, front first; the first `cursor` of
/// them are the cursor (and anything dragged with it).
pub fn serve<R, E>(renderer: &mut R, output: &Output, elements: &[E], cursor: usize, clear: Color32F, presented: Duration)
where
    R: Renderer + Offscreen<GlesRenderbuffer> + Bind<GlesRenderbuffer> + ExportMem,
    E: RenderElement<R>,
{
    if !wanted(output) {
        return;
    }
    let Pending { frames, shots } = std::mem::take(&mut *pending(output).borrow_mut());
    let mut with: Option<Shot> = None;
    let mut without: Option<Shot> = None;
    let take = |renderer: &mut R, cursor_too: bool| -> Option<Shot> {
        let from = if cursor_too { 0 } else { cursor.min(elements.len()) };
        match draw(renderer, output, &elements[from..], clear) {
            Ok(shot) => Some(shot),
            Err(err) => {
                warn!("A picture of the screen failed: {err}");
                None
            }
        }
    };
    for (frame, cursor_too) in frames {
        let shot = if cursor_too { &mut with } else { &mut without };
        if shot.is_none() {
            *shot = take(renderer, cursor_too);
        }
        match shot {
            Some(shot) if fill(&frame, shot) => frame.success(Transform::Normal, None, presented),
            _ => frame.fail(CaptureFailureReason::Unknown),
        }
    }
    // the files: one picture for all who asked, written elsewhere, each told when theirs is complete
    let shots: Vec<_> = shots.into_iter().filter(|(c, _)| !c.late()).collect();
    if shots.is_empty() {
        return;
    }
    let picture = size_of(output)
        .and_then(|size| crate::pictures::room(size.w, size.h))
        .and_then(|room| Some(Picture::new(without.or_else(|| take(renderer, false))?, room)));
    for (collect, name) in shots {
        let Some(picture) = &picture else {
            collect.add(None);
            continue;
        };
        let (w, h) = (picture.shot.w, picture.shot.h);
        crate::pictures::write(picture.clone(), move |path| collect.add(path.map(|path| {
            let about = format!("{{\"path\":{:?},\"w\":{w},\"h\":{h},{name}}}", path.to_string_lossy());
            (path, about)
        })));
    }
}

/// The answer about one window's picture, and the file taken away if no one is waiting for it any more.
fn answer_card(tx: &mpsc::Sender<String>, path: Option<PathBuf>, w: i32, h: i32) {
    let answer = path.as_ref().map_or(String::new(), |p| format!("{{\"path\":{:?},\"w\":{w},\"h\":{h}}}", p.to_string_lossy()));
    if tx.send(answer).is_err()
        && let Some(path) = path
    {
        let _ = std::fs::remove_file(path);
    }
}

fn draw<R, E>(renderer: &mut R, output: &Output, elements: &[E], clear: Color32F) -> Result<Shot, String>
where
    R: Renderer + Offscreen<GlesRenderbuffer> + Bind<GlesRenderbuffer> + ExportMem,
    E: RenderElement<R>,
{
    let size = size_of(output).ok_or("no mode")?;
    draw_at(renderer, size, output.current_scale().fractional_scale(), elements, clear)
}

/// Elements drawn into a buffer of their own, `size` pixels, and copied out: the first row first (OpenGL keeps
/// rows bottom up, so the picture is drawn turned over).
fn draw_at<R, E>(
    renderer: &mut R,
    size: Size<i32, smithay::utils::Buffer>,
    scale: f64,
    elements: &[E],
    clear: Color32F,
) -> Result<Shot, String>
where
    R: Renderer + Offscreen<GlesRenderbuffer> + Bind<GlesRenderbuffer> + ExportMem,
    E: RenderElement<R>,
{
    let mut target: GlesRenderbuffer = renderer.create_buffer(Fourcc::Argb8888, size).map_err(|e| e.to_string())?;
    let mut fb = renderer.bind(&mut target).map_err(|e| e.to_string())?;
    let mut tracker = OutputDamageTracker::new((size.w, size.h), scale, Transform::Flipped180);
    tracker
        .render_output(renderer, &mut fb, 0, elements, clear)
        .map_err(|e| format!("{e:?}"))?;
    let mapping = renderer
        .copy_framebuffer(&fb, Rectangle::from_size(size), Fourcc::Argb8888)
        .map_err(|e| e.to_string())?;
    let flipped = mapping.flipped();
    let bytes = renderer.map_texture(&mapping).map_err(|e| e.to_string())?;
    let stride = size.w as usize * 4;
    let mut out = Vec::new();
    out.try_reserve_exact(stride * size.h as usize).map_err(|e| e.to_string())?;
    for row in 0..size.h as usize {
        let row = if flipped { size.h as usize - 1 - row } else { row };
        out.extend_from_slice(bytes.get(row * stride..(row + 1) * stride).ok_or("short picture")?);
    }
    Ok(Shot { w: size.w, h: size.h, stride, bytes: out })
}

// ------------------------------------------------------------------------------------------------- one window
/// What a picture of one window is for.
pub enum WindowAsk {
    /// a small picture for the shell's window cards (the dock): its file, as JSON
    Card(mpsc::Sender<String>),
    /// the window as it was when it was asked to close: it fades out once it's gone
    Ghost,
    /// an app's frame of one window (sharing one window): its session, and whether to draw the pointer
    Frame(Frame, smithay::wayland::image_copy_capture::SessionRef, bool),
}

/// The window behind a handle in the list other programs see.
pub fn toplevel_window(
    toplevels: &[(u64, smithay::wayland::foreign_toplevel_list::ForeignToplevelHandle)],
    handle: &smithay::wayland::foreign_toplevel_list::ForeignToplevelHandle,
) -> Option<u64> {
    toplevels.iter().find(|(_, h)| h.matches(handle)).map(|(id, _)| *id)
}

/// The size of a window's pictures for sharing: everything it draws (shadow too), at its screen's scale.
pub fn window_size(space: &smithay::desktop::Space<crate::shell::WindowElement>, id: u64) -> Option<Size<i32, smithay::utils::Buffer>> {
    use smithay::desktop::space::SpaceElement;
    let w = space.elements().find(|w| crate::huginn::window_id(w) == id)?;
    let scale = space.outputs_for_element(w).first().map_or(1.0, |o| o.current_scale().fractional_scale());
    let b = w.bbox();
    Some(((b.size.w as f64 * scale).ceil() as i32, (b.size.h as f64 * scale).ceil() as i32).into())
}

/// A closed window fading out: its last picture, where it was (desktop, logical), since when it's been gone.
pub struct Ghost {
    pub id: u64,
    pub buffer: smithay::backend::renderer::element::memory::MemoryRenderBuffer,
    pub at: smithay::utils::Point<i32, smithay::utils::Logical>,
    pub size: smithay::utils::Size<i32, smithay::utils::Logical>,
    pub gone: Option<std::time::Instant>,
    pub asked: std::time::Instant,
}

thread_local! {
    static WINDOWS: RefCell<Vec<(u64, WindowAsk)>> = const { RefCell::new(Vec::new()) };
    pub static GHOSTS: RefCell<Vec<Ghost>> = const { RefCell::new(Vec::new()) };
}

pub fn ask_window(id: u64, ask: WindowAsk) {
    if WINDOWS.with(|w| w.borrow().len()) >= MOST_WAITING * 4 {
        match ask {
            WindowAsk::Card(tx) => {
                let _ = tx.send(String::new());
            }
            WindowAsk::Frame(frame, ..) => frame.fail(CaptureFailureReason::Unknown),
            WindowAsk::Ghost => {}
        }
        return;
    }
    WINDOWS.with(|w| w.borrow_mut().push((id, ask)));
}

/// Locked: no picture of a window behind the lock screen. A shared window's frame waits (the stream stands still on
/// its last picture from before the lock) until it's unlocked; the dock's cards get none.
fn held_while_locked(ask: &WindowAsk) -> bool {
    !matches!(ask, WindowAsk::Ghost)
}

/// Pictures of windows on `output` that were asked for: drawn alone, at the output's scale (cards: smaller).
pub fn serve_windows<R>(renderer: &mut R, space: &smithay::desktop::Space<crate::shell::WindowElement>, output: &Output, locked: bool)
where
    R: crate::look::Look + Offscreen<GlesRenderbuffer> + Bind<GlesRenderbuffer> + ExportMem,
    R::TextureId: Clone + Send + 'static,
{
    use smithay::{backend::renderer::element::AsRenderElements, desktop::space::SpaceElement};
    if WINDOWS.with(|w| w.borrow().is_empty()) {
        return;
    }
    let asks = WINDOWS.with(|w| std::mem::take(&mut *w.borrow_mut()));
    let mut later = Vec::new();
    for (id, ask) in asks {
        if locked && held_while_locked(&ask) {
            if let WindowAsk::Card(tx) = &ask {
                let _ = tx.send(String::new());
            } else {
                later.push((id, ask));
            }
            continue;
        }
        let Some(window) = space.elements().find(|w| crate::huginn::window_id(w) == id) else {
            match ask {
                WindowAsk::Card(tx) => {
                    let _ = tx.send(String::new());
                }
                WindowAsk::Frame(frame, ..) => frame.fail(CaptureFailureReason::Unknown), // minimised, or on another space
                WindowAsk::Ghost => {}
            }
            continue;
        };
        if !space.outputs_for_element(window).contains(output) {
            later.push((id, ask));
            continue;
        }
        // shared windows are the window itself (no shadow, which changes with focus); the rest everything it draws
        let sharing = matches!(ask, WindowAsk::Frame(..));
        let bbox = if sharing { window.geometry() } else { window.bbox() };
        let Some(loc) = space.element_location(window) else { continue };
        let out_scale = output.current_scale().fractional_scale();
        let mut scale = match ask {
            WindowAsk::Card(_) => (360.0 / bbox.size.w.max(1) as f64).min(1.0) * out_scale,
            WindowAsk::Ghost | WindowAsk::Frame(..) => out_scale,
        };
        let mut size: Size<i32, smithay::utils::Buffer> =
            ((bbox.size.w as f64 * scale).ceil() as i32, (bbox.size.h as f64 * scale).ceil() as i32).into();
        if size.w > MOST_SIDE || size.h > MOST_SIDE {
            let fit = (MOST_SIDE as f64 / size.w as f64).min(MOST_SIDE as f64 / size.h as f64);
            scale *= fit;
            size = Size::from(((bbox.size.w as f64 * scale).floor() as i32, (bbox.size.h as f64 * scale).floor() as i32));
        }
        if size.w < 2 || size.h < 2 {
            if let WindowAsk::Frame(frame, ..) = ask {
                frame.fail(CaptureFailureReason::Unknown);
            }
            continue;
        }
        // a shared window that changed size: this frame fits it into the buffers the app has, and the app is told
        // the new size for the next ones
        if let WindowAsk::Frame(_, session, _) = &ask
            && let Some(mut c) = session.current_constraints()
            && c.size != size
        {
            let fit = (c.size.w as f64 / size.w as f64).min(c.size.h as f64 / size.h as f64);
            scale *= fit;
            c.size = size;
            session.update_constraints(c);
            size = Size::from(((bbox.size.w as f64 * scale).floor().max(1.0) as i32, (bbox.size.h as f64 * scale).floor().max(1.0) as i32));
        }
        // (a card goes to a file: no use drawing it while too many wait to be written)
        let room = match &ask {
            WindowAsk::Card(tx) => match crate::pictures::room(size.w, size.h) {
                None => {
                    let _ = tx.send(String::new());
                    continue;
                }
                room => room,
            },
            _ => None,
        };
        let at = smithay::utils::Point::<i32, smithay::utils::Physical>::from((
            (-(bbox.loc.x as f64) * scale).round() as i32,
            (-(bbox.loc.y as f64) * scale).round() as i32,
        ));
        let elements: Vec<crate::shell::WindowRenderElement<R>> =
            AsRenderElements::<R>::render_elements(window, renderer, at, scale.into(), 1.0);
        let shot = match draw_at(renderer, size, scale, &elements, [0.0, 0.0, 0.0, 0.0].into()) {
            Ok(shot) => shot,
            Err(err) => {
                warn!("A picture of a window failed: {err}");
                if let WindowAsk::Card(tx) = ask {
                    let _ = tx.send(String::new());
                }
                continue;
            }
        };
        match ask {
            WindowAsk::Card(tx) => {
                if let Some(room) = room {
                    let (w, h) = (shot.w, shot.h);
                    crate::pictures::write(Picture::new(shot, room), move |path| answer_card(&tx, path, w, h));
                }
            }
            WindowAsk::Frame(frame, _, _) => {
                if fill(&frame, &shot) {
                    frame.success(Transform::Normal, None, presented_now());
                } else {
                    frame.fail(CaptureFailureReason::Unknown);
                }
            }
            WindowAsk::Ghost => {
                let buffer = smithay::backend::renderer::element::memory::MemoryRenderBuffer::from_slice(
                    &shot.bytes,
                    Fourcc::Argb8888,
                    (shot.w, shot.h),
                    1,
                    Transform::Normal,
                    None,
                );
                let now = std::time::Instant::now();
                GHOSTS.with(|g| g.borrow_mut().push(Ghost { id, buffer, at: loc + bbox.loc, size: bbox.size, gone: None, asked: now }));
            }
        }
    }
    WINDOWS.with(|w| w.borrow_mut().extend(later));
}

/// Copy a picture into the app's buffer (shared memory, Argb8888 or Xrgb8888, the size we asked for).
fn fill(frame: &Frame, shot: &Shot) -> bool {
    let buffer = frame.buffer();
    shm::with_buffer_contents_mut(&buffer, |ptr, len, data| {
        // the picture, top left; a smaller one (a shared window that just grew) on black
        // (the client's buffer's own numbers, checked here rather than trusted to have been: none negative, and the
        // sums done so they can't wrap)
        if data.width <= 0 || data.height <= 0 || data.stride <= 0 || data.offset < 0 {
            return false;
        }
        if shot.w > data.width || shot.h > data.height {
            return false;
        }
        let row = shot.w as usize * 4;
        let (offset, stride) = (data.offset as usize, data.stride as usize);
        let end = stride.checked_mul(data.height as usize).and_then(|n| n.checked_add(offset));
        if stride < data.width as usize * 4 || end.is_none_or(|end| end > len) {
            return false;
        }
        // SAFETY: inside the pool, checked above
        unsafe {
            if shot.w != data.width || shot.h != data.height {
                std::ptr::write_bytes(ptr.add(offset), 0, stride * data.height as usize);
            }
            for y in 0..shot.h as usize {
                std::ptr::copy_nonoverlapping(shot.bytes.as_ptr().add(y * shot.stride), ptr.add(offset + y * stride), row);
            }
        }
        true
    })
    .unwrap_or(false)
}

fn presented_now() -> Duration {
    smithay::utils::Clock::<smithay::utils::Monotonic>::new().now().into()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn file(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!("huginn-capture-test-{}-{name}", crate::keep::random_name().unwrap()));
        std::fs::write(&path, "x").unwrap();
        path
    }

    #[test]
    fn the_answer_comes_after_the_last_screen() {
        let (tx, rx) = mpsc::channel();
        let (a, c) = (file("a"), Collect::new(3, tx));
        c.add(Some((a.clone(), "{1}".into())));
        c.add(None); // (one that couldn't be written)
        assert!(rx.try_recv().is_err());
        c.add(Some((a.clone(), "{2}".into())));
        assert_eq!(rx.try_recv().unwrap(), "[{1},{2}]");
        drop(c);
        assert!(a.exists()); // (theirs to take away)
        std::fs::remove_file(a).unwrap();
    }

    #[test]
    fn pictures_no_one_waits_for_are_taken_away() {
        // no one there to hear the answer
        let (tx, rx) = mpsc::channel();
        drop(rx);
        let (a, c) = (file("a"), Collect::new(1, tx.clone()));
        c.add(Some((a.clone(), "{}".into())));
        drop(c);
        assert!(!a.exists());
        // a screen that went before it was drawn
        let (b, c) = (file("b"), Collect::new(2, tx.clone()));
        c.add(Some((b.clone(), "{}".into())));
        drop(c);
        assert!(!b.exists());
        // a window's
        let w = file("w");
        answer_card(&tx, Some(w.clone()), 1, 1);
        assert!(!w.exists());
    }

    #[test]
    fn a_screen_thats_off_holds_only_so_many() {
        use smithay::output::{PhysicalProperties, Subpixel};
        let physical =
            PhysicalProperties { size: (0, 0).into(), subpixel: Subpixel::Unknown, make: "".into(), model: "".into(), serial_number: "".into() };
        let output = Output::new("DP-1".into(), physical);
        let (tx, rx) = mpsc::channel();
        for _ in 0..MOST_WAITING {
            ask_shot(&output, Collect::new(1, tx.clone()), String::new());
        }
        assert!(rx.try_recv().is_err());
        ask_shot(&output, Collect::new(1, tx.clone()), String::new());
        assert_eq!(rx.try_recv().unwrap(), "[]"); // refused at once
        // those asked too long ago make way
        for (c, _) in &pending(&output).borrow().shots {
            c.lock().asked = Instant::now().checked_sub(CAPTURE_WAIT).unwrap();
        }
        ask_shot(&output, Collect::new(1, tx), String::new());
        assert_eq!(pending(&output).borrow().shots.len(), 1);
    }

    #[test]
    fn locked_no_window_pictures() {
        let (tx, _rx) = std::sync::mpsc::channel();
        assert!(super::held_while_locked(&super::WindowAsk::Card(tx)));
        // a closing window's fade is the compositor's own, never shown while locked
        assert!(!super::held_while_locked(&super::WindowAsk::Ghost));
    }
}
