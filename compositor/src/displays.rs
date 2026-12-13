//! Screens: what Settings › Displays shows and changes (resolution, refresh rate, size of things, rotation, where
//! each screen sits), kept per screen in ~/.config/huginn/displays.json and put back when the screen is plugged in
//! again; and night light, a warmer picture through each screen's gamma.
//!
//! On the bus the list is in kscreen-doctor's JSON (`-j`), and a change is one of its arguments without
//! "output.NAME." ("mode.ID", "scale.1.5", "rotation.left", "position.X,Y", "priority.1"), so Settings speaks to
//! KWin and to Huginn's compositor the same way.

use std::path::PathBuf;

use serde_json::{Value, json};
use smithay::{
    output::{Mode, Output, Scale},
    utils::Transform,
};

use crate::state::{Backend, HuginnState};

/// Settings › Displays, "Sharp older apps": X11 apps draw at the screens' scale (Xft.dpi) instead of being stretched.
pub static SHARP_X11: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(true);

const ROTATIONS: [(Transform, u32, &str); 4] = [
    (Transform::Normal, 1, "normal"),
    (Transform::_90, 2, "left"),
    (Transform::_180, 4, "inverted"),
    (Transform::_270, 8, "right"),
];

fn file() -> Option<PathBuf> {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".config")))?;
    Some(base.join("huginn").join("displays.json"))
}

fn load() -> Value {
    file()
        .and_then(|f| std::fs::read_to_string(f).ok())
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_else(|| json!({}))
}

/// Which screen this is, wherever it's plugged in: its make, model and serial number (else its connector).
/// A screen showing the same as another (Settings › Displays › Show): the other's key (make, model, serial).
pub struct MirrorOf(pub std::cell::RefCell<Option<String>>);

/// The key of the screen this one shows the same as, if it does.
pub fn mirror_of(output: &Output) -> Option<String> {
    output.user_data().get::<MirrorOf>().and_then(|m| m.0.borrow().clone())
}

fn set_mirror_of(output: &Output, source: Option<String>) {
    output.user_data().insert_if_missing(|| MirrorOf(std::cell::RefCell::new(None)));
    *output.user_data().get::<MirrorOf>().unwrap().0.borrow_mut() = source;
}

pub fn key(output: &Output) -> String {
    let p = output.physical_properties();
    if p.serial_number == "Unknown" && p.model == "Unknown" {
        output.name()
    } else if p.serial_number == "Unknown" || p.serial_number.is_empty() {
        // (no serial, common on cheap panels, TVs and projectors: two of the same model would share one entry, their
        // places and modes crossing over; the connector tells them apart)
        format!("{} {} @{}", p.make, p.model, output.name())
    } else {
        format!("{} {} {}", p.make, p.model, p.serial_number)
    }
}

/// The key this screen was saved under before a missing serial added the connector (read once, for settings saved
/// then).
fn legacy_key(output: &Output) -> String {
    let p = output.physical_properties();
    format!("{} {} {}", p.make, p.model, p.serial_number)
}

/// HDR on a screen: SDR white's brightness in nits while it's on (look.rs: ColourPass), and the pass's id.
pub struct Hdr {
    pub sdr: std::cell::Cell<Option<f64>>,
    pub id: smithay::backend::renderer::element::Id,
}

pub fn hdr_of(output: &Output) -> &Hdr {
    output.user_data().insert_if_missing(|| Hdr { sdr: std::cell::Cell::new(None), id: smithay::backend::renderer::element::Id::new() });
    output.user_data().get::<Hdr>().unwrap()
}

/// SDR white in nits while HDR is on, else None.
pub fn hdr_sdr(output: &Output) -> Option<f64> {
    hdr_of(output).sdr.get()
}

/// A screen's colour profile (Settings › Displays › Colour): none (the screen's own colours, as it always was), the
/// primaries in its EDID ("edid"), or an ICC profile ("file:" and its path). With one, the display pass (look.rs)
/// turns every window's colours into the screen's and its hardware curve gets the profile's response and
/// calibration (udev.rs). Kept per screen in displays.json ("colourProfile").
pub struct Colour {
    pub profile: std::cell::RefCell<Option<std::rc::Rc<crate::icc::DisplayProfile>>>,
    /// the screen's EDID, as the backend read it (for "From the display")
    pub edid: std::cell::RefCell<Option<Vec<u8>>>,
    /// changes with the profile: the id of the image description apps are told about (color.rs)
    pub generation: std::cell::Cell<u32>,
}

pub fn colour_of(output: &Output) -> &Colour {
    output.user_data().insert_if_missing(|| Colour {
        profile: std::cell::RefCell::new(None),
        edid: std::cell::RefCell::new(None),
        generation: std::cell::Cell::new(0),
    });
    output.user_data().get::<Colour>().unwrap()
}

/// The screen's colour profile, if it has one (none on an HDR screen: its signal is BT.2020 and PQ).
/// A screen's colour profile carried out by the display hardware (degamma, colour matrix, gamma: udev.rs decides
/// and sets it) instead of the colour pass. While it is, the pass leaves the whole screen alone, so a game can go
/// straight to the screen with no extra pass. `capable`: what the screen's CRTC offers, looked at once.
#[derive(Default)]
pub struct HwColour {
    pub on: std::cell::Cell<bool>,
    pub wanted_since: std::cell::Cell<Option<std::time::Instant>>,
    pub capable: std::cell::Cell<Option<bool>>,
}

pub fn hw_state(output: &Output) -> &HwColour {
    output.user_data().insert_if_missing(HwColour::default);
    output.user_data().get::<HwColour>().expect("just inserted")
}

pub fn hw_colour(output: &Output) -> bool {
    output.user_data().get::<HwColour>().is_some_and(|h| h.on.get())
}

pub fn profile(output: &Output) -> Option<std::rc::Rc<crate::icc::DisplayProfile>> {
    if hdr_sdr(output).is_some() {
        return None;
    }
    colour_of(output).profile.borrow().clone()
}

/// Which profiles a screen can be given, for Settings: (source, name).
fn profile_for(output: &Output, source: &str) -> Result<Option<crate::icc::DisplayProfile>, String> {
    match source {
        "" | "none" => Ok(None),
        "edid" => {
            let edid = colour_of(output).edid.borrow().clone();
            edid.as_deref()
                .and_then(crate::icc::DisplayProfile::from_edid)
                .map(Some)
                .ok_or_else(|| "This screen doesn't say what its colours are, so it needs a profile from a file (or a calibration).".into())
        }
        _ => {
            let path = source.strip_prefix("file:").ok_or("That isn't a colour profile.")?;
            let data = std::fs::read(path).map_err(|_| "That colour profile can't be read.".to_string())?;
            if data.len() > 8 << 20 {
                return Err("That file is too big to be a screen's colour profile.".into());
            }
            crate::icc::DisplayProfile::from_icc(&data, source).map(Some)
        }
    }
}

/// Give a screen a colour profile (or none) now; the backend redoes its curves afterwards.
pub fn set_profile(output: &Output, source: &str) -> Result<(), String> {
    let p = profile_for(output, source)?;
    let c = colour_of(output);
    *c.profile.borrow_mut() = p.map(std::rc::Rc::new);
    c.generation.set(c.generation.get().wrapping_add(1));
    Ok(())
}

/// While someone judges colour (Easel's Curves, its proofing, Clips' grading: they say so over the bus, again every
/// half a minute or so), night light can step aside. Who's judging, and until when.
static JUDGES: std::sync::Mutex<Vec<(String, std::time::Instant)>> = std::sync::Mutex::new(Vec::new());
/// Settings › Displays › "Pause night light while judging colour"
pub static PAUSE_NIGHT_WHILE_JUDGING: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(true);
/// How long an app's word lasts unless it says it again (an app that quits or hangs lets go by itself)
pub const JUDGING_LASTS: std::time::Duration = std::time::Duration::from_secs(75);

/// `who` (its bus name) is judging colour, or has stopped.
pub fn set_judging(who: &str, on: bool) {
    let mut j = JUDGES.lock().unwrap();
    j.retain(|(w, _)| w != who);
    if on {
        j.push((who.to_string(), std::time::Instant::now() + JUDGING_LASTS));
    }
}

pub fn judging() -> bool {
    let now = std::time::Instant::now();
    let mut j = JUDGES.lock().unwrap();
    j.retain(|(_, until)| *until > now);
    !j.is_empty()
}

/// Night light is held off: someone is judging colour and Settings says to.
pub fn night_paused() -> bool {
    PAUSE_NIGHT_WHILE_JUDGING.load(std::sync::atomic::Ordering::Relaxed) && judging()
}

/// The setting, as it was saved.
pub fn load_colour_settings() {
    let pause = load().get("_colour").and_then(|c| c.get("pauseNightLight")).and_then(|v| v.as_bool()).unwrap_or(true);
    PAUSE_NIGHT_WHILE_JUDGING.store(pause, std::sync::atomic::Ordering::Relaxed);
}

/// The main screen (the top bar and dock's), by its connector name, if one was chosen.
pub fn main_name() -> Option<String> {
    load().get("_main").and_then(|v| v.as_str()).map(String::from)
}

/// What was saved for this screen, if anything.
pub fn saved(output: &Output) -> Option<Value> {
    let all = load();
    all.get(key(output)).or_else(|| all.get(legacy_key(output))).cloned()
}

/// The saved resolution and refresh rate (mHz), for the backend to pick a mode with.
pub fn saved_mode(output: &Output) -> Option<(i32, i32, i32)> {
    let s = saved(output)?;
    let n = |k: &str| s.get(k).and_then(|v| v.as_i64()).map(|v| v as i32);
    Some((n("w")?, n("h")?, n("mhz").unwrap_or(0)))
}

/// The mode of `modes` closest to `(w, h, mhz)`: the same size, the nearest refresh rate.
pub fn pick(modes: &[Mode], (w, h, mhz): (i32, i32, i32)) -> Option<Mode> {
    modes
        .iter()
        .filter(|m| m.size.w == w && m.size.h == h)
        .min_by_key(|m| (m.refresh - mhz).abs())
        .copied()
}

/// A first guess at the size of things on a screen nobody has set up yet: from how many pixels it has to the inch
/// (a desktop screen is seen from further away than a laptop's), in quarter steps, much as Windows suggests:
/// a 27" 4K screen gets 150 %, a 27" 1440p one 100 %, a 14" laptop with 2880 pixels across 250 %.
/// None when the screen's size is missing or only gives its shape (projectors, many TVs).
pub fn auto_scale(output: &Output) -> Option<f64> {
    let mode = output.current_mode()?;
    let size = output.physical_properties().size;
    let (w_mm, h_mm) = (size.w as f64, size.h as f64);
    if !(100.0..=2000.0).contains(&w_mm) || !(60.0..=1200.0).contains(&h_mm) || mode.size.h <= 0 {
        return None;
    }
    let shape_px = mode.size.w as f64 / mode.size.h as f64;
    if (shape_px / (w_mm / h_mm) - 1.0).abs() > 0.15 {
        return None;
    }
    let dpi = mode.size.w as f64 / (w_mm / 25.4);
    let inches = w_mm.hypot(h_mm) / 25.4;
    let s = (dpi / if inches >= 20.0 { 110.0 } else { 96.0 } * 4.0).round() / 4.0;
    Some(if s < 1.2 { 1.0 } else { s.min(3.0) })
}

fn remember(output: &Output) {
    let mut all = load();
    let mode = output.current_mode();
    let loc = output.current_location();
    let rot = ROTATIONS.iter().find(|r| r.0 == output.current_transform()).map_or("normal", |r| r.2);
    let was = all.get(key(output)).or_else(|| all.get(legacy_key(output))).cloned().unwrap_or(Value::Null);
    let mirrored = mirror_of(output).is_some();
    all[key(output)] = json!({
        "w": mode.map(|m| m.size.w), "h": mode.map(|m| m.size.h), "mhz": mode.map(|m| m.refresh),
        "scale": if mirrored { was.get("scale").cloned().unwrap_or(json!(1.0)) } else { json!(output.current_scale().fractional_scale()) },
        "rotation": rot,
        "x": if mirrored { was.get("x").cloned().unwrap_or(json!(0)) } else { json!(loc.x) },
        "y": if mirrored { was.get("y").cloned().unwrap_or(json!(0)) } else { json!(loc.y) },
        "hdr": hdr_sdr(output).is_some(), "sdr": hdr_sdr(output).unwrap_or(203.0),
    });
    for kept in ["mirror", "colourProfile"] {
        if let Some(m) = was.get(kept) {
            all[key(output)][kept] = m.clone();
        }
    }
    save(&all);
}

fn save(all: &Value) {
    let Some(path) = file() else { return };
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let _ = std::fs::write(path, serde_json::to_string_pretty(all).unwrap_or_default());
}

/// Night light: how much of red, green and blue a colour temperature leaves (6500 K: all of them).
pub fn warmth(kelvin: u32) -> [f64; 3] {
    let at = |t: f64| -> [f64; 3] {
        let t = t / 100.0;
        let g = (0.390_081_578_769 * t.ln() - 0.631_841_443_788).clamp(0.0, 1.0);
        let b = if t <= 19.0 { 0.0 } else { (0.543_206_789_110 * (t - 10.0).ln() - 1.196_254_089_14).clamp(0.0, 1.0) };
        [1.0, g, b]
    };
    let (w, white) = (at(kelvin.clamp(1000, 6500) as f64), at(6500.0));
    [1.0, (w[1] / white[1]).min(1.0), (w[2] / white[2]).min(1.0)]
}

impl<B: Backend + 'static> HuginnState<B> {
    /// XWayland's scale: the largest of the screens' (HUGINN_XWAYLAND_SCALE overrides; 1 with sharp X11 apps off).
    /// X11 apps then draw at the screens' real resolution, told to make things bigger through Xft.dpi, and Smithay
    /// turns their sizes and places into the desktop's. Apps read Xft.dpi when they open.
    pub fn xwayland_rescale(&mut self) {
        #[cfg(feature = "xwayland")]
        {
            use smithay::wayland::compositor::CompositorHandler;
            let Some(client) = self.xwayland_client.clone() else { return };
            let scale = std::env::var("HUGINN_XWAYLAND_SCALE").ok().and_then(|s| s.parse::<f64>().ok()).unwrap_or_else(|| {
                if SHARP_X11.load(std::sync::atomic::Ordering::Relaxed) {
                    self.space.outputs().map(|o| o.current_scale().fractional_scale()).fold(1.0, f64::max)
                } else {
                    1.0
                }
            });
            let state = self.client_compositor_state(&client);
            if (state.client_scale() - scale).abs() < 0.001 {
                return;
            }
            state.set_client_scale(scale);
            // the screens again, at the new scale, for XWayland
            for o in self.space.outputs() {
                o.change_current_state(o.current_mode(), None, None, None);
            }
            if let Some(n) = self.xdisplay {
                let resources = format!("Xft.dpi: {}\nXcursor.size: {}\n", (96.0 * scale).round(), (24.0 * scale).round());
                if let Ok(mut child) = std::process::Command::new("xrdb")
                    .args(["-merge", "-"])
                    .env("DISPLAY", format!(":{n}"))
                    .stdin(std::process::Stdio::piped())
                    .stdout(std::process::Stdio::null())
                    .stderr(std::process::Stdio::null())
                    .spawn()
                {
                    use std::io::Write;
                    if let Some(mut stdin) = child.stdin.take() {
                        let _ = stdin.write_all(resources.as_bytes());
                    }
                    std::thread::spawn(move || {
                        let _ = child.wait();
                    });
                }
            }
        }
    }

    /// A screen just plugged in: put back its saved rotation, size of things and place.
    pub fn restore_display(&mut self, output: &Output) {
        let Some(s) = saved(output) else {
            *colour_of(output).edid.borrow_mut() = self.backend_data.edid(output);
            // never set up here: a size of things to suit how sharp it is
            if let Some(scale) = auto_scale(output).filter(|s| (s - 1.0).abs() > 0.01) {
                tracing::info!(name = output.name(), scale, "size of things, from the screen's size");
                output.change_current_state(None, None, Some(Scale::Fractional(scale)), None);
                self.xwayland_rescale();
            }
            return;
        };
        let transform = s
            .get("rotation")
            .and_then(|r| r.as_str())
            .and_then(|r| ROTATIONS.iter().find(|x| x.2 == r))
            .map(|x| x.0);
        let scale = s.get("scale").and_then(|v| v.as_f64()).filter(|v| (0.5..=4.0).contains(v));
        let loc = match (s.get("x").and_then(|v| v.as_i64()), s.get("y").and_then(|v| v.as_i64())) {
            (Some(x), Some(y)) => Some((x as i32, y as i32).into()),
            _ => None,
        };
        output.change_current_state(None, transform, scale.map(Scale::Fractional), loc);
        if let Some(loc) = loc {
            self.space.map_output(output, loc);
        }
        if let Some(src) = s.get("mirror").and_then(|v| v.as_str()) {
            set_mirror_of(output, Some(src.to_string()));
            self.update_mirrors();
        }
        self.xwayland_rescale();
        if s.get("hdr").and_then(|v| v.as_bool()) == Some(true) && self.backend_data.hdr_capable(output) {
            let sdr = s.get("sdr").and_then(|v| v.as_f64()).unwrap_or(203.0).clamp(80.0, 500.0);
            if self.backend_data.set_hdr(output, true).is_ok() {
                hdr_of(output).sdr.set(Some(sdr));
            }
        }
        self.restore_colour(output, &s);
    }

    /// The screen's colour profile, as it was saved (its EDID read first, for "From the display").
    fn restore_colour(&mut self, output: &Output, s: &Value) {
        *colour_of(output).edid.borrow_mut() = self.backend_data.edid(output);
        if let Some(src) = s.get("colourProfile").and_then(|v| v.as_str()) {
            if let Err(why) = set_profile(output, src) {
                tracing::warn!(name = output.name(), why, "the screen's colour profile couldn't be used");
            }
            self.backend_data.refresh_colour();
            crate::color::screen_changed(output);
        }
    }

    /// The screens, as `kscreen-doctor -j` lists them (those turned off too).
    pub fn displays_json(&self) -> String {
        let main = main_name().filter(|m| self.space.outputs().any(|o| &o.name() == m));
        let outputs: Vec<Value> = self
            .space
            .outputs()
            .map(|o| (o, true))
            .chain(self.huginn.off_outputs.iter().map(|o| (o, false)))
            .enumerate()
            .map(|(i, (o, on))| {
                let current = o.current_mode();
                let mut modes = o.modes();
                if let Some(c) = current {
                    if !modes.contains(&c) {
                        modes.push(c);
                    }
                }
                let id = |m: &Mode| format!("{}x{}@{}", m.size.w, m.size.h, m.refresh);
                let loc = o.current_location();
                let p = o.physical_properties();
                json!({
                    "id": i + 1, "name": o.name(), "connected": true, "enabled": on,
                    "make": if p.make == "Unknown" { "" } else { p.make.as_str() }, "model": if p.model == "Unknown" { "" } else { p.model.as_str() },
                    "sizeMM": {"width": p.size.w, "height": p.size.h},
                    "key": key(o),
                    "mirror": mirror_of(o).and_then(|k| self.space.outputs().find(|x| key(x) == k || x.name() == k).map(|x| x.name())).unwrap_or_default(),
                    "priority": if main.as_ref().map_or(i == 0, |m| *m == o.name()) { 1 } else { 2 },
                    "modes": modes.iter().map(|m| json!({"id": id(m), "size": {"width": m.size.w, "height": m.size.h},
                                                          "refreshRate": m.refresh as f64 / 1000.0})).collect::<Vec<_>>(),
                    "currentModeId": current.map(|m| id(&m)).unwrap_or_default(),
                    "scale": o.current_scale().fractional_scale(),
                    "rotation": ROTATIONS.iter().find(|r| r.0 == o.current_transform()).map_or(1, |r| r.1),
                    "pos": {"x": loc.x, "y": loc.y},
                    "hdr": hdr_sdr(o).is_some(), "sdr-brightness": hdr_sdr(o).unwrap_or(203.0).round() as i64,
                    "hdrCapable": self.backend_data.hdr_capable(o),
                    "colour": self.colour_json(o),
                })
            })
            .collect();
        json!({ "outputs": outputs }).to_string()
    }

    /// A screen's colour, for Settings › Displays: its profile (source, name), its colours as xy, whether they're
    /// wider than sRGB, whether its EDID gives them, whether its hardware curve can carry a profile, its link's
    /// bits a channel, and the judging setting.
    fn colour_json(&self, o: &Output) -> Value {
        let c = colour_of(o);
        let p = c.profile.borrow().clone();
        let edid = c.edid.borrow().as_deref().and_then(crate::icc::DisplayProfile::from_edid);
        let gamut = |p: &crate::icc::DisplayProfile| {
            let x = p.primaries();
            json!({"r": x.r, "g": x.g, "b": x.b, "w": x.w, "wide": p.wide(),
                   "ofSrgb": (x.area() / crate::icc::Primaries::SRGB.area() * 100.0).round()})
        };
        json!({
            "profile": p.as_ref().map(|p| p.source.clone()).unwrap_or_default(),
            "name": p.as_ref().map(|p| p.name.clone()).unwrap_or_default(),
            "calibrated": p.as_ref().is_some_and(|p| p.vcgt.is_some()),
            "gamut": p.as_deref().map(gamut).or_else(|| edid.as_ref().map(gamut)),
            "edid": edid.is_some(),
            "hardware": self.backend_data.colour_hardware(o),
            "bits": self.backend_data.bits(o),
            "pauseNightLight": PAUSE_NIGHT_WHILE_JUDGING.load(std::sync::atomic::Ordering::Relaxed),
            "judging": judging(),
        })
    }

    /// One change to one screen: "" when done, else why not.
    pub fn configure_display(&mut self, name: &str, change: &str) -> String {
        // windows stay on their screens through it (wm.rs)
        self.screens_changing();
        let why = self.configure_display_now(name, change);
        self.screens_changed();
        why
    }

    fn configure_display_now(&mut self, name: &str, change: &str) -> String {
        let (what, value) = change.split_once('.').unwrap_or((change, ""));
        if what == "enable" {
            let Some(i) = self.huginn.off_outputs.iter().position(|o| o.name() == name) else { return String::new() };
            let output = self.huginn.off_outputs.remove(i);
            self.space.map_output(&output, output.current_location());
            self.backend_data.reset_buffers(&output);
            crate::shell::fixup_positions(&mut self.space, self.pointer.current_location());
            self.update_mirrors();
            return String::new();
        }
        let Some(output) = self.space.outputs().find(|o| o.name() == name).cloned() else {
            return format!("There's no screen called {name}, or it's off.");
        };
        match what {
            "mode" => {
                let mut bits = value.split(['x', '@']).map(|b| b.parse::<i32>().unwrap_or(0));
                let want = (bits.next().unwrap_or(0), bits.next().unwrap_or(0), bits.next().unwrap_or(0));
                let Some(mode) = pick(&output.modes(), want) else {
                    return "That screen can't show that resolution.".into();
                };
                if let Err(why) = self.backend_data.set_mode(&output, mode) {
                    return why;
                }
                output.change_current_state(Some(mode), None, None, None);
            }
            "scale" => match value.parse::<f64>() {
                Ok(scale) if (0.5..=4.0).contains(&scale) => {
                    output.change_current_state(None, None, Some(Scale::Fractional(scale)), None)
                }
                _ => return "That size isn't one a screen can have.".into(),
            },
            // in a window (winit) the picture is already turned over for OpenGL; turning it is for real screens
            "rotation" if output.current_transform() == Transform::Flipped180 => {
                return "Turning the picture needs a real screen.".into();
            }
            "rotation" => match ROTATIONS.iter().find(|r| r.2 == value) {
                Some(r) => output.change_current_state(None, Some(r.0), None, None),
                None => return "That isn't a way a screen can turn.".into(),
            },
            "position" => {
                let mut bits = value.split(',').map(|b| b.parse::<i32>().unwrap_or(0));
                let loc = (bits.next().unwrap_or(0).max(0), bits.next().unwrap_or(0).max(0)).into();
                output.change_current_state(None, None, None, Some(loc));
                self.space.map_output(&output, loc);
            }
            // the main screen: where the top bar and dock are (the shell reads it from displays.json)
            "priority" => {
                let mut all = load();
                all["_main"] = json!(name);
                save(&all);
                return String::new();
            }
            // HDR (kscreen-doctor's "hdr.enable", "hdr.disable", "sdr-brightness.N")
            "hdr" => {
                let on = value == "enable";
                if on && !self.backend_data.hdr_capable(&output) {
                    return "This screen (or its connection) can't show HDR.".into();
                }
                if let Err(why) = self.backend_data.set_hdr(&output, on) {
                    return why;
                }
                let sdr = saved(&output).and_then(|s| s.get("sdr").and_then(|v| v.as_f64())).unwrap_or(203.0);
                hdr_of(&output).sdr.set(on.then_some(sdr));
                self.backend_data.refresh_colour();
                self.backend_data.reset_buffers(&output);
                crate::color::screen_changed(&output);
            }
            "sdr-brightness" => match value.parse::<f64>() {
                Ok(nits) if (80.0..=500.0).contains(&nits) => {
                    if hdr_sdr(&output).is_some() {
                        hdr_of(&output).sdr.set(Some(nits));
                        crate::color::screen_changed(&output);
                    }
                    let mut all = load();
                    all[key(&output)]["sdr"] = json!(nits);
                    save(&all);
                    self.backend_data.reset_buffers(&output);
                    return String::new();
                }
                _ => return "That isn't a brightness for SDR white.".into(),
            },
            // the screen's colour profile: "colour-profile.none", ".edid", ".file:/path/to/profile.icc"
            "colour-profile" => {
                if hdr_sdr(&output).is_some() && value != "none" {
                    return "While HDR is on the screen takes BT.2020 colours itself; turn HDR off to use a colour profile.".into();
                }
                if colour_of(&output).edid.borrow().is_none() {
                    *colour_of(&output).edid.borrow_mut() = self.backend_data.edid(&output);
                }
                if let Err(why) = set_profile(&output, value) {
                    return why;
                }
                let mut all = load();
                if !all.get(key(&output)).is_some_and(|v| v.is_object()) {
                    all[key(&output)] = json!({});
                }
                match value {
                    "" | "none" => {
                        if let Some(entry) = all.get_mut(key(&output)).and_then(|v| v.as_object_mut()) {
                            entry.remove("colourProfile");
                        }
                    }
                    v => all[key(&output)]["colourProfile"] = json!(v),
                }
                save(&all);
                self.backend_data.refresh_colour();
                self.backend_data.reset_buffers(&output);
                crate::color::screen_changed(&output);
                return String::new();
            }
            // for every screen: night light steps aside while colour is judged ("judging-pause.on" / ".off")
            "judging-pause" => {
                let on = value == "on";
                PAUSE_NIGHT_WHILE_JUDGING.store(on, std::sync::atomic::Ordering::Relaxed);
                let mut all = load();
                all["_colour"]["pauseNightLight"] = json!(on);
                save(&all);
                self.backend_data.refresh_colour();
                return String::new();
            }
            // show the same as another screen ("mirror.NAME"), or its own desktop again ("mirror.")
            "mirror" => {
                if value.is_empty() {
                    if mirror_of(&output).is_none() {
                        return String::new();
                    }
                    set_mirror_of(&output, None);
                    let mut all = load();
                    if let Some(entry) = all.get_mut(key(&output)).and_then(|v| v.as_object_mut()) {
                        entry.remove("mirror");
                    }
                    save(&all);
                    // back at its own size of things, to the right of the others
                    let scale = saved(&output).and_then(|s| s.get("scale").and_then(|v| v.as_f64())).or_else(|| auto_scale(&output)).unwrap_or(1.0);
                    let right = self
                        .space
                        .outputs()
                        .filter(|o| **o != output && mirror_of(o).is_none())
                        .filter_map(|o| self.space.output_geometry(o))
                        .map(|g| g.loc.x + g.size.w)
                        .max()
                        .unwrap_or(0);
                    output.change_current_state(None, None, Some(Scale::Fractional(scale)), Some((right, 0).into()));
                    self.space.map_output(&output, (right, 0));
                    smithay::desktop::layer_map_for_output(&output).arrange();
                } else {
                    let Some(src) = self.space.outputs().find(|o| o.name() == value).cloned() else {
                        return format!("There's no screen called {value} to show.");
                    };
                    if src == output {
                        return "A screen can't show itself.".into();
                    }
                    if mirror_of(&src).is_some() {
                        return "That screen is showing another one itself.".into();
                    }
                    set_mirror_of(&output, Some(key(&src)));
                    let mut all = load();
                    if !all.get(key(&output)).is_some_and(|v| v.is_object()) {
                        all[key(&output)] = json!({});
                    }
                    all[key(&output)]["mirror"] = json!(key(&src));
                    save(&all);
                    self.update_mirrors();
                }
                self.xwayland_rescale();
                self.backend_data.reset_buffers(&output);
                self.refit_windows();
                return String::new();
            }
            "disable" => {
                if self.space.outputs().count() <= 1 {
                    return "That's the only screen that's on, so it stays on.".into();
                }
                self.space.unmap_output(&output);
                self.huginn.off_outputs.push(output);
                crate::shell::fixup_positions(&mut self.space, self.pointer.current_location());
                self.refit_windows();
                return String::new();
            }
            _ => return format!("Not something a screen can do: {change}."),
        }
        remember(&output);
        self.xwayland_rescale();
        self.backend_data.reset_buffers(&output);
        crate::shell::fixup_positions(&mut self.space, self.pointer.current_location());
        self.update_mirrors();
        self.refit_windows();
        String::new()
    }

    /// Screens showing the same as another: over it on the desktop, sized so all of it fits on them (the screens'
    /// shapes differing, a strip of the desktop beside it shows too).
    pub fn update_mirrors(&mut self) {
        let outs: Vec<Output> = self.space.outputs().cloned().collect();
        for o in &outs {
            let Some(src) = mirror_of(o) else {
                continue;
            };
            let Some(s) = outs.iter().find(|x| *x != o && (key(x) == src || x.name() == src)) else {
                continue;
            };
            let (Some(sg), Some(mode)) = (self.space.output_geometry(s), o.current_mode()) else {
                continue;
            };
            let size = o.current_transform().transform_size(mode.size);
            let scale = (size.w as f64 / sg.size.w.max(1) as f64).min(size.h as f64 / sg.size.h.max(1) as f64).clamp(0.25, 4.0);
            o.change_current_state(None, None, Some(Scale::Fractional(scale)), Some(sg.loc));
            self.space.map_output(o, sg.loc);
            smithay::desktop::layer_map_for_output(o).arrange();
            tracing::info!(screen = o.name(), shows = s.name(), scale, "Showing the same as another screen");
        }
    }
}

impl<B: Backend + 'static> HuginnState<B> {
    /// After a screen changed size: maximised windows fill it again.
    pub fn refit_windows(&mut self) {
        use smithay::{reexports::wayland_protocols::xdg::shell::server::xdg_toplevel, wayland::shell::xdg::XdgShellHandler};
        let windows: Vec<_> = self.space.elements().cloned().collect();
        for w in windows {
            if let Some(t) = w.0.toplevel() {
                let maxed = t.with_pending_state(|s| s.states.contains(xdg_toplevel::State::Maximized));
                if maxed {
                    self.maximize_request(t.clone());
                }
            } else if let Some(x) = w.0.x11_surface() {
                if x.is_maximized() {
                    let x = x.clone();
                    self.maximize_request_x11(&x);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::output::{PhysicalProperties, Subpixel};

    fn screen(name: &str, serial: &str) -> Output {
        Output::new(
            name.into(),
            PhysicalProperties { size: (600, 340).into(), subpixel: Subpixel::Unknown, make: "Acme".into(), model: "View 27".into(), serial_number: serial.into() },
        )
    }

    #[test]
    fn two_of_one_model_without_serials_are_told_apart() {
        let (a, b) = (screen("DP-1", "Unknown"), screen("DP-2", "Unknown"));
        assert_ne!(key(&a), key(&b));
        assert_eq!(legacy_key(&a), legacy_key(&b)); // (what they were saved under before: read once)
        assert_eq!(key(&screen("DP-1", "SN123")), key(&screen("DP-2", "SN123"))); // a serial is the screen's own
    }
}
