//! Saving the compositor's own settings (displays.json, input.json, places.json) so that a power cut, a full disk or a
//! damaged file never loses them (apps/huginn_store.py does the same for the apps).
//!
//! - A file is written whole or not at all: to a temporary file beside it, readable only by the person from the start,
//!   flushed to the disk before it takes the name, and the folder flushed after (`write_whole`).
//! - A file that's there but can't be read is never taken for an empty one and written over: it's set aside first
//!   (name.damaged-<time>), and the log says so.
//! - Nothing here makes the drawing wait: what's to be saved is handed to a thread of its own (`save`), which writes it
//!   in the order it came. Until it's on the disk `read` gives what's waiting, so nobody works from older settings.
//! - A save that fails is logged and tried again, a little later each time (2 seconds, doubling up to a minute). Whoever
//!   has to say whether a change was saved asks to be told (`reply_when_saved`).
//! - A late save never replaces what another program wrote meanwhile (huginn_signind.py gives the sign-in screen its
//!   displays.json): if the file isn't the one the settings were read from, it's left alone and the save is dropped.
//! - What's still waiting is written before the compositor ends (`last_chance`, `LastSave`), also when the computer is
//!   shutting down (`listen_for_the_end`).

use std::{
    collections::{HashMap, HashSet},
    fs, io,
    io::Write,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    sync::{
        Arc, Condvar, Mutex, MutexGuard, OnceLock,
        atomic::{AtomicI32, Ordering},
        mpsc,
    },
    time::{Duration, Instant},
};

use serde_json::{Map, Value};
use tracing::{info, warn};

const FIRST_WAIT: Duration = Duration::from_secs(2);
const LONGEST_WAIT: Duration = Duration::from_secs(60);
/// How long the compositor's end waits for the disk, at most.
const LAST_CHANCE: Duration = Duration::from_secs(2);

// ------------------------------------------------------------------------------------------------- one file
/// Letters and digits nobody can guess, for a file's name.
pub fn random_name() -> io::Result<String> {
    let mut bytes = [0u8; 12];
    // SAFETY: the buffer is ours, and as long as we say (fewer than 256 bytes are never cut short)
    let got = unsafe { libc::getrandom(bytes.as_mut_ptr().cast(), bytes.len(), 0) };
    if got != bytes.len() as isize {
        return Err(io::Error::last_os_error());
    }
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// A new file only its owner can read, from the first byte: never one that's there already, never through a link.
pub fn create_private(path: &Path) -> io::Result<fs::File> {
    fs::OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(path)
}

/// `bytes` as the file at `path`, whole or not at all. On any failure what was there is still there. (Through a link,
/// for someone who keeps their settings elsewhere: the file it leads to.)
pub fn write_whole(path: &Path, bytes: &[u8]) -> io::Result<()> {
    replace(path, bytes, &mut |_| Ok(())).0
}

/// Which file is there (none: None), to see whether it has been changed or replaced since.
type Seen = Option<(u64, u64, u64, i64, i64)>;

fn seen(m: &fs::Metadata) -> Seen {
    Some((m.dev(), m.ino(), m.size(), m.mtime(), m.mtime_nsec()))
}

fn look(path: &Path) -> Seen {
    fs::metadata(path).ok().as_ref().and_then(seen)
}

/// `write_whole`, with something to do once the new file is safely on the disk and before it takes the name. Also
/// gives the new file once it has the name, which it may have although the folder's flush failed after.
fn replace(path: &Path, bytes: &[u8], before: &mut dyn FnMut(&Path) -> io::Result<()>) -> (io::Result<()>, Option<Seen>) {
    match put(path, bytes, before) {
        Ok((folder, new)) => {
            // the new name is on the disk only once the folder is (some network folders can't be asked: nothing more to do)
            let flushed = match fs::File::open(folder).and_then(|f| f.sync_all()) {
                Err(err) if !matches!(err.raw_os_error(), Some(libc::EINVAL | libc::ENOTSUP | libc::ENOSYS)) => Err(err),
                _ => Ok(()),
            };
            (flushed, Some(new))
        }
        Err(err) => (Err(err), None),
    }
}

/// `replace` up to the new name: the folder it's in, and the new file.
fn put(path: &Path, bytes: &[u8], before: &mut dyn FnMut(&Path) -> io::Result<()>) -> io::Result<(PathBuf, Seen)> {
    let path = fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    let (Some(folder), Some(name)) = (path.parent(), path.file_name()) else {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "not a file's name"));
    };
    fs::create_dir_all(folder)?;
    let temporary = folder.join(format!(".{}.{}.saving", name.to_string_lossy(), random_name()?));
    let mut file = create_private(&temporary)?;
    let done = file
        .write_all(bytes)
        .and_then(|_| file.sync_all())
        .and_then(|_| file.metadata())
        .and_then(|m| before(&path).map(|_| seen(&m)))
        .and_then(|new| fs::rename(&temporary, &path).map(|_| new));
    match done {
        Ok(new) => Ok((folder.to_path_buf(), new)),
        Err(err) => {
            let _ = fs::remove_file(&temporary);
            Err(err)
        }
    }
}

/// The settings in a file's text, if that's what it is.
fn settings(bytes: &[u8]) -> Option<Map<String, Value>> {
    serde_json::from_slice(bytes).ok()
}

/// The time here, for a damaged file's name: 20261212-134501, as huginn_store.py writes it.
fn stamp() -> String {
    // SAFETY: plain C structures of our own, filled in by the calls
    let t = unsafe {
        let now = libc::time(std::ptr::null_mut());
        let mut t: libc::tm = std::mem::zeroed();
        libc::localtime_r(&now, &mut t);
        t
    };
    format!("{:04}{:02}{:02}-{:02}{:02}{:02}", t.tm_year + 1900, t.tm_mon + 1, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec)
}

/// Before `path` is replaced: if what's there can't be read as settings (or couldn't be, when it was `doubted`), it's
/// moved aside. When it can't be moved it isn't written over either: that save fails. True when it was moved.
fn set_aside(path: &Path, doubted: bool) -> io::Result<bool> {
    let there = match fs::symlink_metadata(path) {
        Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(false),
        Err(err) => return Err(err),
        Ok(_) => fs::read(path),
    };
    if !doubted && there.is_ok_and(|b| settings(&b).is_some()) {
        return Ok(false);
    }
    let base = format!("{}.damaged-{}", path.file_name().unwrap_or_default().to_string_lossy(), stamp());
    let mut kept = path.with_file_name(&base);
    let mut n = 2;
    while fs::symlink_metadata(&kept).is_ok() {
        kept = path.with_file_name(format!("{base}-{n}"));
        n += 1;
    }
    fs::rename(path, &kept)?;
    warn!("{} couldn't be read; it was kept as {}", path.display(), kept.display());
    Ok(true)
}

/// Temporary files a power cut left beside `path` (an hour old: nobody's still writing them).
fn sweep(path: &Path) {
    let path = fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    let (Some(folder), Some(name)) = (path.parent(), path.file_name()) else { return };
    let start = format!(".{}.", name.to_string_lossy());
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        let file = entry.file_name();
        let file = file.to_string_lossy();
        let old = || entry.metadata().and_then(|m| m.modified()).is_ok_and(|t| t.elapsed().is_ok_and(|e| e > Duration::from_secs(3600)));
        if file.starts_with(&start) && file.ends_with(".saving") && old() {
            let _ = fs::remove_file(entry.path());
        }
    }
}

// ------------------------------------------------------------------------------------------------- the saver
/// `replace`, or a test's stand-in for a disk that fails.
type Replace = dyn Fn(&Path, &[u8], &mut dyn FnMut(&Path) -> io::Result<()>) -> (io::Result<()>, Option<Seen>);

/// Something to be saved, until it is.
struct Waiting {
    text: Arc<str>,
    /// counts up with every save asked for: which one this is
    turn: u64,
    /// the file it was made from: only that one is replaced
    over: Seen,
    /// the last turn tried, whatever came of it
    tried: u64,
    failed: u32,
    /// not before this (after a failure)
    due: Instant,
    /// who to tell once this turn has been tried: "" saved, else why not
    tell: Vec<(u64, mpsc::Sender<String>)>,
}

#[derive(Default)]
struct State {
    turns: u64,
    files: HashMap<PathBuf, Waiting>,
    /// the last turn of each file that reached the disk
    saved: HashMap<PathBuf, u64>,
    /// files that were there but couldn't be read: set aside before they're written
    doubted: HashSet<PathBuf>,
    /// the file each was last read from, until it's saved
    read_from: HashMap<PathBuf, Seen>,
}

#[derive(Default)]
pub struct Keeper {
    state: Mutex<State>,
    /// something to save
    wake: Condvar,
    /// something was tried
    tried: Condvar,
}

impl Keeper {
    /// (a panic while it was held leaves it usable: every change to it is whole)
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// The settings in `path`: what's waiting to be saved there, else what's on the disk; none when there's no file.
    /// One that can't be read is said so in the log, and set aside before anything is saved in its place.
    pub fn read(&self, path: &Path) -> Map<String, Value> {
        if let Some(w) = self.lock().files.get(path) {
            return settings(w.text.as_bytes()).unwrap_or_default();
        }
        // (looked at before it's read, so a change while it is counts as one)
        let from = look(path);
        self.lock().read_from.insert(path.to_path_buf(), from);
        let why = match fs::read(path) {
            Ok(bytes) => match settings(&bytes) {
                Some(all) => {
                    self.lock().doubted.remove(path);
                    return all;
                }
                None => "it's damaged".to_string(),
            },
            Err(err) if err.kind() == io::ErrorKind::NotFound => return Map::new(),
            Err(err) => err.to_string(),
        };
        if self.lock().doubted.insert(path.to_path_buf()) {
            warn!("{} can't be read ({why}): going on without it; it will be kept, not written over", path.display());
        }
        Map::new()
    }

    /// `text` is to be saved as `path`, in place of anything still waiting to be. Returns at once, with the turn to ask
    /// `is_saved` about. (Made from what `read` gave: if another program changes the file since, it's left alone.)
    pub fn save(&self, path: PathBuf, text: String) -> u64 {
        let mut s = self.lock();
        s.turns += 1;
        let turn = s.turns;
        match s.files.get_mut(&path) {
            // (after a failure it still waits its time: a full disk isn't tried again with every window moved)
            Some(w) => (w.text, w.turn) = (text.into(), turn),
            None => {
                let over = s.read_from.remove(&path).unwrap_or_else(|| look(&path));
                s.files.insert(path, Waiting { text: text.into(), turn, over, tried: 0, failed: 0, due: Instant::now(), tell: Vec::new() });
            }
        }
        self.wake.notify_one();
        turn
    }

    /// Whether what was handed over at `turn` (or something newer) is on the disk.
    pub fn is_saved(&self, path: &Path, turn: u64) -> bool {
        self.lock().saved.get(path).is_some_and(|t| *t >= turn)
    }

    /// Whether something is still to be saved there (a save dropped for another program's isn't).
    pub fn is_waiting(&self, path: &Path) -> bool {
        self.lock().files.contains_key(path)
    }

    /// Tells `tx` "" once everything handed over for `path` so far is on the disk (tried now, whatever failed before),
    /// or why it isn't, in words for the person.
    pub fn reply_when_saved(&self, path: &Path, tx: mpsc::Sender<String>) {
        let mut s = self.lock();
        let Some(w) = s.files.get_mut(path) else {
            let _ = tx.send(String::new());
            return;
        };
        w.tell.push((w.turn, tx));
        w.due = Instant::now();
        self.wake.notify_one();
    }

    /// Tries whatever is due, the oldest first. True when there was something.
    fn step(&self) -> bool {
        self.step_with(&replace)
    }

    fn step_with(&self, replace: &Replace) -> bool {
        let now = Instant::now();
        let s = self.lock();
        let due = s.files.iter().filter(|(_, w)| w.due <= now).min_by_key(|(_, w)| w.turn);
        let Some((path, text, turn, over)) = due.map(|(p, w)| (p.clone(), w.text.clone(), w.turn, w.over)) else {
            return false;
        };
        let doubted = s.doubted.contains(&path);
        let first = !s.saved.contains_key(&path);
        drop(s);

        if first {
            sweep(&path);
        }
        let (mut theirs, mut there) = (false, over);
        let (result, new) = replace(&path, text.as_bytes(), &mut |p| {
            theirs = look(p) != over;
            if theirs {
                return Err(io::Error::other("another program changed the file meanwhile"));
            }
            if set_aside(p, doubted)? {
                there = None;
            }
            Ok(())
        });

        let mut s = self.lock();
        let s = &mut *s;
        let Some(w) = s.files.get_mut(&path) else { return true };
        // (what's there now is what the next try replaces, whether or not this one went all the way)
        (w.tried, w.over) = (turn, new.unwrap_or(there));
        if new.is_some() || there != over {
            s.doubted.remove(&path); // (that one's been set aside)
        }
        let answer = match result {
            Ok(()) => {
                if w.failed > 0 {
                    info!("{} is saved now", path.display());
                }
                (w.failed, w.due) = (0, now);
                s.saved.insert(path.clone(), turn);
                String::new()
            }
            Err(err) if theirs => {
                warn!("{} isn't saved: {err}, and theirs stays", path.display());
                for (_, tx) in w.tell.drain(..) {
                    let _ = tx.send(format!("The change is in use, but it wasn't saved: {err}."));
                }
                s.files.remove(&path);
                self.tried.notify_all();
                return true;
            }
            Err(err) => {
                w.failed += 1;
                let wait = (FIRST_WAIT * (1 << (w.failed - 1).min(8))).min(LONGEST_WAIT);
                // (every time would fill the log of a disk that's already full)
                if w.failed.is_power_of_two() {
                    warn!("{} couldn't be saved ({err}; {} so far): trying again", path.display(), w.failed);
                }
                // (someone who asked about something newer, meanwhile, is answered by a try of that)
                w.due = if w.tell.iter().any(|(t, _)| *t > turn) { now } else { Instant::now() + wait };
                format!("The change is in use, but it couldn't be saved ({err}), so it may be gone after a restart.")
            }
        };
        w.tell.retain(|(t, tx)| {
            if *t <= turn {
                let _ = tx.send(answer.clone());
            }
            *t > turn
        });
        if answer.is_empty() && w.turn == turn {
            s.files.remove(&path);
        }
        self.tried.notify_all();
        true
    }

    /// The saver's thread: saves what comes, for as long as the compositor runs.
    fn work(&self) {
        loop {
            while self.step() {}
            let s = self.lock();
            let next = s.files.values().map(|w| w.due).min();
            let now = Instant::now();
            match next {
                None => drop(self.wake.wait(s)),
                Some(at) if at > now => drop(self.wake.wait_timeout(s, at - now)),
                Some(_) => {}
            }
        }
    }

    /// Everything still waiting is tried now, and that's waited for, `most` at the longest. True when it's all saved.
    fn flush(&self, most: Duration) -> bool {
        let until = Instant::now() + most;
        let mut s = self.lock();
        let now = Instant::now();
        let mut wanted = Vec::new();
        for (path, w) in s.files.iter_mut() {
            (w.due, w.tried) = (now, 0);
            wanted.push((path.clone(), w.turn));
        }
        self.wake.notify_one();
        while wanted.iter().any(|(p, turn)| s.files.get(p).is_some_and(|w| w.tried < *turn)) {
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                break;
            }
            s = self.tried.wait_timeout(s, left).map_or_else(|e| e.into_inner().0, |(s, _)| s);
        }
        for path in s.files.keys() {
            warn!("{} couldn't be saved before the end", path.display());
        }
        s.files.is_empty()
    }
}

// ------------------------------------------------------------------------------------------------- the compositor's
static KEEPER: OnceLock<Keeper> = OnceLock::new();
static WORKING: OnceLock<bool> = OnceLock::new();

/// The compositor's own keeper, its thread started the first time something is to be saved.
fn working() -> &'static Keeper {
    let keeper = KEEPER.get_or_init(Keeper::default);
    WORKING.get_or_init(|| {
        let started = std::thread::Builder::new().name("saver".into()).spawn(move || keeper.work());
        if let Err(err) = &started {
            warn!(%err, "No thread for saving: settings are saved as they change, which can hold up the drawing");
        }
        started.is_ok()
    });
    keeper
}

/// Without the thread: saved here.
fn unless_working(keeper: &Keeper) {
    if WORKING.get() == Some(&false) {
        while keeper.step() {}
    }
}

/// ~/.config, or where the person keeps it.
pub fn config_dir() -> Option<PathBuf> {
    std::env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".config")))
}

/// One of the compositor's own files in ~/.config/huginn.
pub fn own_file(name: &str) -> Option<PathBuf> {
    Some(config_dir()?.join("huginn").join(name))
}

/// See `Keeper::read`.
pub fn read(path: Option<&Path>) -> Map<String, Value> {
    path.map(|p| KEEPER.get_or_init(Keeper::default).read(p)).unwrap_or_default()
}

/// See `Keeper::save`.
pub fn save(path: PathBuf, text: String) -> u64 {
    let keeper = working();
    let turn = keeper.save(path, text);
    unless_working(keeper);
    turn
}

/// See `Keeper::is_saved`.
pub fn is_saved(path: &Path, turn: u64) -> bool {
    working().is_saved(path, turn)
}

/// See `Keeper::is_waiting`.
pub fn is_waiting(path: &Path) -> bool {
    working().is_waiting(path)
}

/// See `Keeper::reply_when_saved`. (No `path`: there's no home folder to save anything in.)
pub fn reply_when_saved(path: Option<&Path>, tx: mpsc::Sender<String>) {
    let Some(path) = path else {
        let _ = tx.send("The change is in use, but there's no home folder to save it in.".into());
        return;
    };
    let keeper = working();
    keeper.reply_when_saved(path, tx);
    unless_working(keeper);
}

/// What's still waiting is saved now, if the disk lets it within a couple of seconds.
pub fn last_chance() {
    if let Some(keeper) = KEEPER.get() {
        unless_working(keeper);
        keeper.flush(LAST_CHANCE);
    }
}

/// Held for as long as the compositor runs (main.rs): what's waiting is saved however it ends, a panic too.
pub struct LastSave;

impl Drop for LastSave {
    fn drop(&mut self) {
        last_chance();
    }
}

// ------------------------------------------------------------------------------------------------- shutting down
/// The signal that asked the compositor to end, if one has.
static ENDING: AtomicI32 = AtomicI32::new(0);

extern "C" fn asked_to_end(signal: libc::c_int) {
    if ENDING.swap(signal, Ordering::SeqCst) == 0 {
        // SAFETY: alarm is safe in a signal handler. If the event loop is stuck, the alarm ends it.
        unsafe { libc::alarm(5) };
    }
}

/// Shutting down and logging out from outside end the session's programs with SIGTERM and SIGHUP, which used to end
/// the compositor where it stood, whatever it was saving. Now the event loop sees it (`ending`), and goes through
/// `end_by_signal`. (Programs it starts get these signals' usual meaning back when they start.)
pub fn listen_for_the_end() {
    for signal in [libc::SIGTERM, libc::SIGHUP] {
        // SAFETY: the handler only sets an atomic and an alarm
        unsafe {
            let mut action: libc::sigaction = std::mem::zeroed();
            action.sa_sigaction = asked_to_end as extern "C" fn(libc::c_int) as usize;
            action.sa_flags = libc::SA_RESTART;
            libc::sigemptyset(&mut action.sa_mask);
            let mut was: libc::sigaction = std::mem::zeroed();
            if libc::sigaction(signal, &action, &mut was) == 0 && was.sa_sigaction == libc::SIG_IGN {
                libc::sigaction(signal, &was, std::ptr::null_mut());         // (started to ignore it: nohup)
            }
        }
    }
}

pub fn ending() -> bool {
    ENDING.load(Ordering::Relaxed) != 0
}

/// Once everything's saved: ends as the signal would have ended it. Nothing when there was none.
pub fn end_by_signal() {
    let signal = ENDING.load(Ordering::SeqCst);
    if signal != 0 {
        info!(signal, "Asked to end");
        // SAFETY: the signal's usual meaning again, then the signal
        unsafe {
            libc::signal(signal, libc::SIG_DFL);
            libc::raise(signal);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;

    /// A folder of the test's own, gone after it.
    struct Folder(PathBuf);
    impl Folder {
        fn new() -> Self {
            let f = std::env::temp_dir().join(format!("huginn-keep-test-{}", random_name().unwrap()));
            fs::create_dir(&f).unwrap();
            Folder(f)
        }
        fn at(&self, name: &str) -> PathBuf {
            self.0.join(name)
        }
        fn names(&self) -> Vec<String> {
            let mut n: Vec<_> = fs::read_dir(&self.0).unwrap().flatten().map(|e| e.file_name().to_string_lossy().into_owned()).collect();
            n.sort();
            n
        }
    }
    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn all(keeper: &Keeper) {
        while keeper.step() {}
    }

    #[test]
    fn written_whole_private_and_nothing_left_beside_it() {
        let f = Folder::new();
        let path = f.at("new/places.json");
        write_whole(&path, b"{}").unwrap();
        write_whole(&path, b"{\"a\":1}").unwrap();
        assert_eq!(fs::read(&path).unwrap(), b"{\"a\":1}");
        assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(fs::read_dir(f.at("new")).unwrap().count(), 1);
    }

    #[test]
    fn a_failed_write_leaves_the_old_file_and_no_temporary_one() {
        let f = Folder::new();
        let path = f.at("displays.json");
        fs::write(&path, "{\"old\":1}").unwrap();
        // (as when the disk fails at the last moment)
        replace(&path, b"{\"new\":1}", &mut |_| Err(io::Error::from_raw_os_error(libc::ENOSPC))).0.unwrap_err();
        assert_eq!(fs::read_to_string(&path).unwrap(), "{\"old\":1}");
        assert_eq!(f.names(), ["displays.json"]);
        // a folder where the file should be can't be replaced: nothing left behind
        fs::create_dir_all(f.at("input.json/inside")).unwrap();
        write_whole(&f.at("input.json"), b"{}").unwrap_err();
        assert_eq!(f.names(), ["displays.json", "input.json"]);
    }

    #[test]
    fn a_link_to_the_settings_stays_a_link() {
        let f = Folder::new();
        fs::create_dir(f.at("elsewhere")).unwrap();
        fs::write(f.at("elsewhere/mine.json"), "{}").unwrap();
        std::os::unix::fs::symlink(f.at("elsewhere/mine.json"), f.at("input.json")).unwrap();
        write_whole(&f.at("input.json"), b"{\"a\":1}").unwrap();
        assert!(fs::symlink_metadata(f.at("input.json")).unwrap().is_symlink());
        assert_eq!(fs::read_to_string(f.at("elsewhere/mine.json")).unwrap(), "{\"a\":1}");
    }

    #[test]
    fn a_private_file_is_never_someone_elses() {
        let f = Folder::new();
        fs::write(f.at("theirs"), "x").unwrap();
        std::os::unix::fs::symlink(f.at("nowhere"), f.at("link")).unwrap();
        assert!(create_private(&f.at("theirs")).is_err());
        assert!(create_private(&f.at("link")).is_err());
        assert!(!f.at("nowhere").exists());
    }

    #[test]
    fn what_waits_is_what_is_read_and_the_newest_wins() {
        let (f, k) = (Folder::new(), Keeper::default());
        let path = f.at("displays.json");
        let first = k.save(path.clone(), "{\"a\":1}".into());
        let second = k.save(path.clone(), "{\"a\":2}".into());
        assert!(!path.exists() && !k.is_saved(&path, first));
        assert_eq!(k.read(&path)["a"], 2);
        all(&k);
        assert!(k.is_saved(&path, second) && k.lock().files.is_empty());
        assert_eq!(fs::read_to_string(&path).unwrap(), "{\"a\":2}");
        assert_eq!(k.read(&path)["a"], 2);
    }

    #[test]
    fn a_failed_save_is_told_kept_and_tried_again_but_not_at_once() {
        let (f, k) = (Folder::new(), Keeper::default());
        fs::write(f.at("huginn"), "a file where the folder should be").unwrap();
        let path = f.at("huginn/input.json");
        let turn = k.save(path.clone(), "{\"a\":1}".into());
        let (tx, rx) = mpsc::channel();
        k.reply_when_saved(&path, tx);
        assert!(k.step());
        assert!(rx.try_recv().unwrap().contains("couldn't be saved"));
        assert!(!k.is_saved(&path, turn));
        assert!(!k.step()); // (waits its time, also when there's something newer)
        let newer = k.save(path.clone(), "{\"a\":2}".into());
        assert!(!k.step());
        assert_eq!(k.read(&path)["a"], 2); // (nothing lost meanwhile)
        // the trouble's gone, and its time has come
        fs::remove_file(f.at("huginn")).unwrap();
        k.lock().files.get_mut(&path).unwrap().due = Instant::now();
        all(&k);
        assert!(k.is_saved(&path, newer));
        assert_eq!(fs::read_to_string(&path).unwrap(), "{\"a\":2}");
    }

    #[test]
    fn a_save_that_got_halfway_is_finished_not_taken_for_someone_elses() {
        let full = || io::Error::from_raw_os_error(libc::ENOSPC);
        let (f, k) = (Folder::new(), Keeper::default());
        let path = f.at("displays.json");
        fs::write(&path, "{damaged").unwrap();
        k.read(&path);
        let turn = k.save(path.clone(), "{\"a\":1}".into());
        let now = || k.lock().files.get_mut(&path).unwrap().due = Instant::now();
        // the damaged one was set aside, then the disk failed
        k.step_with(&move |p, _, before| (before(p).and(Err(full())), None));
        assert!(!path.exists() && k.is_waiting(&path));
        now();
        // the new one took the name, then flushing the folder failed
        k.step_with(&move |p, text, before| (Err(full()), replace(p, text, before).1));
        assert!(path.exists() && !k.is_saved(&path, turn));
        now();
        k.step();
        assert!(k.is_saved(&path, turn));
        assert_eq!(f.names().len(), 2); // (it, and the damaged one, set aside once)
    }

    #[test]
    fn success_is_said_only_once_its_on_the_disk() {
        let (f, k) = (Folder::new(), Keeper::default());
        let path = f.at("input.json");
        k.save(path.clone(), "{\"a\":1}".into());
        let (tx, rx) = mpsc::channel();
        k.reply_when_saved(&path, tx.clone());
        assert!(rx.try_recv().is_err());
        all(&k);
        assert_eq!(rx.try_recv().unwrap(), "");
        assert!(path.exists());
        k.reply_when_saved(&path, tx); // nothing waiting: at once
        assert_eq!(rx.try_recv().unwrap(), "");
    }

    #[test]
    fn a_damaged_file_is_kept_not_written_over() {
        for bad in [&b"{\"DP-1\": {\"w\": 38"[..], b"", b"[1, 2]", b"\xff\xfe"] {
            let (f, k) = (Folder::new(), Keeper::default());
            let path = f.at("displays.json");
            fs::write(&path, bad).unwrap();
            assert!(k.read(&path).is_empty());
            assert_eq!(fs::read(&path).unwrap(), bad); // (reading moves nothing)
            k.save(path.clone(), "{\"a\":1}".into());
            all(&k);
            assert_eq!(fs::read_to_string(&path).unwrap(), "{\"a\":1}");
            let names = f.names();
            assert_eq!(names.len(), 2, "{names:?}");
            assert!(names[1].starts_with("displays.json.damaged-"));
            assert_eq!(fs::read(f.at(&names[1])).unwrap(), bad);
        }
    }

    #[test]
    fn a_file_that_couldnt_be_read_is_kept_even_if_it_can_be_now() {
        let (f, k) = (Folder::new(), Keeper::default());
        let path = f.at("places.json");
        fs::write(&path, "{\"precious\":1}").unwrap();
        k.lock().doubted.insert(path.clone()); // (a read of it failed, as a disk's may for a moment)
        k.save(path.clone(), "{}".into());
        all(&k);
        let names = f.names();
        assert_eq!(names.len(), 2, "{names:?}");
        assert_eq!(fs::read_to_string(f.at(&names[1])).unwrap(), "{\"precious\":1}");
        // and something that can't be read at all (also for root)
        let path = f.at("input.json");
        fs::create_dir(&path).unwrap();
        assert!(k.read(&path).is_empty() && k.lock().doubted.contains(&path));
    }

    #[test]
    fn what_another_program_wrote_meanwhile_stays() {
        let (f, k) = (Folder::new(), Keeper::default());
        let path = f.at("displays.json");
        // reading never writes
        fs::write(&path, "{\"a\":0}").unwrap();
        k.read(&path);
        assert!(!k.step());
        // written by someone else after it was read, or while the save waited
        for late in [false, true] {
            k.read(&path);
            if late {
                k.save(path.clone(), "{\"a\":1}".into());
            }
            fs::write(f.at("theirs"), "{\"signind\":1}").unwrap();
            fs::rename(f.at("theirs"), &path).unwrap();
            if !late {
                k.save(path.clone(), "{\"a\":1}".into());
            }
            let (tx, rx) = mpsc::channel();
            k.reply_when_saved(&path, tx);
            all(&k);
            assert!(rx.try_recv().unwrap().contains("wasn't saved"));
            assert!(!k.is_waiting(&path));
            assert_eq!(fs::read_to_string(&path).unwrap(), "{\"signind\":1}");
            assert_eq!(k.read(&path)["signind"], 1); // (and it's what counts from now on)
        }
        // taken away meanwhile: it stays away
        k.save(path.clone(), "{\"a\":1}".into());
        fs::remove_file(&path).unwrap();
        all(&k);
        assert!(f.names().is_empty());
        // our own saves, one after another, are not someone else's
        for n in 0..3 {
            k.read(&path);
            let turn = k.save(path.clone(), format!("{{\"a\":{n}}}"));
            all(&k);
            assert!(k.is_saved(&path, turn));
        }
    }

    #[test]
    fn saved_in_the_order_it_came() {
        let (f, k) = (Folder::new(), Keeper::default());
        let (a, b) = (f.at("a.json"), f.at("b.json"));
        k.save(a.clone(), "{}".into());
        k.save(b.clone(), "{}".into());
        k.step();
        assert!(a.exists() && !b.exists());
        k.step();
        assert!(b.exists());
    }

    #[test]
    fn the_last_chance_saves_whats_waiting_and_ends_in_time_when_it_cant() {
        let (f, k) = (Folder::new(), &*Box::leak(Box::new(Keeper::default())));
        std::thread::spawn(move || k.work());
        let path = f.at("places.json");
        k.save(path.clone(), "{\"a\":1}".into());
        assert!(k.flush(Duration::from_secs(20)));
        assert!(path.exists());
        fs::write(f.at("file"), "").unwrap();
        k.save(f.at("file/input.json"), "{}".into());
        let began = Instant::now();
        assert!(!k.flush(Duration::from_secs(20)));
        assert!(began.elapsed() < Duration::from_secs(10)); // (tried once and told, not waited out)
    }

    /// What `shutting_down_saves_first` runs as a program of its own: saves something and is asked to end.
    #[test]
    #[ignore = "run by shutting_down_saves_first"]
    fn a_program_asked_to_end() {
        let Some(path) = std::env::var_os("HUGINN_KEEP_TEST").map(PathBuf::from) else { return };
        listen_for_the_end();
        // SAFETY: to this process; the handler only notes it
        unsafe {
            libc::raise(libc::SIGTERM);
            libc::raise(libc::SIGHUP); // (logind sends both)
        }
        assert!(ending());
        save(path, "{\"a\":1}".into());
        last_chance();
        end_by_signal();
        unreachable!("the signal ends it");
    }

    #[test]
    fn shutting_down_saves_first() {
        use std::os::unix::process::ExitStatusExt;
        let f = Folder::new();
        let ended = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "keep::tests::a_program_asked_to_end", "--ignored"])
            .env("HUGINN_KEEP_TEST", f.at("places.json"))
            .output()
            .unwrap();
        assert!(matches!(ended.status.signal(), Some(libc::SIGTERM | libc::SIGHUP)), "{ended:?}");
        assert_eq!(fs::read_to_string(f.at("places.json")).unwrap(), "{\"a\":1}");
    }

    #[test]
    fn leftovers_go_once_theyre_old() {
        let f = Folder::new();
        let old = fs::File::create(f.at(".places.json.abc.saving")).unwrap();
        old.set_modified(std::time::SystemTime::now() - Duration::from_secs(7200)).unwrap();
        fs::write(f.at(".places.json.new.saving"), "").unwrap();
        fs::write(f.at(".other.json.abc.saving"), "").unwrap();
        sweep(&f.at("places.json"));
        assert_eq!(f.names(), [".other.json.abc.saving", ".places.json.new.saving"]);
    }
}
