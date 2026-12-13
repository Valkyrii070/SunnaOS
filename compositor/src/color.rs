//! Colour from apps (wp-color-management-v1), and what each screen is turned into.
//!
//! Apps say what their surfaces' pictures are made of: colours (sRGB/BT.709, Display P3, DCI-P3, Adobe RGB, BT.2020,
//! BT.601's PAL and NTSC, PAL-M, generic film, CIE XYZ, or their own primaries), a curve (sRGB's, gamma 2.2 or 2.8 or
//! any power, BT.1886 (2.4, video's reference monitors), linear, PQ (HDR10), HLG (broadcast HDR), SMPTE ST 428
//! (cinema's XYZ)), brightness and mastering metadata, or an ICC profile; and how to fit them into a screen that
//! can't show all of it (the rendering intent: perceptual keeps the hue and gives up saturation, relative
//! colorimetric clips, absolute keeps the source's white).
//!
//! What a screen is sent, frame by frame (look.rs: ConvertElement, over what's been drawn):
//! - an HDR screen: everything in BT.2020 and PQ (sRGB windows at the SDR white Settings sets); apps' PQ BT.2020
//!   pictures with nothing over them go out as they are; others (HLG, P3, …) are converted.
//! - a screen with a colour profile (displays.rs, icc.rs): every window turned from its colours into the screen's
//!   (sRGB is then shown right on a wide-gamut screen, and wide colour shows in full), the screen's response and
//!   calibration in its hardware curve.
//! - any other screen: pictures that aren't sRGB turned into sRGB (HDR tone-mapped to the screen's white).
//!
//! Everything converted is dithered by a fraction of a step, so smooth gradients don't band on an 8-bit link.

use std::sync::{
    Mutex,
    atomic::{AtomicU32, Ordering},
};

use smithay::{
    output::Output,
    reexports::{
        wayland_protocols::wp::color_management::v1::server::{
            wp_color_management_output_v1::{self, WpColorManagementOutputV1},
            wp_color_management_surface_feedback_v1::{self, WpColorManagementSurfaceFeedbackV1},
            wp_color_management_surface_v1::{self, WpColorManagementSurfaceV1},
            wp_color_manager_v1::{self, Feature, Primaries as Named, RenderIntent, TransferFunction, WpColorManagerV1},
            wp_image_description_creator_icc_v1::{self, WpImageDescriptionCreatorIccV1},
            wp_image_description_creator_params_v1::{self, WpImageDescriptionCreatorParamsV1},
            wp_image_description_info_v1::WpImageDescriptionInfoV1,
            wp_image_description_v1::{self, Cause, WpImageDescriptionV1},
        },
        wayland_server::{
            Client, DataInit, DisplayHandle, New, Resource, Weak, WEnum,
            backend::ClientId,
            protocol::{wl_output::WlOutput, wl_surface::WlSurface},
        },
    },
    utils::{Physical, Rectangle},
    wayland::{Dispatch2, GlobalDispatch2, compositor::with_states},
};

use crate::icc::{self, Primaries};
use crate::state::{Backend, HuginnState};

/// How a picture's numbers become light.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Tf {
    /// sRGB's piecewise curve
    Srgb,
    /// a plain power: gamma 2.2, 2.8, or an app's own
    Power(f32),
    /// BT.1886: video's reference monitor (2.4, black at zero)
    Bt1886,
    Linear,
    /// SMPTE ST 2084 (HDR10, Dolby Vision's base): absolute, up to 10 000 nits
    Pq,
    /// ARIB STD-B67 / BT.2100 HLG: relative, broadcast HDR
    Hlg,
    /// SMPTE ST 428-1: cinema's XYZ (2.6, white at 48 nits)
    St428,
    /// scRGB (Windows' HDR, as games under Proton ask for it): linear light in sRGB's colours with 1.0 at 80 cd/m²,
    /// past 1.0 for highlights and below 0 for colours outside sRGB. The buffer holds half floats; it's drawn as
    /// HDR10 (look.rs: SCRGB), so from then on it is HDR10 (`as_drawn`).
    ExtLinear,
}

/// How to fit colours a screen can't show.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Intent {
    /// keep the hue, give up saturation
    Perceptual,
    /// white onto the screen's white, the rest clipped
    Relative,
    /// the source's white kept (DCI's greenish projector white stays greenish)
    Absolute,
}

/// What a picture is made of.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Desc {
    pub id: u32,
    pub tf: Tf,
    pub prim: Primaries,
    /// min (0.0001 cd/m²), max, reference white (cd/m²)
    pub lum: (u32, u32, u32),
    /// the brightest the picture actually gets (cd/m²), when the app says (its content light level, or the display
    /// it was mastered on): what's rolled off to fit a screen that isn't in HDR
    pub peak: Option<u32>,
}

impl Desc {
    pub fn is_hdr(&self) -> bool {
        matches!(self.tf, Tf::Pq | Tf::Hlg)
    }
    /// Plain sRGB: nothing to convert on a screen without a profile.
    pub fn plain(&self) -> bool {
        self.tf == Tf::Srgb && self.prim == Primaries::SRGB
    }
    /// What the picture is once drawn: scRGB is drawn as HDR10 (PQ, BT.2020; its 1.0 is 80 cd/m², which an SDR screen
    /// shows as its white), so the colour pass treats it as that (skipped on an HDR screen, rolled off on an SDR one).
    pub fn as_drawn(&self) -> Desc {
        match self.tf {
            Tf::ExtLinear => Desc { tf: Tf::Pq, prim: Primaries::BT2020, lum: (self.lum.0, 10_000, 80), ..*self },
            _ => *self,
        }
    }

    /// scRGB: extended linear with sRGB's colours and 1.0 at 80 cd/m² (the only extended linear accepted).
    pub fn is_scrgb(&self) -> bool {
        self.tf == Tf::ExtLinear && self.prim == Primaries::SRGB && self.lum.2 == 80
    }

    /// PQ with BT.2020's colours: an HDR screen's own signal.
    pub fn hdr10(&self) -> bool {
        self.tf == Tf::Pq && self.prim == Primaries::BT2020
    }
}

static NEXT: AtomicU32 = AtomicU32::new(10_000);

fn fresh(tf: Tf, prim: Primaries, lum: (u32, u32, u32)) -> Desc {
    Desc { id: NEXT.fetch_add(1, Ordering::Relaxed), tf, prim, lum, peak: None }
}

const SDR_LUM: (u32, u32, u32) = (2000, 80, 80);

/// What a screen wants: HDR (PQ, BT.2020, its SDR white) while HDR is on; with a colour profile, its own colours
/// (apps drawing in them are shown without conversion); else sRGB.
pub fn screen_desc(output: &Output) -> Desc {
    if let Some(sdr) = crate::displays::hdr_sdr(output) {
        return Desc { id: 2000 + sdr.round() as u32, tf: Tf::Pq, prim: Primaries::BT2020, lum: (50, 1000, sdr.round() as u32), peak: None };
    }
    match crate::displays::profile(output) {
        Some(p) if p.wide() => Desc {
            id: 3000 + crate::displays::colour_of(output).generation.get() % 1000,
            tf: Tf::Srgb,
            prim: p.primaries(),
            lum: SDR_LUM,
            peak: None,
        },
        _ => Desc { id: 1, tf: Tf::Srgb, prim: Primaries::SRGB, lum: SDR_LUM, peak: None },
    }
}

/// The surface's own description and intent, if it set one.
struct SurfaceDesc(Mutex<Option<(Desc, Intent)>>);

/// Whether this surface's pixels are HDR (PQ or HLG).
pub fn is_hdr(surface: &WlSurface) -> bool {
    desc_of(surface).is_some_and(|d| d.is_hdr())
}

/// Objects to tell when a screen's description changes.
static OUTPUTS: Mutex<Vec<(WpColorManagementOutputV1, WlOutput)>> = Mutex::new(Vec::new());
static FEEDBACK: Mutex<Vec<(WpColorManagementSurfaceFeedbackV1, Weak<WlSurface>)>> = Mutex::new(Vec::new());

fn preferred_for(surface: &WlSurface, fallback: Option<&Output>) -> Option<Desc> {
    let out = with_states(surface, |s| smithay::desktop::utils::surface_primary_scanout_output(surface, s));
    out.as_ref().or(fallback).map(screen_desc)
}

/// HDR was turned on or off on a screen, its SDR white changed, or its colour profile did: apps that asked are told.
pub fn screen_changed(output: &Output) {
    for (obj, wl) in OUTPUTS.lock().unwrap().iter() {
        if obj.is_alive() && Output::from_resource(wl).as_ref() == Some(output) {
            obj.image_description_changed();
        }
    }
    for (obj, surface) in FEEDBACK.lock().unwrap().iter() {
        if let (true, Ok(surface)) = (obj.is_alive(), surface.upgrade()) {
            if let Some(d) = preferred_for(&surface, Some(output)) {
                obj.preferred_changed(d.id);
            }
        }
    }
}

/// The surface's own description, if it set one.
pub fn desc_of(surface: &WlSurface) -> Option<Desc> {
    with_states(surface, |s| s.data_map.get::<SurfaceDesc>().and_then(|d| d.0.lock().unwrap().map(|x| x.0)))
}

/// Whether a surface's picture is scRGB, so its texture is drawn with the SCRGB program (shell/element.rs, look.rs).
pub fn is_scrgb(states: &smithay::wayland::compositor::SurfaceData) -> bool {
    states.data_map.get::<SurfaceDesc>().and_then(|d| *d.0.lock().unwrap()).is_some_and(|(d, _)| d.is_scrgb())
}

/// On a screen: the parts of windows' surfaces (subsurfaces too: a video player's picture often is one) that say
/// what their pictures are (and aren't plain sRGB), with nothing over them, and what each says (physical, the
/// screen's own coordinates).
///
/// `pointer`: where the pointer is, when the pass using these is drawn over it (it's left out, as it's drawn in sRGB).
pub fn described_parts(
    space: &smithay::desktop::Space<crate::shell::WindowElement>,
    output: &Output,
    pointer: Option<smithay::utils::Point<f64, smithay::utils::Logical>>,
) -> Vec<(Rectangle<i32, Physical>, Desc, Intent)> {
    use smithay::{
        backend::renderer::utils::RendererSurfaceStateUserData,
        desktop::{layer_map_for_output, space::SpaceElement},
        utils::{Logical, Point},
        wayland::{compositor::{TraversalAction, with_surface_tree_downward}, shell::wlr_layer::Layer},
    };
    let Some(geo) = space.output_geometry(output) else { return Vec::new() };
    let scale = output.current_scale().fractional_scale();
    let local = |r: Rectangle<i32, Logical>| Rectangle::new(r.loc - geo.loc, r.size).to_physical_precise_round(scale);
    // over everything: the pointer, the bar, the dock, notifications
    let mut over: Vec<Rectangle<i32, Physical>> = pointer
        .map(|p| local(Rectangle::new(p.to_i32_round() - Point::from((8, 8)), (72, 72).into())))
        .into_iter()
        .collect();
    // a window filling the screen is drawn alone, at the screen's corner (render.rs)
    let full = output.user_data().get::<crate::shell::FullscreenSurface>().and_then(|f| f.get());
    if full.is_none() {
        let map = layer_map_for_output(output);
        for layer in map.layers().filter(|l| matches!(l.layer(), Layer::Top | Layer::Overlay)) {
            if let Some(g) = map.layer_geometry(layer) {
                over.push(Rectangle::new(g.loc, g.size).to_physical_precise_round(scale));
            }
        }
    }
    let mut parts = Vec::new();
    let windows: Vec<crate::shell::WindowElement> = match &full {
        Some(w) => vec![w.clone()],
        None => space.elements_for_output(output).cloned().collect(),
    };
    // front to back: each window's parts lose what's in front of them
    for w in windows.iter().rev() {
        let loc = match &full {
            Some(_) => geo.loc + w.geometry().loc,
            None => match space.element_location(w) {
                Some(loc) => loc,
                None => continue,
            },
        };
        if let Some(root) = w.wl_surface() {
            let mut found: Vec<(Rectangle<i32, Logical>, Desc, Intent)> = Vec::new();
            with_surface_tree_downward(
                &root,
                loc - w.geometry().loc,
                |surface, states, at: &Point<i32, Logical>| {
                    let view = states.data_map.get::<RendererSurfaceStateUserData>().and_then(|d| d.lock().unwrap().view());
                    match view {
                        Some(view) => {
                            let at = *at + view.offset;
                            if let Some((d, i)) = states.data_map.get::<SurfaceDesc>().and_then(|d| *d.0.lock().unwrap()) {
                                if !d.plain() {
                                    found.push((Rectangle::new(at, view.dst), d.as_drawn(), i));
                                }
                            }
                            let _ = surface;
                            TraversalAction::DoChildren(at)
                        }
                        None => TraversalAction::SkipChildren,
                    }
                },
                |_, _, _| {},
                |_, _, _| true,
            );
            for (r, d, i) in found {
                for part in Rectangle::subtract_rects_many([local(r)], over.iter().copied()) {
                    parts.push((part, d, i));
                }
            }
        }
        if let Some(bbox) = space.element_bbox(w).filter(|_| full.is_none()) {
            over.push(local(bbox));
        }
    }
    parts
}

// --------------------------------------------------------------------------------------------- conversions
/// One conversion for the display pass's shader (look.rs: CONVERT_FRAG): `m`, linear source → linear target
/// (column after column, as GL takes it); `tf`: [how the source is encoded (0 sRGB, 1 power, 2 PQ, 3 HLG, 4 linear,
/// 5 ST 428), its gamma, its reference white (nits), its brightest (nits)]; `to`: [0 SDR (sRGB's curve) or 1 HDR
/// (PQ), the SDR white on an HDR screen (nits), 1 to keep hue when fitting colours, the dither step].
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Conv {
    pub m: [f32; 9],
    pub tf: [f32; 4],
    pub to: [f32; 4],
}

/// What a screen is turned into.
pub enum Target {
    /// plain sRGB
    Srgb,
    /// a screen with a colour profile
    Profile(std::rc::Rc<icc::DisplayProfile>),
    /// an HDR screen (BT.2020, PQ), SDR white at this many nits
    Hdr(f32),
}

impl Target {
    pub fn of(output: &Output) -> Self {
        if let Some(sdr) = crate::displays::hdr_sdr(output) {
            return Target::Hdr(sdr as f32);
        }
        if crate::displays::hw_colour(output) {
            return Target::Srgb;                    // (the display hardware turns sRGB into the screen's colours)
        }
        match crate::displays::profile(output) {
            Some(p) => Target::Profile(p),
            None => Target::Srgb,
        }
    }
}

fn columns(m: &icc::Mat3) -> [f32; 9] {
    [m[0][0], m[1][0], m[2][0], m[0][1], m[1][1], m[2][1], m[0][2], m[1][2], m[2][2]].map(|v| v as f32)
}

/// How to turn one description into a screen's colours. `dither`: the step to dither by (a 1/255 for an 8-bit
/// screen, a 1/1023 for a 10-bit one).
pub fn conv(d: &Desc, intent: Intent, target: &Target, dither: f32) -> Conv {
    let absolute = intent == Intent::Absolute;
    let m = match target {
        Target::Srgb => if absolute { icc::convert_absolute(&d.prim, &Primaries::SRGB) } else { icc::convert(&d.prim, &Primaries::SRGB) },
        Target::Hdr(_) => if absolute { icc::convert_absolute(&d.prim, &Primaries::BT2020) } else { icc::convert(&d.prim, &Primaries::BT2020) },
        Target::Profile(p) => if absolute { p.matrix_from_absolute(&d.prim) } else { p.matrix_from(&d.prim) },
    };
    let (kind, gamma) = match d.tf {
        Tf::Srgb => (0.0, 2.2),
        Tf::Power(g) => (1.0, g),
        Tf::Bt1886 => (1.0, 2.4),
        Tf::Pq => (2.0, 1.0),
        Tf::Hlg => (3.0, 1.0),
        Tf::Linear | Tf::ExtLinear => (4.0, 1.0),           // (scRGB never gets here: it's HDR10 once drawn)
        Tf::St428 => (5.0, 2.6),
    };
    let reference = if d.lum.2 > 0 { d.lum.2 as f32 } else { 203.0 };
    let peak = d.peak.unwrap_or(d.lum.1) as f32;
    let (out, sdr) = match target {
        Target::Hdr(sdr) => (1.0, *sdr),
        _ => (0.0, 0.0),
    };
    Conv { m: columns(&m), tf: [kind, gamma, reference, peak.max(reference)], to: [out, sdr, (intent == Intent::Perceptual) as u8 as f32, dither] }
}

/// The plain sRGB everything else is drawn in.
pub fn srgb() -> Desc {
    Desc { id: 1, tf: Tf::Srgb, prim: Primaries::SRGB, lum: SDR_LUM, peak: None }
}

/// The display pass for a screen this frame: what everything not described is turned into (None: left as it is),
/// the described parts with their own conversions, and the parts left as they are (an HDR screen's own signal).
pub struct Plan {
    pub whole: Option<Conv>,
    pub parts: Vec<(Rectangle<i32, Physical>, Conv)>,
    pub skip: Vec<Rectangle<i32, Physical>>,
}

impl Plan {
    pub fn is_empty(&self) -> bool {
        self.whole.is_none() && self.parts.is_empty()
    }
}

/// `pointer`: where the pointer is (drawn over the pass, in sRGB); `described`: false while the overview or the lock
/// screen shows (apps' pictures are under it, or shrunk).
pub fn plan(
    space: &smithay::desktop::Space<crate::shell::WindowElement>,
    output: &Output,
    pointer: Option<smithay::utils::Point<f64, smithay::utils::Logical>>,
    described: bool,
    bits: u32,
) -> Plan {
    let target = Target::of(output);
    let dither = if bits >= 10 { 1.0 / 1023.0 } else { 1.0 / 255.0 };
    let parts = if described { described_parts(space, output, pointer) } else { Vec::new() };
    let whole = match target {
        Target::Srgb => None,
        _ => Some(conv(&srgb(), Intent::Perceptual, &target, dither)),
    };
    let mut plan = Plan { whole, parts: Vec::new(), skip: Vec::new() };
    for (r, d, i) in parts {
        if matches!(target, Target::Hdr(_)) && d.hdr10() {
            plan.skip.push(r);
        } else {
            plan.parts.push((r, conv(&d, i, &target, dither)));
        }
    }
    plan
}

// ------------------------------------------------------------------------------------------------- the protocol
pub struct ManagerGlobal;
pub struct ManagerData;
pub struct OutputData;
pub struct SurfaceData(Weak<WlSurface>);
pub struct FeedbackData(Weak<WlSurface>);
#[derive(Default)]
pub struct ParamsData(Mutex<Params>);
#[derive(Default)]
pub struct Params {
    tf: Option<Tf>,
    prim: Option<Primaries>,
    lum: Option<(u32, u32, u32)>,
    max_cll: Option<u32>,
    mastering_max: Option<u32>,
}
#[derive(Default)]
pub struct IccData(Mutex<Option<Vec<u8>>>);
/// An image description; `info`: whether the app may ask what's in it (those from screens and preferences).
pub struct DescData(pub Desc, pub bool);
pub struct InfoData;

const NAMED: [(Named, Primaries); 10] = [
    (Named::Srgb, Primaries::SRGB),
    (Named::Bt2020, Primaries::BT2020),
    (Named::DisplayP3, Primaries::DISPLAY_P3),
    (Named::DciP3, Primaries::DCI_P3),
    (Named::AdobeRgb, Primaries::ADOBE_RGB),
    (Named::Pal, Primaries::PAL),
    (Named::Ntsc, Primaries::NTSC),
    (Named::PalM, Primaries::PAL_M),
    (Named::GenericFilm, Primaries::GENERIC_FILM),
    (Named::Cie1931Xyz, Primaries::CIE1931_XYZ),
];

fn named_tf(tf: TransferFunction) -> Option<Tf> {
    Some(match tf {
        TransferFunction::Srgb => Tf::Srgb,
        TransferFunction::Gamma22 => Tf::Power(2.2),
        TransferFunction::Gamma28 => Tf::Power(2.8),
        TransferFunction::Bt1886 => Tf::Bt1886,
        TransferFunction::St2084Pq => Tf::Pq,
        TransferFunction::Hlg => Tf::Hlg,
        TransferFunction::St428 => Tf::St428,
        TransferFunction::ExtLinear => Tf::ExtLinear,
        _ => return None,
    })
}

pub fn init<B: Backend + 'static>(dh: &DisplayHandle) {
    dh.create_global::<HuginnState<B>, WpColorManagerV1, _>(1, ManagerGlobal);
}

fn ready<B: Backend + 'static>(data_init: &mut DataInit<'_, HuginnState<B>>, id: New<WpImageDescriptionV1>, d: Desc, info: bool) {
    let obj = data_init.init(id, DescData(d, info));
    obj.ready(d.id);
}

fn failed<B: Backend + 'static>(data_init: &mut DataInit<'_, HuginnState<B>>, id: New<WpImageDescriptionV1>, why: String) {
    let obj = data_init.init(id, DescData(fresh(Tf::Srgb, Primaries::SRGB, (0, 0, 0)), false));
    obj.failed(Cause::Unsupported, why);
}

impl<B: Backend + 'static> GlobalDispatch2<WpColorManagerV1, HuginnState<B>> for ManagerGlobal {
    fn bind(
        &self,
        _state: &mut HuginnState<B>,
        _handle: &DisplayHandle,
        _client: &Client,
        resource: New<WpColorManagerV1>,
        data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        let m = data_init.init(resource, ManagerData);
        for intent in [RenderIntent::Perceptual, RenderIntent::Relative, RenderIntent::Saturation, RenderIntent::Absolute, RenderIntent::RelativeBpc] {
            m.supported_intent(intent);
        }
        for f in [
            Feature::IccV2V4,
            Feature::Parametric,
            Feature::SetPrimaries,
            Feature::SetTfPower,
            Feature::SetLuminances,
            Feature::SetMasteringDisplayPrimaries,
            Feature::ExtendedTargetVolume,
            Feature::WindowsScrgb,
        ] {
            m.supported_feature(f);
        }
        for tf in [
            TransferFunction::Srgb,
            TransferFunction::Gamma22,
            TransferFunction::Gamma28,
            TransferFunction::Bt1886,
            TransferFunction::St2084Pq,
            TransferFunction::Hlg,
            TransferFunction::St428,
            TransferFunction::ExtLinear,
        ] {
            m.supported_tf_named(tf);
        }
        for (p, _) in NAMED {
            m.supported_primaries_named(p);
        }
        m.done();
    }
}

impl<B: Backend + 'static> Dispatch2<WpColorManagerV1, HuginnState<B>> for ManagerData {
    fn request(
        &self,
        state: &mut HuginnState<B>,
        _client: &Client,
        resource: &WpColorManagerV1,
        request: wp_color_manager_v1::Request,
        _dhandle: &DisplayHandle,
        data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        use wp_color_manager_v1::Request;
        match request {
            Request::GetOutput { id, output } => {
                let obj = data_init.init(id, OutputData);
                OUTPUTS.lock().unwrap().push((obj, output));
            }
            Request::GetSurface { id, surface } => {
                let taken = with_states(&surface, |s| s.data_map.get::<SurfaceDesc>().is_some_and(|d| d.0.lock().unwrap().is_some()));
                if taken {
                    resource.post_error(wp_color_manager_v1::Error::SurfaceExists, "the surface has a color management surface already");
                    return;
                }
                with_states(&surface, |s| {
                    s.data_map.insert_if_missing_threadsafe(|| SurfaceDesc(Mutex::new(None)));
                });
                data_init.init(id, SurfaceData(surface.downgrade()));
            }
            Request::GetSurfaceFeedback { id, surface } => {
                let obj = data_init.init(id, FeedbackData(surface.downgrade()));
                FEEDBACK.lock().unwrap().push((obj, surface.downgrade()));
            }
            Request::CreateIccCreator { obj } => {
                data_init.init(obj, IccData::default());
            }
            Request::CreateParametricCreator { obj } => {
                data_init.init(obj, ParamsData::default());
            }
            Request::CreateWindowsScrgb { image_description } => {
                // sRGB's colours, linear, 1.0 = 80 cd/m², as Windows defines it (the protocol's own description of it)
                ready(data_init, image_description, fresh(Tf::ExtLinear, Primaries::SRGB, (2, 10_000, 80)), false);
            }
            Request::Destroy => {}
            _ => {}
        }
        let _ = state;
    }
}

impl<B: Backend + 'static> Dispatch2<WpColorManagementOutputV1, HuginnState<B>> for OutputData {
    fn request(
        &self,
        _state: &mut HuginnState<B>,
        _client: &Client,
        resource: &WpColorManagementOutputV1,
        request: wp_color_management_output_v1::Request,
        _dhandle: &DisplayHandle,
        data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        if let wp_color_management_output_v1::Request::GetImageDescription { image_description } = request {
            let wl = OUTPUTS.lock().unwrap().iter().find(|(o, _)| o == resource).map(|(_, w)| w.clone());
            match wl.and_then(|w| Output::from_resource(&w)) {
                Some(output) => ready(data_init, image_description, screen_desc(&output), true),
                None => {
                    let obj = data_init.init(image_description, DescData(fresh(Tf::Srgb, Primaries::SRGB, (0, 0, 0)), false));
                    obj.failed(Cause::NoOutput, "the screen is gone".into());
                }
            }
        }
    }

    fn destroyed(&self, _state: &mut HuginnState<B>, _client: ClientId, resource: &WpColorManagementOutputV1) {
        OUTPUTS.lock().unwrap().retain(|(o, _)| o != resource);
    }
}

impl<B: Backend + 'static> Dispatch2<WpColorManagementSurfaceV1, HuginnState<B>> for SurfaceData {
    fn request(
        &self,
        _state: &mut HuginnState<B>,
        _client: &Client,
        resource: &WpColorManagementSurfaceV1,
        request: wp_color_management_surface_v1::Request,
        _dhandle: &DisplayHandle,
        _data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        use wp_color_management_surface_v1::Request;
        let Ok(surface) = self.0.upgrade() else { return };
        let set = |d: Option<(Desc, Intent)>| {
            with_states(&surface, |s| {
                if let Some(sd) = s.data_map.get::<SurfaceDesc>() {
                    *sd.0.lock().unwrap() = d;
                }
            })
        };
        match request {
            Request::SetImageDescription { image_description, render_intent } => {
                let intent = match render_intent {
                    WEnum::Value(RenderIntent::Perceptual | RenderIntent::Saturation) => Intent::Perceptual,
                    WEnum::Value(RenderIntent::Relative | RenderIntent::RelativeBpc) => Intent::Relative,
                    WEnum::Value(RenderIntent::Absolute) => Intent::Absolute,
                    _ => {
                        resource.post_error(wp_color_management_surface_v1::Error::RenderIntent, "that rendering intent isn't supported");
                        return;
                    }
                };
                match image_description.data::<DescData>() {
                    Some(d) => set(Some((d.0, intent))),
                    None => resource.post_error(wp_color_management_surface_v1::Error::ImageDescription, "not a ready image description"),
                }
            }
            Request::UnsetImageDescription => set(None),
            Request::Destroy => set(None),
            _ => {}
        }
    }

    fn destroyed(&self, _state: &mut HuginnState<B>, _client: ClientId, _resource: &WpColorManagementSurfaceV1) {
        if let Ok(surface) = self.0.upgrade() {
            with_states(&surface, |s| {
                if let Some(sd) = s.data_map.get::<SurfaceDesc>() {
                    *sd.0.lock().unwrap() = None;
                }
            });
        }
    }
}

impl<B: Backend + 'static> Dispatch2<WpColorManagementSurfaceFeedbackV1, HuginnState<B>> for FeedbackData {
    fn request(
        &self,
        state: &mut HuginnState<B>,
        _client: &Client,
        _resource: &WpColorManagementSurfaceFeedbackV1,
        request: wp_color_management_surface_feedback_v1::Request,
        _dhandle: &DisplayHandle,
        data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        use wp_color_management_surface_feedback_v1::Request;
        let first = state.space.outputs().next().cloned();
        let pick = |id| -> (New<WpImageDescriptionV1>, Desc) {
            let d = self.0.upgrade().ok().and_then(|s| preferred_for(&s, first.as_ref())).unwrap_or_else(srgb);
            (id, d)
        };
        match request {
            Request::GetPreferred { image_description } | Request::GetPreferredParametric { image_description } => {
                let (id, d) = pick(image_description);
                ready(data_init, id, d, true);
            }
            Request::Destroy => {}
            _ => {}
        }
    }

    fn destroyed(&self, _state: &mut HuginnState<B>, _client: ClientId, resource: &WpColorManagementSurfaceFeedbackV1) {
        FEEDBACK.lock().unwrap().retain(|(o, _)| o != resource);
    }
}

impl<B: Backend + 'static> Dispatch2<WpImageDescriptionCreatorParamsV1, HuginnState<B>> for ParamsData {
    fn request(
        &self,
        _state: &mut HuginnState<B>,
        _client: &Client,
        resource: &WpImageDescriptionCreatorParamsV1,
        request: wp_image_description_creator_params_v1::Request,
        _dhandle: &DisplayHandle,
        data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        use wp_image_description_creator_params_v1::{Error, Request};
        let mut p = self.0.lock().unwrap();
        match request {
            Request::SetTfNamed { tf } => {
                if p.tf.is_some() {
                    resource.post_error(Error::AlreadySet, "the transfer function is set already");
                    return;
                }
                match tf {
                    WEnum::Value(tf) => match named_tf(tf) {
                        Some(t) => p.tf = Some(t),
                        None => resource.post_error(Error::InvalidTf, "that transfer function isn't supported"),
                    },
                    _ => resource.post_error(Error::InvalidTf, "that transfer function isn't supported"),
                }
            }
            Request::SetTfPower { eexp } => {
                if p.tf.is_some() {
                    resource.post_error(Error::AlreadySet, "the transfer function is set already");
                    return;
                }
                let g = eexp as f32 / 10_000.0;
                if !(1.0..=10.0).contains(&g) {
                    resource.post_error(Error::InvalidTf, "a power curve's exponent goes from 1.0 to 10.0");
                    return;
                }
                p.tf = Some(Tf::Power(g));
            }
            Request::SetPrimariesNamed { primaries } => {
                if p.prim.is_some() {
                    resource.post_error(Error::AlreadySet, "the primaries are set already");
                    return;
                }
                match primaries {
                    WEnum::Value(n) => match NAMED.iter().find(|(x, _)| *x == n) {
                        Some((_, prim)) => p.prim = Some(*prim),
                        None => resource.post_error(Error::InvalidPrimariesNamed, "those primaries aren't supported"),
                    },
                    _ => resource.post_error(Error::InvalidPrimariesNamed, "those primaries aren't supported"),
                }
            }
            Request::SetPrimaries { r_x, r_y, g_x, g_y, b_x, b_y, w_x, w_y } => {
                if p.prim.is_some() {
                    resource.post_error(Error::AlreadySet, "the primaries are set already");
                    return;
                }
                let prim = Primaries::from_millionths([r_x, r_y, g_x, g_y, b_x, b_y, w_x, w_y]);
                if !prim.plausible() {
                    resource.post_error(Error::InvalidPrimariesNamed, "those primaries aren't a colour space");
                    return;
                }
                p.prim = Some(prim);
            }
            Request::SetLuminances { min_lum, max_lum, reference_lum } => {
                // (min in 0.0001 cd/m², the others in cd/m²: both above it, as the protocol requires)
                let min = u64::from(min_lum);
                if u64::from(max_lum) * 10000 <= min || u64::from(reference_lum) * 10000 <= min {
                    resource.post_error(Error::InvalidLuminance, "max_lum and reference_lum must be above min_lum");
                    return;
                }
                p.lum = Some((min_lum, max_lum.min(10_000), reference_lum.min(10_000)));
            }
            // content light levels and the mastering display's brightest: what's rolled off on an SDR screen
            Request::SetMaxCll { max_cll } => p.max_cll = (max_cll > 0).then_some(max_cll),
            Request::SetMasteringLuminance { max_lum, .. } => p.mastering_max = (max_lum > 0).then_some(max_lum),
            // the mastering display's colours, the average light level: taken, not needed
            Request::SetMasteringDisplayPrimaries { .. } | Request::SetMaxFall { .. } => {}
            Request::Create { image_description } => {
                let (Some(tf), Some(prim)) = (p.tf, p.prim) else {
                    resource.post_error(Error::IncompleteSet, "a transfer function and primaries are needed");
                    return;
                };
                let lum = p.lum.unwrap_or(match tf {
                    Tf::Pq => (50, 10000, 203),
                    Tf::Hlg => (50, 1000, 203),
                    Tf::St428 => (0, 52, 48),
                    _ => SDR_LUM,
                });
                // extended linear is only drawn as scRGB (sRGB's colours, 1.0 = 80 cd/m²: as_drawn): with other colours or
                // another reference white it would be shown wrongly, so it's refused, and the app picks another
                if tf == Tf::ExtLinear && !(prim == Primaries::SRGB && lum.2 == 80) {
                    failed(data_init, image_description, "extended linear is supported only as scRGB (sRGB primaries, reference 80 cd/m²)".into());
                    return;
                }
                let desc = Desc { peak: p.max_cll.or(p.mastering_max), ..fresh(tf, prim, lum) };
                ready(data_init, image_description, desc, false);
            }
            _ => {}
        }
    }
}

impl<B: Backend + 'static> Dispatch2<WpImageDescriptionCreatorIccV1, HuginnState<B>> for IccData {
    fn request(
        &self,
        _state: &mut HuginnState<B>,
        _client: &Client,
        resource: &WpImageDescriptionCreatorIccV1,
        request: wp_image_description_creator_icc_v1::Request,
        _dhandle: &DisplayHandle,
        data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        use wp_image_description_creator_icc_v1::{Error, Request};
        match request {
            Request::SetIccFile { icc_profile, offset, length } => {
                if self.0.lock().unwrap().is_some() {
                    resource.post_error(Error::AlreadySet, "the ICC file is set already");
                    return;
                }
                if length == 0 || length > 32 << 20 {
                    resource.post_error(Error::BadSize, "an ICC profile is 1 byte to 32 MB");
                    return;
                }
                let file = std::fs::File::from(icc_profile);
                let mut data = vec![0u8; length as usize];
                use std::os::unix::fs::FileExt;
                let mut got = 0usize;
                while got < data.len() {
                    match file.read_at(&mut data[got..], offset as u64 + got as u64) {
                        Ok(0) => {
                            resource.post_error(Error::OutOfFile, "the ICC profile is shorter than said");
                            return;
                        }
                        Ok(n) => got += n,
                        Err(_) => {
                            resource.post_error(Error::BadFd, "the ICC profile can't be read");
                            return;
                        }
                    }
                }
                *self.0.lock().unwrap() = Some(data);
            }
            Request::Create { image_description } => {
                let Some(data) = self.0.lock().unwrap().take() else {
                    resource.post_error(Error::IncompleteSet, "no ICC file was given");
                    return;
                };
                match icc::app_profile(&data) {
                    Ok((prim, srgb, gamma)) => {
                        let tf = if srgb { Tf::Srgb } else { Tf::Power(gamma as f32) };
                        ready(data_init, image_description, fresh(tf, prim, SDR_LUM), false);
                    }
                    Err(why) => failed(data_init, image_description, why),
                }
            }
            _ => {}
        }
    }
}

impl<B: Backend + 'static> Dispatch2<WpImageDescriptionV1, HuginnState<B>> for DescData {
    fn request(
        &self,
        state: &mut HuginnState<B>,
        _client: &Client,
        resource: &WpImageDescriptionV1,
        request: wp_image_description_v1::Request,
        _dhandle: &DisplayHandle,
        data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
        if let wp_image_description_v1::Request::GetInformation { information } = request {
            if !self.1 {
                resource.post_error(wp_image_description_v1::Error::NoInformation, "no information for this image description");
                return;
            }
            let info: WpImageDescriptionInfoV1 = data_init.init(information, InfoData);
            let d = self.0;
            // `done` ends the object, which mustn't happen before this request has finished (wayland-backend fills
            // in the new object's data afterwards): sent once it has
            state.handle.insert_idle(move |_| send_info(&info, d));
        }
    }
}

fn send_info(info: &WpImageDescriptionInfoV1, d: Desc) {
    if !info.is_alive() {
        return;
    }
    match NAMED.iter().find(|(_, p)| *p == d.prim) {
        Some((n, _)) => info.primaries_named(*n),
        None => {
            let c = d.prim.millionths();
            info.primaries(c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7]);
        }
    }
    match d.tf {
        Tf::Srgb => info.tf_named(TransferFunction::Srgb),
        Tf::Pq => info.tf_named(TransferFunction::St2084Pq),
        Tf::Hlg => info.tf_named(TransferFunction::Hlg),
        Tf::Bt1886 => info.tf_named(TransferFunction::Bt1886),
        Tf::St428 => info.tf_named(TransferFunction::St428),
        Tf::ExtLinear => info.tf_named(TransferFunction::ExtLinear),
        Tf::Linear => info.tf_power(10_000),
        Tf::Power(g) if (g - 2.2).abs() < 1e-4 => info.tf_named(TransferFunction::Gamma22),
        Tf::Power(g) if (g - 2.8).abs() < 1e-4 => info.tf_named(TransferFunction::Gamma28),
        Tf::Power(g) => info.tf_power((g * 10_000.0).round() as u32),
    }
    info.luminances(d.lum.0, d.lum.1, d.lum.2);
    // what the screen can actually show (its own colours, with a profile)
    let c = d.prim.millionths();
    info.target_primaries(c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7]);
    info.target_luminance(d.lum.0, d.lum.1);
    info.done();
}

impl<B: Backend + 'static> Dispatch2<WpImageDescriptionInfoV1, HuginnState<B>> for InfoData {
    fn request(
        &self,
        _state: &mut HuginnState<B>,
        _client: &Client,
        _resource: &WpImageDescriptionInfoV1,
        _request: smithay::reexports::wayland_protocols::wp::color_management::v1::server::wp_image_description_info_v1::Request,
        _dhandle: &DisplayHandle,
        _data_init: &mut DataInit<'_, HuginnState<B>>,
    ) {
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_scrgb_is_extended_linear() {
        let d = |prim, lum| Desc { id: 1, tf: Tf::ExtLinear, prim, lum, peak: None };
        assert!(d(Primaries::SRGB, (2, 10_000, 80)).is_scrgb());
        assert!(d(Primaries::SRGB, SDR_LUM).is_scrgb());
        assert!(!d(Primaries::BT2020, (2, 10_000, 80)).is_scrgb());
        assert!(!d(Primaries::SRGB, (2, 10_000, 203)).is_scrgb());
        assert!(!Desc { tf: Tf::Linear, ..d(Primaries::SRGB, SDR_LUM) }.is_scrgb());
    }

    #[test]
    fn conversions_say_how_the_source_is_encoded() {
        let d = Desc { id: 5, tf: Tf::Pq, prim: Primaries::BT2020, lum: (50, 10000, 203), peak: Some(1000) };
        let c = conv(&d, Intent::Perceptual, &Target::Srgb, 1.0 / 255.0);
        assert_eq!(c.tf, [2.0, 1.0, 203.0, 1000.0]);
        assert_eq!(c.to[0], 0.0);
        assert_eq!(c.to[2], 1.0);
        // BT.2020 → sRGB, column-major: the first column is what red becomes
        assert!((c.m[0] - 1.6605).abs() < 2e-3 && (c.m[1] - -0.1246).abs() < 2e-3);
        let h = conv(&srgb(), Intent::Relative, &Target::Hdr(203.0), 1.0 / 1023.0);
        assert_eq!(h.to[0], 1.0);
        assert_eq!(h.to[1], 203.0);
        // sRGB → BT.2020 (the HDR shader's old constant, column-major)
        assert!((h.m[0] - 0.6274).abs() < 2e-3 && (h.m[3] - 0.3293).abs() < 2e-3 && (h.m[8] - 0.8956).abs() < 2e-3);
    }

    #[test]
    fn named_curves() {
        assert_eq!(named_tf(TransferFunction::Gamma22), Some(Tf::Power(2.2)));
        assert_eq!(named_tf(TransferFunction::Hlg), Some(Tf::Hlg));
        assert_eq!(named_tf(TransferFunction::ExtLinear), Some(Tf::ExtLinear));
        assert!(NAMED.iter().all(|(_, p)| p.plausible()));
    }
}
