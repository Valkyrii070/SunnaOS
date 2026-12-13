//! Where windows open: each app's window comes back where it was and at its size (Settings › Desktop & Dock,
//! "Windows open where they were"; ~/.config/huginn/places.json), and rules for particular apps
//! (~/.config/huginn/window-rules.json, written by hand):
//!
//! ```json
//! [{"app": "org.gimp.GIMP", "maximise": true},
//!  {"app": "huginn-terminal", "size": [900, 560], "position": [40, 60]},
//!  {"app": "discord", "title": "Discord", "space": 2}]
//! ```
//! "app" is the app's id (as the window list gives it), "title" a part of the title; "space" counts from 1. Settings ›
//! Desktop & Dock › Where apps open writes them too, with "screen" (a screen's make, model and serial, its name, or
//! "main") and "ontop" (kept on top of other windows).

use std::sync::atomic::{AtomicBool, Ordering};

use serde_json::{Value, json};
use smithay::{
    desktop::space::SpaceElement,
    utils::{Logical, Point, Rectangle, Size},
};

use crate::{
    shell::WindowElement,
    state::{Backend, HuginnState},
};

/// "Windows open where they were" (the shell says, with the dock's layout).
pub static REMEMBER: AtomicBool = AtomicBool::new(true);

/// The rules, written by hand or by Settings: only read here.
fn rules() -> Value {
    crate::keep::own_file("window-rules.json")
        .and_then(|f| std::fs::read_to_string(f).ok())
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or(Value::Null)
}

#[derive(Default)]
pub struct Places {
    /// app -> where its window last was (logical, desktop)
    pub seen: std::collections::HashMap<String, Rectangle<i32, Logical>>,
    /// changed since they were last on the disk
    pub dirty: bool,
    /// handed over to be saved, as this turn of keep.rs's
    sent: Option<u64>,
    pub loaded: bool,
}

impl Places {
    fn text(&self) -> String {
        let all: serde_json::Map<String, Value> =
            self.seen.iter().map(|(a, r)| (a.clone(), json!([r.loc.x, r.loc.y, r.size.w, r.size.h]))).collect();
        Value::Object(all).to_string()
    }

    /// Saves them if they changed: handed over once (`save` gives the turn), and dirty until that turn is `saved`.
    /// keep.rs tries again by itself when it fails; if it let go of them (`waiting` false: another program wrote the file
    /// meanwhile) they're handed over again next time.
    fn keep(&mut self, save: impl FnOnce(String) -> u64, saved: impl FnOnce(u64) -> bool, waiting: impl FnOnce() -> bool) {
        if !self.dirty {
            return;
        }
        match self.sent {
            None => self.sent = Some(save(self.text())),
            Some(turn) if saved(turn) => (self.dirty, self.sent) = (false, None),
            Some(_) if !waiting() => self.sent = None,
            Some(_) => {}
        }
    }
}

/// Where a window of this size goes so that all of it is in `area`, as near to `at` as it can be. One that's bigger than
/// the area has its top-left corner there: that's where its title and buttons are.
pub fn kept_inside(at: Point<i32, Logical>, size: Size<i32, Logical>, area: Rectangle<i32, Logical>) -> Point<i32, Logical> {
    let last = area.loc + Point::from(((area.size.w - size.w).max(0), (area.size.h - size.h).max(0)));
    Point::from((at.x.clamp(area.loc.x, last.x), at.y.clamp(area.loc.y, last.y)))
}

/// A screen, for working out where a window goes.
struct Screen {
    whole: Rectangle<i32, Logical>,
    /// between the top bar and the dock
    room: Rectangle<i32, Logical>,
}

/// Where a window goes that was remembered at `was` and is to be put at `at` (there, or a step aside from another of its
/// app's), so that all of it shows: it was kept on a bigger screen, or the step took it over the edge. It stays on the
/// screen it was on, also when the step reaches into the next one. A window remembered over two screens was put there by
/// the person, and goes where it's told.
fn brought_in(at: Point<i32, Logical>, was: Rectangle<i32, Logical>, screens: &[Screen]) -> Point<i32, Logical> {
    let on: Vec<_> = screens.iter().filter(|s| s.whole.overlaps(was)).collect();
    let home = match on[..] {
        [one] => Some(one),
        [] => screens.iter().find(|s| s.whole.contains(at)), // (its own screen is gone, and it was found another)
        _ => None,
    };
    home.map_or(at, |s| kept_inside(at, was.size, s.room))
}

/// The widest or tallest a window is ever opened: as much as X11 knows, and more than any screen. What an app says or a
/// file holds may be any number, and sums with far bigger ones would run over.
const LARGEST: i32 = 32767;

/// The size a window opens at: `want`, but never smaller or bigger than the window says it can be (xdg-shell's min and max
/// size, 0 for no limit). A window that can't change size has them the same, and opens at that. A smallest size above the
/// largest makes no sense: the largest is left out then. A smallest size counts even when the screen has less room, as the
/// window would be cut off otherwise.
fn within_limits(want: Size<i32, Logical>, min: Size<i32, Logical>, max: Size<i32, Logical>) -> Size<i32, Logical> {
    fn one(want: i32, min: i32, max: i32) -> i32 {
        let min = min.clamp(1, LARGEST);
        let max = if max < min { LARGEST } else { max.min(LARGEST) };
        want.clamp(min, max)
    }
    Size::from((one(want.w, min.w, max.w), one(want.h, min.h, max.h)))
}

/// The first rule for this app and title, if any.
fn rule(app: &str, title: &str) -> Option<Value> {
    let rules = rules();
    rules.as_array()?.iter().find(|r| {
        r.get("app").and_then(|a| a.as_str()).is_some_and(|a| a.eq_ignore_ascii_case(app))
            && r.get("title").and_then(|t| t.as_str()).is_none_or(|t| title.contains(t))
    }).cloned()
}

impl<B: Backend + 'static> HuginnState<B> {
    /// A window being put on the screen for the first time: its rule, else where the app's window last was.
    /// Returns where it goes (its top-left), or None to leave it to the usual placing.
    pub fn place_from_memory(&mut self, window: &WindowElement) -> Option<Point<i32, Logical>> {
        let (title, app) = crate::shell::window_names(window);
        let id = crate::huginn::window_id(window);
        // (its own limits: it has told them by now, with its first picture. X11 windows don't come here: x11.rs places them)
        let (min, max) = crate::wm::size_limits_of(window);
        if let Some(r) = rule(&app, &title) {
            let n = |k: &str, i: usize| r.get(k).and_then(|v| v.get(i)).and_then(|v| v.as_i64()).map(|v| v.clamp(-i64::from(LARGEST), i64::from(LARGEST)) as i32);
            if let Some(space) = r.get("space").and_then(|v| v.as_u64()).filter(|s| *s >= 1) {
                let to = space - 1;
                self.handle.insert_idle(move |state| state.space_do(&format!("move:{id}:{to}")));
            }
            if r.get("ontop").and_then(|v| v.as_bool()) == Some(true) {
                let w = window.clone();
                self.handle.insert_idle(move |state| state.set_above(&w, true));
            }
            // the screen it opens on (when that screen is here)
            let area = r.get("screen").and_then(|v| v.as_str()).and_then(|want| self.rule_screen(want));
            if r.get("maximise").and_then(|v| v.as_bool()) == Some(true) {
                if let Some(t) = window.0.toplevel().cloned() {
                    if let Some(a) = area {
                        self.space.map_element(window.clone(), a.loc, false);
                    }
                    let state: &mut Self = self;
                    smithay::wayland::shell::xdg::XdgShellHandler::maximize_request(state, t);
                    // where the filled window is (place_window takes the window's own offset back off)
                    return self.space.element_location(window).map(|l| l + window.geometry().loc);
                }
            }
            if let (Some(w), Some(h)) = (n("size", 0), n("size", 1)) {
                let size = within_limits(Size::from((w.max(200), h.max(120))), min, max);
                self.configure_size(window, size, false);
            }
            if let (Some(x), Some(y)) = (n("position", 0), n("position", 1)) {
                let at = Point::from((x, y));
                return Some(match area {
                    Some(a) => a.loc + at,                       // a place on that screen
                    None => self.on_a_screen(at),
                });
            }
            if let Some(a) = area {                              // the middle of that screen
                let size = window.geometry().size;
                return Some(Point::from((a.loc.x + (a.size.w - size.w).max(0) / 2, a.loc.y + (a.size.h - size.h).max(0) / 2)));
            }
            return None;
        }
        if !REMEMBER.load(Ordering::Relaxed) {
            return None;
        }
        self.load_places();
        let was = *self.huginn.places.seen.get(&app)?;
        // a second window of the app goes beside the first, not on it
        let taken = self.space.elements().filter(|w| *w != window).any(|w| crate::shell::window_names(w).1 == app);
        // no bigger than the room its screen has now (a smaller screen, or a taller bar, since)
        let room = self
            .space
            .outputs()
            .find(|o| self.space.output_geometry(o).is_some_and(|g| g.contains(was.loc)))
            .or_else(|| self.space.outputs().next())
            .map(|o| smithay::desktop::layer_map_for_output(o).non_exclusive_zone().size);
        let size = match room {
            Some(r) if r.w > 0 && r.h > 0 => Size::from((was.size.w.min(r.w), was.size.h.min(r.h))),
            _ => was.size,
        };
        let size = within_limits(size, min, max);
        self.configure_size(window, size, false);
        let at = if taken { was.loc + Point::from((32, 32)) } else { was.loc };
        Some(self.whole_on_its_screen(self.on_a_screen(at), Rectangle::new(was.loc, size)))
    }

    /// `at`, moved so that the whole window shows, for a window remembered at `was` (see `brought_in`).
    fn whole_on_its_screen(&self, at: Point<i32, Logical>, was: Rectangle<i32, Logical>) -> Point<i32, Logical> {
        let screens: Vec<_> = self
            .space
            .outputs()
            .filter(|o| crate::displays::mirror_of(o).is_none())
            .filter_map(|o| {
                let whole = self.space.output_geometry(o)?;
                let zone = smithay::desktop::layer_map_for_output(o).non_exclusive_zone();
                Some(Screen { whole, room: Rectangle::new(whole.loc + zone.loc, zone.size) })
            })
            .collect();
        brought_in(at, was, &screens)
    }

    /// A rule's screen, if it's here: its make, model and serial (displays::key), its name, or "main". Its work area.
    fn rule_screen(&self, want: &str) -> Option<Rectangle<i32, Logical>> {
        let main = crate::displays::main_name();
        let o = self.space.outputs().find(|o| {
            crate::displays::mirror_of(o).is_none()
                && (crate::displays::key(o) == want || o.name() == want || (want == "main" && main.as_deref().is_none_or(|m| m == o.name())))
        })?;
        let geo = self.space.output_geometry(o)?;
        let zone = smithay::desktop::layer_map_for_output(o).non_exclusive_zone();
        Some(Rectangle::new(geo.loc + zone.loc, zone.size))
    }

    /// A point kept on one of the screens (a screen that's gone since).
    fn on_a_screen(&self, at: Point<i32, Logical>) -> Point<i32, Logical> {
        let inside = self.space.outputs().any(|o| self.space.output_geometry(o).is_some_and(|g| g.contains(at)));
        if inside {
            return at;
        }
        // (its screen gone: the main screen, the dock's, rather than whichever happens to be first)
        let main = crate::displays::main_name();
        self.space
            .outputs()
            .find(|o| main.as_deref() == Some(o.name().as_str()))
            .or_else(|| self.space.outputs().next())
            .and_then(|o| self.space.output_geometry(o))
            .map_or(at, |g| g.loc + Point::from((60, 60)))
    }

    fn load_places(&mut self) {
        if self.huginn.places.loaded {
            return;
        }
        self.huginn.places.loaded = true;
        for (app, r) in crate::keep::read(crate::keep::own_file("places.json").as_deref()) {
            let n = |i: usize| r.get(i).and_then(|v| v.as_i64()).unwrap_or(0) as i32;
            if n(2) > 0 && n(3) > 0 {
                self.huginn.places.seen.insert(app, Rectangle::new((n(0), n(1)).into(), (n(2), n(3)).into()));
            }
        }
    }

    /// Now and then: where each app's free-standing window is (not snapped, filled or full screen), saved when it
    /// changed.
    pub fn note_places(&mut self) {
        if !REMEMBER.load(Ordering::Relaxed) {
            return;
        }
        self.load_places();
        let mut changed = false;
        let windows: Vec<WindowElement> = self.space.elements().cloned().collect();
        for w in windows {
            let id = crate::huginn::window_id(&w);
            if self.huginn.wm.snapped.contains_key(&id) {
                continue;
            }
            let maxed = w.0.toplevel().is_some_and(|t| {
                t.with_pending_state(|s| {
                    s.states.contains(smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State::Maximized)
                        || s.states.contains(smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State::Fullscreen)
                })
            });
            if maxed {
                continue;
            }
            let Some(loc) = self.space.element_location(&w) else { continue };
            let g = w.geometry();
            if g.size.w < 120 || g.size.h < 80 {
                continue;
            }
            let app = crate::shell::window_names(&w).1;
            if app.is_empty() {
                continue;
            }
            let rect = Rectangle::new(loc + g.loc, g.size);
            if self.huginn.places.seen.get(&app) != Some(&rect) {
                self.huginn.places.seen.insert(app, rect);
                changed = true;
            }
        }
        let places = &mut self.huginn.places;
        if changed {
            (places.dirty, places.sent) = (true, None);
        }
        if let Some(path) = crate::keep::own_file("places.json") {
            places.keep(|text| crate::keep::save(path.clone(), text), |turn| crate::keep::is_saved(&path, turn), || crate::keep::is_waiting(&path));
        }
    }

    /// The compositor is about to end: where the windows are now, and whatever else is still waiting, is saved. If it
    /// was a signal that ends it (the computer is shutting down), it ends here.
    pub fn last_save(&mut self) {
        self.note_places();
        crate::keep::last_chance();
        crate::keep::end_by_signal();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_stepping_aside_stays_on_the_screen() {
        // a 1280x800 screen under a 44 px bar, as in the virtual machine it was seen in
        let area = Rectangle::new((0, 44).into(), (1280, 756).into());
        let put = |x, y, w, h| kept_inside((x, y).into(), (w, h).into(), area);
        // Easel as big as the screen, stepping aside from Clips: it was put at 32,76 with two edges off the screen
        assert_eq!(put(32, 76, 1280, 756), Point::from((0, 44)));
        // a smaller one steps aside as before, as far as there's room
        assert_eq!(put(122, 94, 1100, 700), Point::from((122, 94)));
        assert_eq!(put(202, 114, 1100, 700), Point::from((180, 100)));
        // bigger than the screen: its title and buttons still show
        assert_eq!(put(32, 76, 1400, 880), Point::from((0, 44)));
        assert_eq!(put(-500, -20, 600, 400), Point::from((0, 44)));
        // a screen to the right of another keeps it on itself
        let second = Rectangle::new((1280, 0).into(), (1366, 768).into());
        assert_eq!(kept_inside((2000, 300).into(), (1366, 768).into(), second), Point::from((1280, 0)));
    }

    #[test]
    fn a_step_aside_doesnt_reach_into_the_next_screen() {
        let screen = |x, w, h| Screen { whole: Rectangle::new((x, 0).into(), (w, h).into()), room: Rectangle::new((x, 44).into(), (w, h - 44).into()) };
        let one = [screen(0, 1280, 800)];
        let two = [screen(0, 1280, 800), screen(1280, 1920, 1080)];
        let put = |at: (i32, i32), was: (i32, i32), size: (i32, i32), screens: &[Screen]| brought_in(at.into(), Rectangle::new(was.into(), size.into()), screens);
        // a second window as big as the left screen: not 32 px over the right one
        assert_eq!(put((32, 76), (0, 44), (1280, 756), &two), Point::from((0, 44)));
        assert_eq!(put((32, 76), (0, 44), (1280, 756), &one), Point::from((0, 44)));
        // a small one at the edge, whose step would begin on the right screen
        assert_eq!(put((1282, 132), (1250, 100), (30, 30), &two), Point::from((1250, 132)));
        // one the person put over both stays over both
        assert_eq!(put((1000, 100), (1000, 100), (600, 400), &two), Point::from((1000, 100)));
        // its screen is gone: whole on the one it was found
        assert_eq!(put((60, 60), (4000, 100), (1280, 756), &one), Point::from((0, 44)));
    }

    #[test]
    fn a_window_opens_no_smaller_or_bigger_than_it_can_be() {
        let opens = |want: (i32, i32), min: (i32, i32), max: (i32, i32)| {
            let size = within_limits(want.into(), min.into(), max.into());
            (size.w, size.h)
        };
        // the Open window, remembered at the size of a small question with the same name
        assert_eq!(opens((460, 210), (720, 440), (0, 0)), (720, 440));
        // no limits: as remembered
        assert_eq!(opens((460, 210), (0, 0), (0, 0)), (460, 210));
        // a largest size, and a limit in one direction only
        assert_eq!(opens((1280, 756), (0, 0), (900, 600)), (900, 600));
        assert_eq!(opens((1280, 100), (0, 300), (900, 0)), (900, 300));
        // it can't change size: that size, whatever was remembered
        assert_eq!(opens((1280, 756), (460, 210), (460, 210)), (460, 210));
        assert_eq!(opens((100, 100), (460, 210), (460, 210)), (460, 210));
        // its smallest is more than the screen had room for
        assert_eq!(opens((1280, 756), (1400, 880), (0, 0)), (1400, 880));
    }

    #[test]
    fn limits_that_make_no_sense_do_no_harm() {
        let opens = |want: i32, min: i32, max: i32| within_limits((want, 600).into(), (min, 0).into(), (max, 0).into()).w;
        assert_eq!(opens(800, 900, 300), 900); // the smallest above the largest: only the smallest counts
        assert_eq!(opens(1000, 900, 300), 1000);
        assert_eq!(opens(800, i32::MAX, i32::MAX), LARGEST);
        assert_eq!(opens(i32::MAX, 0, 0), LARGEST);
        assert_eq!(opens(0, 0, 0), 1); // (a negative one can't be said: the client is sent away, and Size refuses it)
    }

    #[test]
    fn places_stay_dirty_until_theyre_on_the_disk() {
        let mut p = Places::default();
        p.keep(|_| panic!("nothing changed"), |_| true, || false);
        p.seen.insert("huginn-files".into(), Rectangle::new((10, 20).into(), (800, 600).into()));
        p.dirty = true;
        p.keep(
            |text| {
                assert_eq!(text, "{\"huginn-files\":[10,20,800,600]}");
                7
            },
            |_| false,
            || true,
        );
        assert!(p.dirty);
        p.keep(|_| panic!("handed over already: it's tried again without"), |turn| turn != 7, || true); // (failed, or still writing)
        assert!(p.dirty);
        (p.dirty, p.sent) = (true, None); // (a window moved meanwhile)
        p.keep(|_| 8, |_| panic!("the old turn doesn't matter any more"), || true);
        p.keep(|_| panic!("not yet"), |_| false, || false); // (let go of: handed over again)
        p.keep(|_| 8, |_| false, || false);
        p.keep(|_| panic!("handed over already"), |turn| turn == 8, || false);
        assert!(!p.dirty);
    }
}
