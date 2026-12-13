//! Frame times, for the frame-time display (Super+Alt+F, Settings › Displays): for each screen, when each frame was
//! shown and how long drawing it took. Kept for the last few hundred frames; the shell asks for the numbers over the
//! bus (`org.huginn.Compositor.FrameStats`) about twice a second while the display is on.

use std::{
    collections::{HashMap, VecDeque},
    sync::Mutex,
    time::{Duration, Instant},
};

const KEEP: usize = 600;

#[derive(Default)]
struct Screen {
    hz: f64,
    shown: VecDeque<Instant>,
    drawn: VecDeque<(Instant, f64)>,
}

static SCREENS: Mutex<Option<HashMap<String, Screen>>> = Mutex::new(None);

fn with<F: FnOnce(&mut Screen)>(name: &str, f: F) {
    if let Ok(mut all) = SCREENS.lock() {
        f(all.get_or_insert_with(HashMap::new).entry(name.to_string()).or_default());
    }
}

/// A frame reached the screen (its vblank).
pub fn shown(name: &str, hz: f64) {
    with(name, |s| {
        s.hz = hz;
        s.shown.push_back(Instant::now());
        while s.shown.len() > KEEP {
            s.shown.pop_front();
        }
    });
}

/// A frame was drawn, taking this long.
pub fn drawn(name: &str, took: Duration) {
    with(name, |s| {
        s.drawn.push_back((Instant::now(), took.as_secs_f64() * 1000.0));
        while s.drawn.len() > KEEP {
            s.drawn.pop_front();
        }
    });
}

/// The last second, per screen, as JSON: [{"screen", "hz", "fps", "frameMs" (the average time between frames),
/// "worstMs", "late" (frames that took over one and a half refreshes), "drawMs", "drawWorstMs"}].
pub fn report() -> String {
    let now = Instant::now();
    let second = Duration::from_secs(1);
    let mut rows = Vec::new();
    if let Ok(mut all) = SCREENS.lock() {
        // (a screen not heard from for a minute has gone: its entry goes too, rather than staying for the session)
        if let Some(a) = all.as_mut() {
            a.retain(|_, s| s.shown.back().or(s.drawn.back().map(|(t, _)| t)).is_some_and(|t| now.duration_since(*t) < Duration::from_secs(60)));
        }
        let mut names: Vec<&String> = all.as_ref().map(|a| a.keys().collect()).unwrap_or_default();
        names.sort();
        for name in names {
            let s = &all.as_ref().unwrap()[name];
            let recent: Vec<&Instant> = s.shown.iter().filter(|t| now.duration_since(**t) <= second).collect();
            let gaps: Vec<f64> = recent.windows(2).map(|w| w[1].duration_since(*w[0]).as_secs_f64() * 1000.0).collect();
            let period = if s.hz > 0.0 { 1000.0 / s.hz } else { 16.7 };
            let draws: Vec<f64> = s.drawn.iter().filter(|(t, _)| now.duration_since(*t) <= second).map(|(_, ms)| *ms).collect();
            let avg = |v: &[f64]| if v.is_empty() { 0.0 } else { v.iter().sum::<f64>() / v.len() as f64 };
            let worst = |v: &[f64]| v.iter().cloned().fold(0.0, f64::max);
            rows.push(serde_json::json!({
                "screen": name, "hz": (s.hz * 10.0).round() / 10.0, "fps": recent.len(),
                "frameMs": (avg(&gaps) * 100.0).round() / 100.0, "worstMs": (worst(&gaps) * 100.0).round() / 100.0,
                "late": gaps.iter().filter(|g| **g > period * 1.5).count(),
                "drawMs": (avg(&draws) * 100.0).round() / 100.0, "drawWorstMs": (worst(&draws) * 100.0).round() / 100.0,
            }));
        }
    }
    serde_json::Value::Array(rows).to_string()
}

// ---------------------------------------------------------------------------------------------------------------
// The game stats overlay (Super+Alt+G): the frames of the window a game is playing in, counted as it hands them over
// (each commit of its surface), so the rate is the game's own: above the screen's Hz when it tears, its own
// stutter when it has one. The window is the one filling a screen (fullscreen), else the focused one.
//
// The shell also keeps them (a test run's frame times, a bug report's last half minute): each report carries every
// gap of the last three seconds and a running count of the window's frames, so asking once a second misses none.

const GAME_KEEP: Duration = Duration::from_secs(3);

#[derive(Default)]
struct Game {
    surface: Option<smithay::reexports::wayland_server::backend::ObjectId>,
    app: String,
    full: bool,
    pid: i32,
    seq: u64,
    frames: VecDeque<Instant>,
}

static GAMES: Mutex<Option<HashMap<String, Game>>> = Mutex::new(None);

/// Which window's frames to count on each screen (the compositor's tick says, every two seconds).
pub fn watch(screen: &str, surface: Option<smithay::reexports::wayland_server::backend::ObjectId>, app: &str, full: bool, pid: i32) {
    if let Ok(mut all) = GAMES.lock() {
        let g = all.get_or_insert_with(HashMap::new).entry(screen.to_string()).or_default();
        if g.surface != surface {
            g.frames.clear();
            g.seq = 0;
        }
        g.surface = surface;
        g.app = app.to_string();
        g.full = full;
        g.pid = pid;
    }
}

/// A surface handed over a frame (shell/mod.rs: commit).
pub fn committed(surface: &smithay::reexports::wayland_server::backend::ObjectId) {
    if let Ok(mut all) = GAMES.lock() {
        if let Some(all) = all.as_mut() {
            for g in all.values_mut() {
                if g.surface.as_ref() == Some(surface) {
                    add_frame(g, Instant::now());
                }
            }
        }
    }
}

fn add_frame(g: &mut Game, now: Instant) {
    g.frames.push_back(now);
    g.seq += 1;
    while g.frames.len() > 3000 || g.frames.front().is_some_and(|t| now.duration_since(*t) > GAME_KEEP) {
        g.frames.pop_front();
    }
}

/// One screen's watched window, as a report row: its name and process, whether it fills the screen, its frames over
/// the last second, the average and longest gap between them (ms), and for the shell's own keeping "seq" (frames
/// counted since it was first watched) and "gaps": every gap of the last three seconds, oldest first, the last one
/// ending at frame number "seq".
fn game_row(name: &str, g: &Game, now: Instant) -> serde_json::Value {
    let recent: Vec<&Instant> = g.frames.iter().filter(|t| now.duration_since(**t) <= Duration::from_secs(1)).collect();
    let gaps: Vec<f64> = recent.windows(2).map(|w| w[1].duration_since(*w[0]).as_secs_f64() * 1000.0).collect();
    let avg = if gaps.is_empty() { 0.0 } else { gaps.iter().sum::<f64>() / gaps.len() as f64 };
    let worst = gaps.iter().cloned().fold(0.0, f64::max);
    let all: Vec<f64> = g
        .frames
        .iter()
        .zip(g.frames.iter().skip(1))
        .map(|(a, b)| (b.duration_since(*a).as_secs_f64() * 100_000.0).round() / 100.0)
        .collect();
    serde_json::json!({
        "screen": name, "app": g.app, "full": g.full, "pid": g.pid, "fps": recent.len(),
        "frameMs": (avg * 10.0).round() / 10.0, "worstMs": (worst * 10.0).round() / 10.0,
        "seq": g.seq, "gaps": all,
    })
}

/// Each screen's watched window (game_row), as JSON.
pub fn game_report() -> String {
    let now = Instant::now();
    let mut rows = Vec::new();
    if let Ok(all) = GAMES.lock() {
        if let Some(all) = all.as_ref() {
            let mut names: Vec<&String> = all.keys().collect();
            names.sort();
            for name in names {
                let g = &all[name];
                if g.surface.is_none() {
                    continue;
                }
                rows.push(game_row(name, g, now));
            }
        }
    }
    serde_json::Value::Array(rows).to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_report_carries_every_gap_and_the_count() {
        let mut g = Game { app: "Hollow Fjord".into(), full: true, pid: 4242, ..Default::default() };
        let start = Instant::now() - Duration::from_millis(2500);
        // 16 ms frames, one 50 ms hitch
        let mut t = start;
        for i in 0..100 {
            t += Duration::from_millis(if i == 60 { 50 } else { 16 });
            add_frame(&mut g, t);
        }
        let row = game_row("DP-1", &g, t);
        assert_eq!(row["seq"], 100);
        assert_eq!(row["pid"], 4242);
        let gaps: Vec<f64> = row["gaps"].as_array().unwrap().iter().map(|v| v.as_f64().unwrap()).collect();
        assert_eq!(gaps.len(), 99);
        assert_eq!(gaps.iter().filter(|g| (**g - 50.0).abs() < 0.01).count(), 1);
        assert!(gaps.iter().all(|g| (*g - 16.0).abs() < 0.01 || (*g - 50.0).abs() < 0.01));
    }

    #[test]
    fn frames_older_than_three_seconds_go() {
        let mut g = Game::default();
        let start = Instant::now();
        for i in 0..400 {
            add_frame(&mut g, start + Duration::from_millis(i * 10));
        }
        // 4 s of frames at 100 a second: the first second is gone, the count isn't
        assert!(g.frames.len() <= 302 && g.frames.len() >= 299, "{}", g.frames.len());
        assert_eq!(g.seq, 400);
    }
}
