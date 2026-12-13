//! Pictures of the screen and of windows as files, for whoever asked over the bus (capture.rs draws them): written by
//! a thread of their own, so a screenshot never holds up the drawing while 33 MB go out.
//!
//! - They're in $XDG_RUNTIME_DIR/huginn-pictures, a folder only the person can open, under names nobody can guess, and
//!   readable only by them from the first byte. Without such a folder there's no picture: never one in /tmp.
//! - Whoever asked hears of a file once all of it is there; one that couldn't be finished is taken away.
//! - The one who asked reads it and deletes it. What nobody took goes after two minutes.
//! - What waits to be written, and what's written and not taken, is limited: it's all memory (the runtime folder too).
//!   Past that a picture is refused; none that may still be wanted is taken away for it.

use std::{
    collections::VecDeque,
    fs, io,
    io::Write,
    os::unix::fs::{DirBuilderExt, MetadataExt},
    path::{Path, PathBuf},
    sync::{Arc, Mutex, OnceLock, mpsc},
    time::{Duration, Instant},
};

use tracing::warn;

use crate::capture::Shot;

/// At most this many pictures, and this much of them, wait to be written (one alone may be bigger).
const MOST_WAITING: usize = 32;
const MOST_WAITING_BYTES: usize = 512 << 20;
/// At most this many files, and this much in them, are there for someone to take.
const MOST_FILES: usize = 32;
const MOST_FILE_BYTES: usize = 1 << 30;
/// A file nobody took goes after this.
const KEPT: Duration = Duration::from_secs(120);
/// …or after this, when there are too many. (Whoever asked stops waiting for it well before.)
const KEPT_AT_LEAST: Duration = Duration::from_secs(30);
/// One left behind by a compositor that's gone: another one (in a window, for testing) may be using the folder too.
const LEFT_BEHIND: Duration = Duration::from_secs(600);

// ------------------------------------------------------------------------------------------------- how much waits
/// How many pictures wait to be written, and their bytes.
#[derive(Default)]
struct Waiting(Mutex<(usize, usize)>);

/// A picture's place among those that wait, from before it's drawn until it's written.
pub struct Room {
    of: Arc<Waiting>,
    bytes: usize,
}

impl Waiting {
    fn room(self: &Arc<Self>, bytes: usize) -> Option<Room> {
        let mut now = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if now.0 > 0 && (now.0 >= MOST_WAITING || now.1.saturating_add(bytes) > MOST_WAITING_BYTES) {
            return None;
        }
        (now.0, now.1) = (now.0 + 1, now.1.saturating_add(bytes));
        Some(Room { of: self.clone(), bytes })
    }
}

impl Drop for Room {
    fn drop(&mut self) {
        let mut now = self.of.0.lock().unwrap_or_else(|e| e.into_inner());
        (now.0, now.1) = (now.0.saturating_sub(1), now.1.saturating_sub(self.bytes));
    }
}

/// Room for one more picture of `w` by `h` pixels, asked for before it's drawn. None while too much waits.
pub fn room(w: i32, h: i32) -> Option<Room> {
    static WAITING: OnceLock<Arc<Waiting>> = OnceLock::new();
    let room = WAITING.get_or_init(Default::default).room(w.max(0) as usize * h.max(0) as usize * 4);
    if room.is_none() {
        warn!("Too many pictures of the screen are waiting to be written: another is refused");
    }
    room
}

/// A picture on its way to a file (or to several, for several who asked).
pub struct Picture {
    pub shot: Shot,
    _room: Room,
}

impl Picture {
    pub fn new(shot: Shot, room: Room) -> Arc<Self> {
        Arc::new(Picture { shot, _room: room })
    }
}

// ------------------------------------------------------------------------------------------------- the files
/// The folder pictures go in, made if it isn't there: a real one, the person's, that nobody else can open.
fn private_folder(runtime: Option<PathBuf>) -> io::Result<PathBuf> {
    let refused = |why: &str| io::Error::new(io::ErrorKind::PermissionDenied, why.to_string());
    let runtime = runtime.filter(|r| r.is_absolute()).ok_or_else(|| refused("there's no runtime folder (XDG_RUNTIME_DIR)"))?;
    let folder = runtime.join("huginn-pictures");
    match fs::DirBuilder::new().mode(0o700).create(&folder) {
        Err(err) if err.kind() != io::ErrorKind::AlreadyExists => return Err(err),
        _ => {}
    }
    let m = fs::symlink_metadata(&folder)?;
    // SAFETY: only asks who we are
    let me = unsafe { libc::geteuid() };
    if !m.is_dir() || m.uid() != me || m.mode() & 0o7777 != 0o700 {
        return Err(refused(&format!("{} isn't a private folder of this person's", folder.display())));
    }
    Ok(folder)
}

/// A picture in the raw form huginn-grab writes: "HUGINNRAW w h stride 4\n" and the rows (4: QImage's RGB32).
fn put(out: &mut impl Write, shot: &Shot) -> io::Result<()> {
    out.write_all(format!("HUGINNRAW {} {} {} 4\n", shot.w, shot.h, shot.stride).as_bytes())?;
    out.write_all(&shot.bytes)
}

/// A new file in `folder`, all of it or none.
fn write_file(folder: &Path, write: impl FnOnce(&mut fs::File) -> io::Result<()>) -> io::Result<PathBuf> {
    let path = folder.join(format!("{}.raw", crate::keep::random_name()?));
    let mut file = crate::keep::create_private(&path)?;
    match write(&mut file) {
        Ok(()) => Ok(path),
        Err(err) => {
            let _ = fs::remove_file(&path);
            Err(err)
        }
    }
}

struct Writer {
    runtime: Option<PathBuf>,
    /// the files written, oldest first, until they're taken
    made: VecDeque<(PathBuf, Instant, usize)>,
}

impl Writer {
    fn new(runtime: Option<PathBuf>) -> Self {
        Writer { runtime, made: VecDeque::new() }
    }

    /// Files a compositor that's gone left behind.
    fn sweep(&self) {
        let Ok(folder) = private_folder(self.runtime.clone()) else { return };
        for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
            let old = entry.metadata().and_then(|m| m.modified()).is_ok_and(|t| t.elapsed().is_ok_and(|e| e > LEFT_BEHIND));
            if old && entry.path().extension().is_some_and(|e| e == "raw") {
                let _ = fs::remove_file(entry.path());
            }
        }
    }

    /// Forgets the files that were taken, and takes away those that have been there for `kept`.
    fn tidy(&mut self, kept: Duration) {
        self.made.retain(|(path, at, _)| {
            if at.elapsed() >= kept {
                let _ = fs::remove_file(path);
                return false;
            }
            fs::symlink_metadata(path).is_ok()
        });
    }

    fn full(&self, more: usize) -> bool {
        let bytes: usize = self.made.iter().map(|m| m.2).sum();
        !self.made.is_empty() && (self.made.len() >= MOST_FILES || bytes.saturating_add(more) > MOST_FILE_BYTES)
    }

    fn write(&mut self, shot: &Shot) -> io::Result<PathBuf> {
        let size = shot.bytes.len();
        self.tidy(KEPT);
        if self.full(size) {
            self.tidy(KEPT_AT_LEAST);
        }
        if self.full(size) {
            return Err(io::Error::other("too many pictures that nobody has taken"));
        }
        self.sweep();
        let path = write_file(&private_folder(self.runtime.clone())?, |f| put(f, shot))?;
        self.made.push_back((path.clone(), Instant::now(), size));
        Ok(path)
    }

    fn work(mut self, jobs: mpsc::Receiver<Job>) {
        self.sweep();
        loop {
            let job = match self.made.front() {
                None => jobs.recv().map_err(|_| mpsc::RecvTimeoutError::Disconnected),
                Some((_, at, _)) => jobs.recv_timeout(KEPT.saturating_sub(at.elapsed())),
            };
            match job {
                Ok(Job { picture, done }) => {
                    let written = self.write(&picture.shot);
                    drop(picture); // (its room, before anyone's told: they may ask for the next at once)
                    if let Err(err) = &written {
                        warn!("A picture of the screen couldn't be written: {err}");
                    }
                    done(written.ok());
                }
                Err(mpsc::RecvTimeoutError::Timeout) => self.tidy(KEPT),
                Err(mpsc::RecvTimeoutError::Disconnected) => return,
            }
        }
    }
}

// ------------------------------------------------------------------------------------------------- the thread
/// Told the file once it's all there, or None.
type Done = Box<dyn FnOnce(Option<PathBuf>) + Send>;

struct Job {
    picture: Arc<Picture>,
    done: Done,
}

static WRITER: OnceLock<Option<mpsc::Sender<Job>>> = OnceLock::new();

/// Starts the writing thread, which clears out what an earlier compositor left behind.
pub fn start() {
    let _ = writer();
}

fn writer() -> Option<&'static mpsc::Sender<Job>> {
    let writer = WRITER.get_or_init(|| {
        let (tx, rx) = mpsc::channel();
        let writer = Writer::new(std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from));
        match std::thread::Builder::new().name("pictures".into()).spawn(move || writer.work(rx)) {
            Ok(_) => Some(tx),
            Err(err) => {
                warn!(%err, "No thread for pictures of the screen: there won't be any");
                None
            }
        }
    });
    writer.as_ref()
}

/// Has `picture` written. `done` is told the file once it's complete, on the writing thread. Returns at once.
pub fn write(picture: Arc<Picture>, done: impl FnOnce(Option<PathBuf>) + Send + 'static) {
    let job = Job { picture, done: Box::new(done) };
    match writer() {
        Some(writer) => {
            if let Err(mpsc::SendError(job)) = writer.send(job) {
                (job.done)(None);
            }
        }
        None => (job.done)(None),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{PermissionsExt, symlink};

    struct Runtime(PathBuf);
    impl Runtime {
        fn new() -> Self {
            let f = std::env::temp_dir().join(format!("huginn-pictures-test-{}", crate::keep::random_name().unwrap()));
            fs::create_dir(&f).unwrap();
            Runtime(f)
        }
        fn writer(&self) -> Writer {
            Writer::new(Some(self.0.clone()))
        }
        fn folder(&self) -> PathBuf {
            self.0.join("huginn-pictures")
        }
        fn files(&self) -> usize {
            fs::read_dir(self.folder()).unwrap().count()
        }
    }
    impl Drop for Runtime {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn shot() -> Shot {
        Shot { w: 2, h: 1, stride: 8, bytes: vec![1, 2, 3, 255, 4, 5, 6, 255] }
    }

    #[test]
    fn a_picture_is_whole_private_and_in_the_private_folder() {
        let r = Runtime::new();
        let mut w = r.writer();
        let (a, b) = (w.write(&shot()).unwrap(), w.write(&shot()).unwrap());
        assert_ne!(a, b);
        assert_eq!(a.parent().unwrap(), r.folder());
        assert_eq!(fs::read(&a).unwrap(), b"HUGINNRAW 2 1 8 4\n\x01\x02\x03\xff\x04\x05\x06\xff");
        assert_eq!(fs::metadata(&a).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(fs::metadata(r.folder()).unwrap().permissions().mode() & 0o777, 0o700);
    }

    #[test]
    fn no_private_folder_no_picture() {
        // none at all, or not a whole path
        assert!(Writer::new(None).write(&shot()).is_err());
        assert!(Writer::new(Some("run".into())).write(&shot()).is_err());
        // a link where it should be, leading to somewhere fine
        let r = Runtime::new();
        fs::create_dir(r.0.join("theirs")).unwrap();
        fs::set_permissions(r.0.join("theirs"), fs::Permissions::from_mode(0o700)).unwrap();
        symlink(r.0.join("theirs"), r.folder()).unwrap();
        assert!(r.writer().write(&shot()).is_err());
        assert_eq!(fs::read_dir(r.0.join("theirs")).unwrap().count(), 0);
        fs::remove_file(r.folder()).unwrap();
        // one that others can open
        fs::create_dir(r.folder()).unwrap();
        fs::set_permissions(r.folder(), fs::Permissions::from_mode(0o755)).unwrap();
        assert!(r.writer().write(&shot()).is_err());
        assert_eq!(r.files(), 0);
        // a file in its place
        fs::remove_dir(r.folder()).unwrap();
        fs::write(r.folder(), "").unwrap();
        assert!(r.writer().write(&shot()).is_err());
    }

    #[test]
    fn half_a_picture_is_taken_away() {
        let r = Runtime::new();
        let folder = private_folder(Some(r.0.clone())).unwrap();
        let half = write_file(&folder, |f| {
            f.write_all(b"HUGINNRAW 2 1")?;
            assert_eq!(fs::read_dir(&folder)?.count(), 1);
            Err(io::Error::from_raw_os_error(libc::ENOSPC))
        });
        assert!(half.is_err());
        assert_eq!(r.files(), 0);
    }

    #[test]
    fn what_nobody_takes_goes_but_not_while_it_may_be_wanted() {
        let r = Runtime::new();
        let mut w = r.writer();
        for _ in 0..MOST_FILES {
            w.write(&shot()).unwrap();
        }
        assert!(w.write(&shot()).is_err()); // (all of them new)
        assert_eq!(r.files(), MOST_FILES);
        fs::remove_file(&w.made[3].0).unwrap(); // one was taken
        w.write(&shot()).unwrap();
        let before = |s| Instant::now().checked_sub(Duration::from_secs(s)).unwrap();
        w.made[0].1 = before(40); // one has been there a while
        w.write(&shot()).unwrap();
        assert_eq!(r.files(), MOST_FILES);
        for m in &mut w.made {
            m.1 = before(121);
        }
        w.tidy(KEPT);
        assert_eq!((r.files(), w.made.len()), (0, 0));
    }

    #[test]
    fn too_many_bytes_are_refused_too() {
        let mut w = Writer::new(None);
        assert!(!w.full(usize::MAX)); // (one alone may be as big as it is)
        w.made.push_back((PathBuf::new(), Instant::now(), MOST_FILE_BYTES - 10));
        assert!(!w.full(10) && w.full(11));
    }

    #[test]
    fn only_old_leftovers_are_cleared_out() {
        let r = Runtime::new();
        let folder = private_folder(Some(r.0.clone())).unwrap();
        let old = std::time::SystemTime::now() - LEFT_BEHIND - Duration::from_secs(5);
        fs::File::create(folder.join("old.raw")).unwrap().set_modified(old).unwrap();
        fs::File::create(folder.join("old.txt")).unwrap().set_modified(old).unwrap();
        fs::write(folder.join("someone-elses-new.raw"), "").unwrap();
        r.writer().sweep();
        assert!(!folder.join("old.raw").exists());
        assert_eq!(r.files(), 2);
    }

    #[test]
    fn what_waits_is_limited_and_its_room_comes_back() {
        let waiting = Arc::new(Waiting::default());
        let huge = waiting.room(MOST_WAITING_BYTES * 2).unwrap(); // (alone)
        assert!(waiting.room(4).is_none());
        drop(huge);
        let rooms: Vec<_> = (0..MOST_WAITING).map(|_| waiting.room(4).unwrap()).collect();
        assert!(waiting.room(4).is_none());
        drop(rooms);
        assert_eq!(*waiting.0.lock().unwrap(), (0, 0));
    }

    #[test]
    fn told_only_once_the_file_is_complete_and_the_room_is_free() {
        let r = Runtime::new();
        let (tx, rx) = mpsc::channel();
        let (say, heard) = mpsc::channel();
        let waiting = Arc::new(Waiting::default());
        let picture = Picture::new(shot(), waiting.room(8).unwrap());
        let done = move |path: Option<PathBuf>| {
            let size = path.map(|p| fs::metadata(p).unwrap().len());
            say.send((size, *waiting.0.lock().unwrap())).unwrap();
        };
        tx.send(Job { picture, done: Box::new(done) }).unwrap();
        drop(tx);
        r.writer().work(rx);
        assert_eq!(heard.recv().unwrap(), (Some(18 + 8), (0, 0)));
    }
}
