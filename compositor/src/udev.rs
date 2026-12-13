// Allow in this module because of existing usage
#![allow(clippy::uninlined_format_args)]
use std::{
    collections::hash_map::HashMap,
    io,
    ops::Not,
    path::Path,
    sync::{Mutex, Once, atomic::Ordering},
    time::{Duration, Instant},
};

use crate::{
    drawing::*,
    render::*,
    shell::WindowElement,
    state::{HuginnState, Backend, take_presentation_feedback, update_primary_scanout_output},
};
use crate::{
    shell::WindowRenderElement,
    state::{DndIcon, SurfaceDmabufFeedback},
};
use smithay::backend::drm::compositor::PrimaryPlaneElement;
#[cfg(feature = "debug")]
use smithay::backend::renderer::{ImportMem, multigpu::MultiTexture};
use smithay::{
    backend::{
        SwapBuffersError,
        allocator::{
            Fourcc, Modifier,
            dmabuf::Dmabuf,
            format::FormatSet,
            gbm::{GbmAllocator, GbmBufferFlags, GbmDevice},
        },
        drm::{
            CreateDrmNodeError, DrmAccessError, DrmDevice, DrmDeviceFd, DrmError, DrmEvent, DrmEventMetadata,
            DrmEventTime, DrmNode, DrmSurface, GbmBufferedSurface, NodeType,
            compositor::{DrmCompositor, FrameFlags},
            exporter::gbm::GbmFramebufferExporter,
            output::{DrmOutput, DrmOutputManager, DrmOutputRenderElements},
        },
        egl::{self, EGLContext, EGLDevice, EGLDisplay, context::ContextPriority},
        input::InputEvent,
        libinput::{LibinputInputBackend, LibinputSessionInterface},
        renderer::{
            DebugFlags, ImportDma, ImportMemWl,
            damage::Error as OutputDamageTrackerError,
            element::{AsRenderElements, RenderElementStates, memory::MemoryRenderBuffer},
            gles::{Capability, GlesRenderer},
            multigpu::{GpuManager, MultiRenderer, gbm::GbmGlesBackend},
        },
        session::{
            Event as SessionEvent, Session,
            libseat::{self, LibSeatSession},
        },
        udev::{UdevBackend, UdevEvent, all_gpus, primary_gpu},
    },
    desktop::{
        space::{Space, SurfaceTree},
        utils::OutputPresentationFeedback,
    },
    input::{
        keyboard::LedState,
        pointer::{CursorImageAttributes, CursorImageStatus},
    },
    output::{Mode as WlMode, Output, PhysicalProperties},
    reexports::{
        calloop::{
            EventLoop, RegistrationToken,
            timer::{TimeoutAction, Timer},
        },
        drm::{
            Device as _,
            control::{Device, ModeFlags, ModeTypeFlags, connector, crtc},
        },
        input::{DeviceCapability, Libinput},
        rustix::fs::OFlags,
        wayland_protocols::wp::{
            linux_dmabuf::zv1::server::zwp_linux_dmabuf_feedback_v1,
            presentation_time::server::wp_presentation_feedback,
        },
        wayland_server::{Display, DisplayHandle, backend::GlobalId, protocol::wl_surface},
    },
    utils::{DeviceFd, IsAlive, Logical, Monotonic, Point, Scale, Time, Transform},
    wayland::{
        compositor,
        dmabuf::{DmabufFeedbackBuilder, DmabufGlobal, DmabufHandler, DmabufState, ImportNotifier},
        drm_lease::{
            DrmLease, DrmLeaseBuilder, DrmLeaseHandler, DrmLeaseRequest, DrmLeaseState, LeaseRejected,
        },
        drm_syncobj::{DrmSyncobjHandler, DrmSyncobjState, supports_syncobj_eventfd},
        presentation::Refresh,
    },
};
use smithay_drm_extras::{
    display_info,
    drm_scanner::{DrmScanEvent, DrmScanner},
};
use tracing::{debug, error, info, trace, warn};

// we cannot simply pick the first supported format of the intersection of *all* formats, because:
// - we do not want something like Abgr4444, which looses color information, if something better is available
// - some formats might perform terribly
// - we might need some work-arounds, if one supports modifiers, but the other does not
//
// So lets just pick `ARGB2101010` (10-bit) or `ARGB8888` (8-bit) for now, they are widely supported.
const SUPPORTED_FORMATS: &[Fourcc] = &[
    Fourcc::Abgr2101010,
    Fourcc::Argb2101010,
    Fourcc::Abgr8888,
    Fourcc::Argb8888,
];
const SUPPORTED_FORMATS_8BIT_ONLY: &[Fourcc] = &[Fourcc::Abgr8888, Fourcc::Argb8888];

type UdevRenderer<'a> = MultiRenderer<
    'a,
    'a,
    GbmGlesBackend<GlesRenderer, DrmDeviceFd>,
    GbmGlesBackend<GlesRenderer, DrmDeviceFd>,
>;

// Huginn's look draws with GLES shaders: the rendering GPU's own renderer and frame, underneath the multi-GPU ones.
impl crate::look::Look for UdevRenderer<'_> {
    fn gles(&mut self) -> &mut GlesRenderer {
        self.as_mut()
    }
    fn gles_frame<'a, 'f, 'b>(frame: &'a mut Self::Frame<'f, 'b>) -> &'a mut smithay::backend::renderer::gles::GlesFrame<'f, 'b>
    where
        'b: 'f,
        Self: 'f,
    {
        frame.as_mut()
    }
    fn gles_error(err: smithay::backend::renderer::gles::GlesError) -> Self::Error {
        smithay::backend::renderer::multigpu::Error::Render(err)
    }
}

/// The DRM modes a screen offers, to set one by the Wayland mode Settings picked.
struct DrmModes(Vec<smithay::reexports::drm::control::Mode>);

#[derive(Debug, PartialEq)]
struct UdevOutputId {
    device_id: DrmNode,
    crtc: crtc::Handle,
}

pub struct UdevData {
    pub session: LibSeatSession,
    /// Something happened (a client drew, the mouse moved, a key): screens resting between frames look again now.
    wake_wanted: bool,
    dh: DisplayHandle,
    dmabuf_state: Option<(DmabufState, DmabufGlobal)>,
    syncobj_state: Option<DrmSyncobjState>,
    primary_gpu: DrmNode,
    gpus: GpuManager<GbmGlesBackend<GlesRenderer, DrmDeviceFd>>,
    backends: HashMap<DrmNode, BackendData>,
    /// The leasing of a graphics card that has gone (an eGPU, a dock unplugged): kept for the clients that still
    /// hold its objects, which come back to it when they let go of them (drm_lease_state).
    gone_leases: HashMap<DrmNode, DrmLeaseState>,
    pointer_images: Vec<(xcursor::parser::Image, u32, MemoryRenderBuffer)>,
    pointer_element: PointerElement,
    #[cfg(feature = "debug")]
    fps_texture: Option<MultiTexture>,
    pointer_image: crate::cursor::Cursor,
    debug_flags: DebugFlags,
    keyboards: Vec<smithay::reexports::input::Device>,
    /// mice and touchpads, for Settings (input.rs)
    pointers: Vec<smithay::reexports::input::Device>,
    /// night light (displays.rs) and the colour filter (access.rs), together on every screen
    warmth: [f64; 3],
    filter: crate::access::Filter,
}

impl UdevData {
    pub fn set_debug_flags(&mut self, flags: DebugFlags) {
        if self.debug_flags != flags {
            self.debug_flags = flags;

            for backend in self.backends.values_mut() {
                for surface in backend.surfaces.values_mut() {
                    surface.drm_output.set_debug_flags(flags);
                }
            }
        }
    }

    pub fn debug_flags(&self) -> DebugFlags {
        self.debug_flags
    }
}

impl DmabufHandler for HuginnState<UdevData> {
    fn dmabuf_state(&mut self) -> &mut DmabufState {
        &mut self.backend_data.dmabuf_state.as_mut().unwrap().0
    }

    fn dmabuf_imported(&mut self, _global: &DmabufGlobal, dmabuf: Dmabuf, notifier: ImportNotifier) {
        if self
            .backend_data
            .gpus
            .single_renderer(&self.backend_data.primary_gpu)
            .and_then(|mut renderer| renderer.import_dmabuf(&dmabuf, None))
            .is_ok()
        {
            if dmabuf.node().is_none() {
                dmabuf.set_node(self.backend_data.primary_gpu);
            }
            let _ = notifier.successful::<HuginnState<UdevData>>();
        } else {
            notifier.failed();
        }
    }
}

impl Backend for UdevData {
    const HAS_RELATIVE_MOTION: bool = true;
    const HAS_GESTURES: bool = true;

    fn seat_name(&self) -> String {
        self.session.seat()
    }

    fn reset_buffers(&mut self, output: &Output) {
        if let Some(id) = output.user_data().get::<UdevOutputId>()
            && let Some(gpu) = self.backends.get_mut(&id.device_id)
            && let Some(surface) = gpu.surfaces.get_mut(&id.crtc)
        {
            surface.drm_output.reset_buffers();
        }
    }

    fn early_import(&mut self, surface: &wl_surface::WlSurface) {
        self.wake_wanted = true;
        if let Err(err) = self.gpus.early_import(self.primary_gpu, surface) {
            warn!("Early buffer import failed: {}", err);
        }
    }

    fn update_led_state(&mut self, led_state: LedState) {
        for keyboard in self.keyboards.iter_mut() {
            keyboard.led_update(led_state.into());
        }
    }

    fn reload_cursor(&mut self) {
        self.pointer_image = crate::cursor::Cursor::load();
        self.pointer_images.clear();
    }

    fn set_mode(&mut self, output: &Output, mode: WlMode) -> Result<(), String> {
        let id = output.user_data().get::<UdevOutputId>().ok_or("That isn't a screen.")?;
        let drm_mode = output
            .user_data()
            .get::<DrmModes>()
            .and_then(|m| m.0.iter().find(|d| WlMode::from(**d) == mode).copied())
            .ok_or("That screen can't show that resolution.")?;
        let device = self.backends.get_mut(&id.device_id).ok_or("The screen went away.")?;
        let render_node = device.render_node.unwrap_or(self.primary_gpu);
        let mut renderer = self.gpus.single_renderer(&render_node).map_err(|e| e.to_string())?;
        let surface = device.surfaces.get_mut(&id.crtc).ok_or("The screen went away.")?;
        surface
            .drm_output
            .use_mode::<_, OutputRenderElements<UdevRenderer<'_>, WindowRenderElement<UdevRenderer<'_>>>>(
                drm_mode,
                &mut renderer,
                &DrmOutputRenderElements::default(),
            )
            .map_err(|e| format!("The screen didn't take that mode ({e})."))
    }

    fn pointers(&mut self) -> Vec<serde_json::Value> {
        self.pointers.iter_mut().map(crate::input::describe).collect()
    }

    fn set_pointer(&mut self, sys: &str, prop: &str, value: &str) -> String {
        crate::input::change(&mut self.pointers, sys, prop, value)
    }

    fn set_warmth(&mut self, rgb: [f64; 3]) {
        self.warmth = rgb;
        self.colour();
    }

    fn hdr_capable(&self, output: &Output) -> bool {
        self.connector_props(output).is_some_and(|(_, props)| {
            props.iter().any(|(n, _)| n == "HDR_OUTPUT_METADATA") && props.iter().any(|(n, _)| n == "Colorspace")
        })
    }

    fn set_hdr(&mut self, output: &Output, on: bool) -> Result<(), String> {
        self.settle_link(output, on).map(|_| ())
    }

    fn set_filter(&mut self, filter: &crate::access::Filter) {
        self.filter = filter.clone();
        self.colour();
    }

    fn refresh_colour(&mut self) {
        self.colour();
    }

    fn edid(&self, output: &Output) -> Option<Vec<u8>> {
        use smithay::reexports::drm::control::{Device as _, property};
        let id = output.user_data().get::<UdevOutputId>()?;
        let device = self.backends.get(&id.device_id)?;
        let surface = device.surfaces.get(&id.crtc)?;
        let conn = surface.drm_output.with_compositor(|c| c.surface().current_connectors().into_iter().next())?;
        let drm = device.drm_output_manager.device();
        let props = drm.get_properties(conn).ok()?;
        let (handles, values) = props.as_props_and_values();
        handles.iter().zip(values.iter()).find_map(|(h, v)| {
            let info = drm.get_property(*h).ok()?;
            if info.name().to_str() != Ok("EDID") {
                return None;
            }
            match info.value_type().convert_value(*v) {
                property::Value::Blob(blob) if blob != 0 => drm.get_property_blob(blob).ok(),
                _ => None,
            }
        })
    }

    fn colour_hardware(&self, output: &Output) -> bool {
        use smithay::reexports::drm::control::Device as _;
        let Some(id) = output.user_data().get::<UdevOutputId>() else { return false };
        let Some(device) = self.backends.get(&id.device_id) else { return false };
        device.drm_output_manager.device().get_crtc(id.crtc).is_ok_and(|info| info.gamma_length() >= 2)
    }

    fn bits(&self, output: &Output) -> u32 {
        let Some(id) = output.user_data().get::<UdevOutputId>() else { return 8 };
        let Some(surface) = self.backends.get(&id.device_id).and_then(|d| d.surfaces.get(&id.crtc)) else { return 8 };
        match surface.drm_output.format() {
            Fourcc::Abgr2101010 | Fourcc::Argb2101010 | Fourcc::Xbgr2101010 | Fourcc::Xrgb2101010 => 10,
            Fourcc::Abgr16161616f | Fourcc::Xbgr16161616f => 16,
            _ => 8,
        }
    }
}

impl UdevData {
    /// A screen's connector and its properties by name.
    fn connector_props(
        &self,
        output: &Output,
    ) -> Option<(connector::Handle, Vec<(String, smithay::reexports::drm::control::property::Handle)>)> {
        use smithay::reexports::drm::control::Device as _;
        let id = output.user_data().get::<UdevOutputId>()?;
        let device = self.backends.get(&id.device_id)?;
        let surface = device.surfaces.get(&id.crtc)?;
        let conn = surface.drm_output.with_compositor(|c| c.surface().current_connectors().into_iter().next())?;
        let drm = device.drm_output_manager.device();
        let props = drm.get_properties(conn).ok()?;
        let named = props
            .into_iter()
            .filter_map(|(h, _)| Some((drm.get_property(h).ok()?.name().to_str().ok()?.to_string(), h)))
            .collect();
        Some((conn, named))
    }

    /// Makes a screen's link carry what the desktop draws for it: HDR (BT.2020, PQ metadata, 10 bits) or not, and 10
    /// bits with a colour profile (link_plan). Only what differs is written, all in one atomic commit: each of these
    /// can be a modeset (the screen goes black while it takes it), so turning HDR on blanks it once rather than three
    /// times, and a link that is already right isn't touched at all. True if anything was written.
    fn settle_link(&self, output: &Output, hdr: bool) -> Result<bool, String> {
        use smithay::reexports::drm::control::{AtomicCommitFlags, Device as _, atomic::AtomicModeReq, property};
        let id = output.user_data().get::<UdevOutputId>().ok_or("That isn't a screen.")?;
        let device = self.backends.get(&id.device_id).ok_or("The screen went away.")?;
        let surface = device.surfaces.get(&id.crtc).ok_or("That screen isn't connected.")?;
        let conn = surface
            .drm_output
            .with_compositor(|c| c.surface().current_connectors().into_iter().next())
            .ok_or("That screen isn't connected.")?;
        let drm = device.drm_output_manager.device();
        // the link as the kernel has it now (left by the sign-in screen, another session, or this one)
        let props = drm.get_properties(conn).map_err(|e| e.to_string())?;
        let (handles, values) = props.as_props_and_values();
        let (mut link, mut meta_h, mut space_h, mut bpc_h) = (Link::default(), None, None, None);
        for (h, v) in handles.iter().zip(values.iter()) {
            let Ok(info) = drm.get_property(*h) else { continue };
            match info.name().to_str() {
                Ok("Colorspace") => {
                    let named = |want: &str| match info.value_type() {
                        property::ValueType::Enum(e) => e.values().1.iter().find(|x| x.name().to_str() == Ok(want)).map(|x| x.value()),
                        _ => None,
                    };
                    if let Some(default) = named("Default") {
                        link.colorspace = Some((*v, default, named("BT2020_RGB")));
                        space_h = Some(*h);
                    }
                }
                Ok("HDR_OUTPUT_METADATA") => {
                    link.meta = Some((*v != 0).then(|| drm.get_property_blob(*v).unwrap_or_default()));
                    meta_h = Some(*h);
                }
                Ok("max bpc") => {
                    let max = match info.value_type() {
                        property::ValueType::UnsignedRange(_, max) => max,
                        _ => *v,
                    };
                    link.bpc = Some((*v, max));
                    bpc_h = Some(*h);
                }
                _ => {}
            }
        }
        let plan = link_plan(&link, hdr, crate::displays::profile(output).is_some())?;
        if plan.is_empty() {
            return Ok(false);
        }
        let mut blob = None;
        let mut writes = Vec::new();
        for set in &plan {
            match *set {
                LinkSet::Meta(on) => {
                    let value = if on {
                        match drm.create_property_blob(&hdr_metadata()).map_err(|e| format!("The screen didn't take HDR ({e})."))? {
                            property::Value::Blob(b) => b,
                            _ => 0,
                        }
                    } else {
                        0
                    };
                    blob = Some(value);
                    writes.extend(meta_h.map(|h| (h, value)));
                }
                LinkSet::Colorspace(v) => writes.extend(space_h.map(|h| (h, v))),
                LinkSet::Bpc(v) => writes.extend(bpc_h.map(|h| (h, v))),
            }
        }
        let done = if drm.is_atomic() {
            let mut req = AtomicModeReq::new();
            for (h, v) in &writes {
                req.add_property(conn, *h, property::Value::UnsignedRange(*v));
            }
            drm.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, req)
        } else {
            // (no atomic modesetting: one at a time, the metadata first, so a screen that won't take it is left as it
            // was rather than in BT.2020 without HDR)
            writes.iter().try_for_each(|(h, v)| drm.set_property(conn, *h, *v))
        };
        if let Err(e) = done {
            if let Some(b) = blob.filter(|b| *b != 0) {
                if !drm.is_atomic()
                    && let Some(h) = meta_h
                {
                    let _ = drm.set_property(conn, h, 0);
                }
                let _ = drm.destroy_property_blob(b);
            }
            return Err(if hdr { format!("The screen didn't take HDR ({e}).") } else { format!("The screen's connection didn't take it ({e}).") });
        }
        // (each change made a kernel blob that was never freed: the one it replaces is freed now)
        if let Some(blob) = blob {
            let key: u32 = conn.into();
            if let Some(old) = BLOBS.with(|b| b.borrow_mut().insert(("hdr", key), blob))
                && old != 0
                && old != blob
            {
                let _ = drm.destroy_property_blob(old);
            }
        }
        Ok(true)
    }

    /// Every screen's gamma (night light's warmth, turned over for inverted colours; with a colour profile, the
    /// screen's own response and its calibration: displays.rs, icc.rs) and colour matrix (colour filters), where the
    /// hardware has them; and its link's bits a colour (10 while it has a profile, so the converted colours don't
    /// band).
    fn colour(&mut self) {
        use smithay::reexports::drm::control::Device as _;
        // (while another session has the card nothing here would take, and a hardware profile that failed would be
        // given up on for good: it is all done again when this session is back in front, settle_screens)
        if !self.session.is_active() {
            return;
        }
        // night light steps aside while someone judges colour, if Settings says so
        let warmth = if crate::displays::night_paused() { [1.0; 3] } else { self.warmth };
        for device in self.backends.values() {
            let drm = device.drm_output_manager.device();
            for (crtc, surf) in device.surfaces.iter() {
                // an HDR screen's signal is PQ: night light and inverted colours would bend it out of shape
                let hdr = crate::displays::hdr_sdr(&surf.output).is_some();
                let profile = crate::displays::profile(&surf.output);
                // (the driver's own choice is left alone otherwise: it may be higher already. Written only if it
                // isn't 10 already: a change of bits is a modeset, and this runs with every step of night light)
                if !hdr && profile.is_some() {
                    let _ = self.settle_link(&surf.output, false);
                }
                let key: u32 = (*crtc).into();
                // the profile in the display hardware (degamma → matrix → gamma) while the screen needs nothing else of
                // the colour pass (render_surface decides: `hw_colour_choice`); if the hardware won't, the pass again
                if crate::displays::hw_colour(&surf.output) {
                    if let Some(p) = profile.as_ref().filter(|_| !hdr)
                        && hw_profile(drm, *crtc, p, warmth)
                    {
                        continue;
                    }
                    warn!("The screen's colour profile couldn't be put in its hardware: the colour pass does it");
                    let st = crate::displays::hw_state(&surf.output);
                    st.on.set(false);
                    st.capable.set(Some(false));
                }
                // off the hardware path (never on it, turned off, or it failed): its degamma curve goes too. The legacy
                // ramp below replaces the gamma curve and the matrix is set below, but nothing else touches DEGAMMA_LUT,
                // and a profile's sRGB-to-linear curve left there would bend every colour on the screen.
                clear_degamma(drm, *crtc);
                if let Ok(info) = drm.get_crtc(*crtc) {
                    let n = info.gamma_length() as usize;
                    if n >= 2 {
                        let ramp = |ch: usize, k: f64| -> Vec<u16> {
                            if let Some(p) = profile.as_ref().filter(|_| !hdr) {
                                let mut lut = p.lut(ch, n, k);
                                if self.filter.invert {
                                    lut.reverse();
                                }
                                return lut;
                            }
                            (0..n)
                                .map(|i| {
                                    let v = i as f64 / (n - 1) as f64;
                                    let v = if self.filter.invert && !hdr { 1.0 - v } else { v };
                                    (v * if hdr { 1.0 } else { k } * 65535.0).round() as u16
                                })
                                .collect()
                        };
                        let (r, g, b) = (ramp(0, warmth[0]), ramp(1, warmth[1]), ramp(2, warmth[2]));
                        if let Err(err) = drm.set_gamma(*crtc, &r, &g, &b) {
                            warn!("The screen's gamma couldn't be set: {err}");
                        }
                        // (the legacy ramp took the hardware path's gamma away, and clear_degamma its degamma: their blobs go)
                        for kind in ["hw-degamma", "hw-gamma"] {
                            if let Some(old) = BLOBS.with(|b| b.borrow_mut().remove(&(kind, key)))
                                && old != 0
                            {
                                let _ = drm.destroy_property_blob(old);
                            }
                        }
                    }
                }
                let ctm = drm.get_properties(*crtc).ok().and_then(|props| {
                    props.into_iter().find_map(|(h, _)| {
                        let info = drm.get_property(h).ok()?;
                        (info.name().to_str() == Ok("CTM")).then_some(h)
                    })
                });
                let Some(ctm) = ctm else {
                    if self.filter.matrix.is_some() {
                        warn!("This screen has no colour matrix: colour filters can't be shown on it");
                    }
                    continue;
                };
                let value = match self.filter.matrix {
                    Some(m) => {
                        // S31.32 sign-magnitude, row by row (struct drm_color_ctm)
                        let fixed: [u64; 9] = std::array::from_fn(|i| {
                            let v = m[i];
                            ((v.abs() * 4294967296.0) as u64 & !(1 << 63)) | if v < 0.0 { 1 << 63 } else { 0 }
                        });
                        match drm.create_property_blob(&fixed) {
                            Ok(smithay::reexports::drm::control::property::Value::Blob(id)) => id,
                            _ => continue,
                        }
                    }
                    None => 0,
                };
                if let Err(err) = drm.set_property(*crtc, ctm, value) {
                    warn!("The screen's colour matrix couldn't be set: {err}");
                    if value != 0 {
                        let _ = drm.destroy_property_blob(value);
                    }
                    continue;
                }
                // (every warmth or filter change made a blob that was never freed: the one replaced is freed now)
                if let Some(old) = BLOBS.with(|b| b.borrow_mut().insert(("ctm", key), value))
                    && old != 0
                    && old != value
                {
                    let _ = drm.destroy_property_blob(old);
                }
            }
        }
    }
}

/// A CRTC's degamma curve taken off (if it has one, and it's set), and the blob it was freed.
fn clear_degamma<D: smithay::reexports::drm::control::Device>(drm: &D, crtc: crtc::Handle) {
    let Ok(props) = drm.get_properties(crtc) else { return };
    let degamma = props.into_iter().find_map(|(h, v)| {
        let info = drm.get_property(h).ok()?;
        (info.name().to_str() == Ok("DEGAMMA_LUT")).then_some((h, v))
    });
    if let Some((h, v)) = degamma
        && v != 0
        && let Err(err) = drm.set_property(crtc, h, 0)
    {
        warn!("The screen's degamma curve couldn't be taken off: {err}");
        return;
    }
    let key: u32 = crtc.into();
    if let Some(old) = BLOBS.with(|b| b.borrow_mut().remove(&("hw-degamma", key)))
        && old != 0
    {
        let _ = drm.destroy_property_blob(old);
    }
}

/// What a CRTC offers for the hardware colour path: its degamma, matrix and gamma properties and the two curves'
/// sizes (only sizes `lut_blob` can make). None when any is missing.
struct HwProps {
    degamma: smithay::reexports::drm::control::property::Handle,
    degamma_size: usize,
    ctm: smithay::reexports::drm::control::property::Handle,
    gamma: smithay::reexports::drm::control::property::Handle,
    gamma_size: usize,
}

fn hw_props<D: smithay::reexports::drm::control::Device>(drm: &D, crtc: crtc::Handle) -> Option<HwProps> {
    let props = drm.get_properties(crtc).ok()?;
    let mut found: HashMap<String, (smithay::reexports::drm::control::property::Handle, u64)> = HashMap::new();
    for (h, v) in props {
        if let Ok(info) = drm.get_property(h)
            && let Ok(name) = info.name().to_str()
        {
            found.insert(name.to_string(), (h, v));
        }
    }
    let size = |name: &str| found.get(name).map(|(_, v)| *v as usize).filter(|n| LUT_SIZES.contains(n));
    Some(HwProps {
        degamma: found.get("DEGAMMA_LUT")?.0,
        degamma_size: size("DEGAMMA_LUT_SIZE")?,
        ctm: found.get("CTM")?.0,
        gamma: found.get("GAMMA_LUT")?.0,
        gamma_size: size("GAMMA_LUT_SIZE")?,
    })
}

/// The curve sizes drivers offer (AMD 4096; Intel 33, 129, 1024, 262145 is left to the pass).
const LUT_SIZES: [usize; 7] = [4096, 2048, 1024, 512, 256, 129, 33];

fn lut_blob_n<D: smithay::reexports::drm::control::Device, const N: usize>(drm: &D, entries: &[[u16; 3]]) -> Option<u64> {
    // struct drm_color_lut: red, green, blue, reserved
    let mut table: Box<[[u16; 4]; N]> = Box::new([[0; 4]; N]);
    for (i, e) in entries.iter().enumerate().take(N) {
        table[i] = [e[0], e[1], e[2], 0];
    }
    match drm.create_property_blob(&*table) {
        Ok(smithay::reexports::drm::control::property::Value::Blob(id)) => Some(id),
        _ => None,
    }
}

fn lut_blob<D: smithay::reexports::drm::control::Device>(drm: &D, entries: &[[u16; 3]]) -> Option<u64> {
    match entries.len() {
        4096 => lut_blob_n::<D, 4096>(drm, entries),
        2048 => lut_blob_n::<D, 2048>(drm, entries),
        1024 => lut_blob_n::<D, 1024>(drm, entries),
        512 => lut_blob_n::<D, 512>(drm, entries),
        256 => lut_blob_n::<D, 256>(drm, entries),
        129 => lut_blob_n::<D, 129>(drm, entries),
        33 => lut_blob_n::<D, 33>(drm, entries),
        _ => None,
    }
}

/// S31.32 sign-magnitude, as struct drm_color_ctm wants
fn s31_32(v: f64) -> u64 {
    ((v.abs() * 4294967296.0) as u64 & !(1 << 63)) | if v < 0.0 { 1 << 63 } else { 0 }
}

/// A screen's profile carried out by its display hardware: degamma (sRGB's curve to linear light), the matrix from
/// sRGB to the screen's colours, then the gamma (its own response inverted, the calibration, night light). False
/// when the CRTC can't (a size it doesn't offer, a property refused): what was made is freed, and the colour pass
/// does it instead.
fn hw_profile<D: smithay::reexports::drm::control::Device>(
    drm: &D,
    crtc: crtc::Handle,
    p: &crate::icc::DisplayProfile,
    warmth: [f64; 3],
) -> bool {
    let Some(props) = hw_props(drm, crtc) else {
        return false;
    };
    let degamma: Vec<[u16; 3]> = (0..props.degamma_size)
        .map(|i| {
            let x = (crate::icc::srgb_eotf(i as f64 / (props.degamma_size - 1) as f64) * 65535.0).round().clamp(0.0, 65535.0) as u16;
            [x, x, x]
        })
        .collect();
    let (r, g, b) = (
        p.lut_linear(0, props.gamma_size, warmth[0]),
        p.lut_linear(1, props.gamma_size, warmth[1]),
        p.lut_linear(2, props.gamma_size, warmth[2]),
    );
    let gamma: Vec<[u16; 3]> = (0..props.gamma_size).map(|i| [r[i], g[i], b[i]]).collect();
    let m = p.matrix_from(&crate::icc::Primaries::SRGB);
    let fixed: [u64; 9] = std::array::from_fn(|i| s31_32(m[i / 3][i % 3]));
    let mut made = Vec::new();
    let ctm = match drm.create_property_blob(&fixed) {
        Ok(smithay::reexports::drm::control::property::Value::Blob(id)) => Some(id),
        _ => None,
    };
    for blob in [lut_blob(drm, &degamma), ctm, lut_blob(drm, &gamma)] {
        match blob {
            Some(id) => made.push(id),
            None => {
                for id in made {
                    let _ = drm.destroy_property_blob(id);
                }
                return false;
            }
        }
    }
    let key: u32 = crtc.into();
    let sets = [(props.degamma, made[0], "hw-degamma"), (props.ctm, made[1], "ctm"), (props.gamma, made[2], "hw-gamma")];
    for (i, (prop, value, kind)) in sets.iter().enumerate() {
        if let Err(err) = drm.set_property(crtc, *prop, *value) {
            warn!("The screen's {kind} couldn't be set: {err}");
            for (_, id, _) in &sets[i..] {
                let _ = drm.destroy_property_blob(*id);
            }
            // all or nothing: what was set already is taken off again (half a profile in the hardware, a degamma
            // with no matching gamma, is worse than none), and the colour pass does the whole of it
            for (prop, _, kind) in &sets[..i] {
                let _ = drm.set_property(crtc, *prop, 0);
                if let Some(old) = BLOBS.with(|b| b.borrow_mut().remove(&(*kind, key)))
                    && old != 0
                {
                    let _ = drm.destroy_property_blob(old);
                }
            }
            return false;
        }
        if let Some(old) = BLOBS.with(|b| b.borrow_mut().insert((kind, key), *value))
            && old != 0
            && old != *value
        {
            let _ = drm.destroy_property_blob(old);
        }
    }
    true
}

/// A start-up step that has to work: when it doesn't, why is logged and run_udev returns (the sign-in service sees
/// the session end, and says so), as a session or udev that can't start already did, rather than a panic.
macro_rules! or_quit {
    ($e:expr, $what:literal) => {
        match $e {
            Ok(v) => v,
            Err(err) => {
                error!(?err, $what);
                return;
            }
        }
    };
}

pub fn run_udev() {
    let mut event_loop = or_quit!(EventLoop::try_new(), "The event loop couldn't be made");
    let display = or_quit!(Display::new(), "The Wayland display couldn't be made");
    let mut display_handle = display.handle();

    /*
     * Initialize session
     */
    let (session, notifier) = match LibSeatSession::new() {
        Ok(ret) => ret,
        Err(err) => {
            error!("Could not initialize a session: {}", err);
            return;
        }
    };

    /*
     * Initialize the compositor
     */
    let primary_gpu = if let Ok(var) = std::env::var("HUGINN_DRM_DEVICE") {
        or_quit!(DrmNode::from_path(var), "HUGINN_DRM_DEVICE isn't a graphics card")
    } else {
        let found = primary_gpu(session.seat())
            .ok()
            .flatten()
            .and_then(|x| DrmNode::from_path(x).ok()?.node_with_type(NodeType::Render)?.ok())
            .or_else(|| all_gpus(session.seat()).ok()?.into_iter().find_map(|x| DrmNode::from_path(x).ok()));
        match found {
            Some(gpu) => gpu,
            None => {
                error!("No graphics card to draw with");
                return;
            }
        }
    };
    info!("Using {} as primary gpu.", primary_gpu);

    let gpus = GpuManager::new(GbmGlesBackend::with_factory(|display| {
        let context = EGLContext::new_with_priority(display, ContextPriority::RealTime)?;
        let mut capabilities = unsafe { GlesRenderer::supported_capabilities(&context)? };
        if std::env::var("HUGINN_GLES_DISABLE_INSTANCING").is_ok() {
            capabilities.retain(|capability| *capability != Capability::Instancing);
        }
        Ok(unsafe { GlesRenderer::with_capabilities(context, capabilities)? })
    }));
    let gpus = or_quit!(gpus, "The graphics cards couldn't be set up");

    let data = UdevData {
        dh: display_handle.clone(),
        dmabuf_state: None,
        syncobj_state: None,
        session,
        primary_gpu,
        gpus,
        backends: HashMap::new(),
        gone_leases: HashMap::new(),
        pointer_image: crate::cursor::Cursor::load(),
        wake_wanted: false,
        pointer_images: Vec::new(),
        pointer_element: PointerElement::default(),
        #[cfg(feature = "debug")]
        fps_texture: None,
        debug_flags: DebugFlags::empty(),
        keyboards: Vec::new(),
        pointers: Vec::new(),
        warmth: [1.0; 3],
        filter: Default::default(),
    };
    let mut state = HuginnState::init(display, event_loop.handle(), data, true);

    /*
     * Initialize the udev backend
     */
    let udev_backend = match UdevBackend::new(&state.seat_name) {
        Ok(ret) => ret,
        Err(err) => {
            error!(error = ?err, "Failed to initialize udev backend");
            return;
        }
    };

    /*
     * Initialize libinput backend
     */
    let mut libinput_context = Libinput::new_with_udev::<LibinputSessionInterface<LibSeatSession>>(
        state.backend_data.session.clone().into(),
    );
    or_quit!(libinput_context.udev_assign_seat(&state.seat_name), "The keyboard and pointer couldn't be found for this seat");
    // Started behind the sign-in screen (Huginn's sign-in starts a session on its own terminal and switches to it
    // once it's ready): the keyboard and pointer can't be opened yet, and libinput doesn't try them again by itself
    // (resume() does nothing unless it was suspended), so the desktop came up with no keyboard or pointer. Suspended
    // now, the switch's resume opens them all.
    if !state.backend_data.session.is_active() {
        info!("starting behind another session: input waits for the switch to this one");
        libinput_context.suspend();
    }
    let libinput_backend = LibinputInputBackend::new(libinput_context.clone());

    /*
     * Bind all our objects that get driven by the event loop
     */
    let input_source = event_loop
        .handle()
        .insert_source(libinput_backend, move |mut event, _, data| {
            let dh = data.backend_data.dh.clone();
            if let InputEvent::DeviceAdded { device } = &mut event {
                if device.has_capability(DeviceCapability::Keyboard) {
                    if let Some(led_state) = data.seat.get_keyboard().map(|keyboard| keyboard.led_state()) {
                        device.led_update(led_state.into());
                    }
                    data.backend_data.keyboards.push(device.clone());
                }
                if device.has_capability(DeviceCapability::Pointer) {
                    crate::input::restore(device);
                    data.backend_data.pointers.push(device.clone());
                }
            } else if let InputEvent::DeviceRemoved { ref device } = event {
                data.backend_data.keyboards.retain(|item| item != device);
                data.backend_data.pointers.retain(|item| item != device);
            }

            data.backend_data.wake_wanted = true;
            data.process_input_event(&dh, event)
        })
        .map_err(|e| e.error);
    or_quit!(input_source, "Input couldn't be listened to");

    let session_events = event_loop
        .handle()
        .insert_source(notifier, move |event, &mut (), data| match event {
            SessionEvent::PauseSession => {
                libinput_context.suspend();
                info!("pausing session");

                for backend in data.backend_data.backends.values_mut() {
                    backend.drm_output_manager.pause();
                    backend.active_leases.clear();
                    if let Some(lease_global) = backend.leasing_global.as_mut() {
                        lease_global.suspend();
                    }
                }
            }
            SessionEvent::ActivateSession => {
                info!("resuming session");

                if let Err(err) = libinput_context.resume() {
                    error!("Failed to resume libinput context: {:?}", err);
                }
                let mut waiting = Vec::new();
                for (node, backend) in data
                    .backend_data
                    .backends
                    .iter_mut()
                    .map(|(handle, backend)| (*handle, backend))
                {
                    // if we do not care about flicking (caused by modesetting) we could just
                    // pass true for disable connectors here. this would make sure our drm
                    // device is in a known state (all connectors and planes disabled).
                    // but for demonstration we choose a more optimistic path by leaving the
                    // state as is and assume it will just work. If this assumption fails
                    // we will try to reset the state when trying to queue a frame.
                    // (coming back to the computer is the worst moment for a panic: a card that won't take it as it
                    // was is tried again with every screen off first, and failing that, logged; the frames to come
                    // reset what they can)
                    let activated = backend.drm_output_manager.lock().activate(false);
                    if let Err(err) = activated {
                        warn!(?err, "The graphics card wouldn't come back as it was: trying with the screens reset");
                        if let Err(err) = backend.drm_output_manager.lock().activate(true) {
                            error!(?err, "The graphics card wouldn't come back");
                        }
                    }
                    // In front for the first time (started behind the sign-in screen): the card is ours now. Its
                    // state isn't reset: the sign-in screen's last picture stays on the screen until our first frame
                    // replaces it (a state that won't take is reset then, in render_surface).
                    waiting.extend(backend.waiting.drain(..).map(|w| (node, w)));
                    if let Some(lease_global) = backend.leasing_global.as_mut() {
                        lease_global.resume::<HuginnState<UdevData>>();
                    }
                    data.handle
                        .insert_idle(move |data| data.render(node, None, data.clock.now()));
                }
                for (node, w) in waiting {
                    data.build_output(node, &w.connector, w.crtc, w.mode, w.output, w.global);
                }
                // the card was someone else's until now (the sign-in screen, another session, a text console): each
                // screen's HDR, colour profile, bits, night light and filters put back as this desktop has them
                data.settle_screens();
                // coming to the front is someone at the computer: the idle time (the screen lock, the screen going
                // off) counts from now, not from a session started behind the sign-in screen minutes ago
                data.touched();
            }
        })
        .map_err(|e| e.error);
    or_quit!(session_events, "The session's events couldn't be listened to");

    // We try to initialize the primary node before others to make sure
    // any display only node can fall back to the primary node for rendering
    let primary_node = primary_gpu
        .node_with_type(NodeType::Primary)
        .and_then(|node| node.ok());
    let primary_device = udev_backend.device_list().find(|(device_id, _)| {
        primary_node
            .map(|primary_node| *device_id == primary_node.dev_id())
            .unwrap_or(false)
            || *device_id == primary_gpu.dev_id()
    });

    if let Some((device_id, path)) = primary_device {
        let node = or_quit!(DrmNode::from_dev_id(device_id), "The main graphics card couldn't be named");
        or_quit!(state.device_added(node, path), "The main graphics card couldn't be set up");
    }

    let primary_device_id = primary_device.map(|(device_id, _)| device_id);
    // Started behind the sign-in screen: nothing is drawn until the session is in front, but apps are told to carry
    // on drawing (their frame callbacks, twenty times a second), so the desktop is drawn in full by the time it's
    // shown, rather than stopping at its first picture.
    let hidden_frames = event_loop
        .handle()
        .insert_source(Timer::from_duration(Duration::from_millis(50)), |_, _, data| {
            if data.backend_data.session.is_active() || data.backend_data.backends.values().all(|b| b.waiting.is_empty()) {
                return TimeoutAction::Drop;
            }
            data.frames_while_hidden();
            TimeoutAction::ToDuration(Duration::from_millis(50))
        })
        .map_err(|e| e.error);
    or_quit!(hidden_frames, "Frames while hidden couldn't be scheduled");
    for (device_id, path) in udev_backend.device_list() {
        if Some(device_id) == primary_device_id {
            continue;
        }

        if let Err(err) = DrmNode::from_dev_id(device_id)
            .map_err(DeviceAddError::DrmNode)
            .and_then(|node| state.device_added(node, path))
        {
            error!("Skipping device {device_id}: {err}");
        }
    }
    let shm_formats = or_quit!(state.backend_data.gpus.single_renderer(&primary_gpu), "The main graphics card can't draw").shm_formats();
    state.shm_state.update_formats(shm_formats);

    #[cfg_attr(not(feature = "debug"), allow(unused_mut))]
    let mut renderer = or_quit!(state.backend_data.gpus.single_renderer(&primary_gpu), "The main graphics card can't draw");

    #[cfg(feature = "debug")]
    {
        #[allow(deprecated)]
        let fps_image =
            image::io::Reader::with_format(std::io::Cursor::new(FPS_NUMBERS_PNG), image::ImageFormat::Png)
                .decode()
                .unwrap();
        let fps_texture = renderer
            .import_memory(
                &fps_image.to_rgba8(),
                Fourcc::Abgr8888,
                (fps_image.width() as i32, fps_image.height() as i32).into(),
                false,
            )
            .expect("Unable to upload FPS texture");

        for backend in state.backend_data.backends.values_mut() {
            for surface in backend.surfaces.values_mut() {
                surface.fps_element = Some(FpsElement::new(fps_texture.clone()));
            }
        }
        state.backend_data.fps_texture = Some(fps_texture);
    }

    // (no wl_drm, EGL_WL_bind_wayland_display: apps' GPU buffers come through linux-dmabuf, below; Cargo.toml)
    // init dmabuf support with format list from our primary gpu
    let dmabuf_formats = renderer.dmabuf_formats();
    let default_feedback = or_quit!(DmabufFeedbackBuilder::new(primary_gpu.dev_id(), dmabuf_formats).build(), "The graphics buffers' formats couldn't be described");
    let mut dmabuf_state = DmabufState::new();
    let global = dmabuf_state
        .create_global_with_default_feedback::<HuginnState<UdevData>>(&display_handle, &default_feedback);
    state.backend_data.dmabuf_state = Some((dmabuf_state, global));

    let gpus = &mut state.backend_data.gpus;
    state
        .backend_data
        .backends
        .iter_mut()
        .for_each(|(node, backend_data)| {
            // Update the per drm surface dmabuf feedback
            backend_data.surfaces.values_mut().for_each(|surface_data| {
                surface_data.dmabuf_feedback = surface_data.dmabuf_feedback.take().or_else(|| {
                    surface_data.drm_output.with_compositor(|compositor| {
                        get_surface_dmabuf_feedback(
                            primary_gpu,
                            surface_data.render_node,
                            *node,
                            gpus,
                            compositor.surface(),
                        )
                    })
                });
            });
        });

    // Expose syncobj protocol if supported by primary GPU
    if let Some(primary_node) = state
        .backend_data
        .primary_gpu
        .node_with_type(NodeType::Primary)
        .and_then(|x| x.ok())
        && let Some(backend) = state.backend_data.backends.get(&primary_node)
    {
        let import_device = backend.drm_output_manager.device().device_fd().clone();
        if supports_syncobj_eventfd(&import_device) {
            let syncobj_state = DrmSyncobjState::new::<HuginnState<UdevData>>(&display_handle, import_device);
            state.backend_data.syncobj_state = Some(syncobj_state);
        }
    }

    let udev_events = event_loop
        .handle()
        .insert_source(udev_backend, move |event, _, data| match event {
            UdevEvent::Added { device_id, path } => {
                if let Err(err) = DrmNode::from_dev_id(device_id)
                    .map_err(DeviceAddError::DrmNode)
                    .and_then(|node| data.device_added(node, &path))
                {
                    error!("Skipping device {device_id}: {err}");
                }
            }
            UdevEvent::Changed { device_id } => {
                if let Ok(node) = DrmNode::from_dev_id(device_id) {
                    data.device_changed(node)
                }
            }
            UdevEvent::Removed { device_id } => {
                if let Ok(node) = DrmNode::from_dev_id(device_id) {
                    data.device_removed(node)
                }
            }
        })
        .map_err(|e| e.error);
    or_quit!(udev_events, "Graphics cards coming and going couldn't be listened to");

    /*
     * Start XWayland if supported
     */
    #[cfg(feature = "xwayland")]
    state.huginn_start();
    state.start_xwayland();

    #[cfg(feature = "libei")]
    crate::libei::listen_eis(&event_loop.handle());

    /*
     * And run our loop
     */

    // A panic anywhere in the loop (drawing, input, a timer) skips what it was doing and everything is drawn again;
    // three in a minute and the session ends as before (guard.rs).
    let mut strikes = crate::guard::Strikes::new(3, Duration::from_secs(60));
    while state.running.load(Ordering::SeqCst) && !crate::keep::ending() {
        let round = crate::guard::catch(&mut strikes, || event_loop.dispatch(Some(Duration::from_millis(16)), &mut state));
        let result = match round {
            Ok(result) => result,
            Err(said) => {
                error!("A panic in the compositor ({said}): skipped, and the screens drawn again");
                state.draw_all_again();
                Ok(())
            }
        };
        // (an app whose request panicked was disconnected: its windows are gone from the screens)
        if std::mem::take(&mut state.app_panicked) {
            state.draw_all_again();
        }
        if result.is_err() {
            state.running.store(false, Ordering::SeqCst);
        } else {
            if state.backend_data.wake_wanted {
                state.backend_data.wake_wanted = false;
                state.wake_resting();
            }
            state.space.refresh();
            state.popups.cleanup();
            // (a client gone as it was written to: logged, not the session's end)
            if let Err(err) = display_handle.flush_clients() {
                warn!(?err, "Flushing to clients failed");
            }
        }
    }
    state.last_save();
}

/// How long one refresh of a mode takes (its rate in millihertz). A screen that says 0 Hz, or something absurd (a
/// broken EDID, a virtual connector), is taken as 60 Hz: dividing by it ended the session on every quiet frame.
pub fn frame_time(mhz: i32) -> Duration {
    let mhz = if (1_000..=1_000_000).contains(&mhz) { mhz } else { 60_000 };
    Duration::from_nanos(1_000_000_000_000 / mhz as u64)
}

/// A screen with nothing new to draw for this many refreshes in a row rests (about half a second at 144 Hz).
const RESTING_AFTER: u32 = 72;
/// How often a resting screen looks for something new by itself (a commit or input wakes it at once).
const RESTING_POLL: Duration = Duration::from_millis(100);

impl HuginnState<UdevData> {
    /// After a panic: every screen woken and drawn again, once this round is over (guard.rs).
    fn draw_all_again(&mut self) {
        let nodes: Vec<DrmNode> = self.backend_data.backends.keys().copied().collect();
        self.handle.insert_idle(move |data| {
            data.wake_resting();
            for node in nodes {
                data.render(node, None, data.clock.now());
            }
        });
    }

    /// Something happened: screens that were resting draw at once, and every screen counts its quiet frames afresh.
    fn wake_resting(&mut self) {
        let mut woken = Vec::new();
        for (node, device) in self.backend_data.backends.iter_mut() {
            for (crtc, surface) in device.surfaces.iter_mut() {
                surface.idle_frames = 0;
                if let Some(token) = surface.parked.take() {
                    self.handle.remove(token);
                    woken.push((*node, *crtc));
                }
            }
        }
        let now = self.clock.now();
        for (node, crtc) in woken {
            self.render(node, Some(crtc), now);
        }
    }
}

impl DrmLeaseHandler for HuginnState<UdevData> {
    fn drm_lease_state(&mut self, node: DrmNode) -> &mut DrmLeaseState {
        // A card unplugged: a client that held its lease objects lets go of them later (Smithay asks then), and that
        // ended the session. Its leasing is kept for them (device_removed).
        let data = &mut self.backend_data;
        match data.backends.get_mut(&node).and_then(|b| b.leasing_global.as_mut()) {
            Some(state) => state,
            None => data
                .gone_leases
                .get_mut(&node)
                .unwrap_or_else(|| panic!("no leasing for graphics card {node}, now or before")),
        }
    }

    fn lease_request(
        &mut self,
        node: DrmNode,
        request: DrmLeaseRequest,
    ) -> Result<DrmLeaseBuilder, LeaseRejected> {
        let backend = self
            .backend_data
            .backends
            .get(&node)
            .ok_or(LeaseRejected::default())?;

        let drm_device = backend.drm_output_manager.device();
        let mut builder = DrmLeaseBuilder::new(drm_device);
        for conn in request.connectors {
            if let Some((_, crtc)) = backend
                .non_desktop_connectors
                .iter()
                .find(|(handle, _)| *handle == conn)
            {
                builder.add_connector(conn);
                builder.add_crtc(*crtc);
                let planes = drm_device.planes(crtc).map_err(LeaseRejected::with_cause)?;
                let (primary_plane, primary_plane_claim) = planes
                    .primary
                    .iter()
                    .find_map(|plane| {
                        drm_device
                            .claim_plane(plane.handle, *crtc)
                            .map(|claim| (plane, claim))
                    })
                    .ok_or_else(LeaseRejected::default)?;
                builder.add_plane(primary_plane.handle, primary_plane_claim);
                if let Some((cursor, claim)) = planes.cursor.iter().find_map(|plane| {
                    drm_device
                        .claim_plane(plane.handle, *crtc)
                        .map(|claim| (plane, claim))
                }) {
                    builder.add_plane(cursor.handle, claim);
                }
            } else {
                tracing::warn!(?conn, "Lease requested for desktop connector, denying request");
                return Err(LeaseRejected::default());
            }
        }

        Ok(builder)
    }

    fn new_active_lease(&mut self, node: DrmNode, lease: DrmLease) {
        // (a graphics card unplugged while a VR headset's lease was on its way: the lease just ends)
        let Some(backend) = self.backend_data.backends.get_mut(&node) else {
            return;
        };
        backend.active_leases.push(lease);
    }

    fn lease_destroyed(&mut self, node: DrmNode, lease: u32) {
        let Some(backend) = self.backend_data.backends.get_mut(&node) else {
            return;
        };
        backend.active_leases.retain(|l| l.id() != lease);
    }
}

impl DrmSyncobjHandler for HuginnState<UdevData> {
    fn drm_syncobj_state(&mut self) -> Option<&mut DrmSyncobjState> {
        self.backend_data.syncobj_state.as_mut()
    }
}

pub type RenderSurface = GbmBufferedSurface<GbmAllocator<DrmDeviceFd>, Option<OutputPresentationFeedback>>;

pub type GbmDrmCompositor = DrmCompositor<
    GbmAllocator<DrmDeviceFd>,
    GbmDevice<DrmDeviceFd>,
    Option<OutputPresentationFeedback>,
    DrmDeviceFd,
>;

/// HDR metadata (struct hdr_output_metadata): PQ, BT.2020 primaries, D65, 1000 nits peak (what most HDR screens take).
fn hdr_metadata() -> [u8; 32] {
    let mut m = [0u8; 32];
    let put = |m: &mut [u8; 32], at: usize, v: u16| m[at..at + 2].copy_from_slice(&v.to_le_bytes());
    // u32 metadata_type = 0 (static, type 1); then the infoframe: eotf 2 (SMPTE ST 2084), type 0
    m[4] = 2;
    m[5] = 0;
    for (i, (x, y)) in [(35400u16, 14600u16), (8500, 39850), (6550, 2300)].iter().enumerate() {
        put(&mut m, 6 + i * 4, *x);
        put(&mut m, 8 + i * 4, *y);
    }
    put(&mut m, 18, 15635); // white point x, y (0.00002 units)
    put(&mut m, 20, 16450);
    put(&mut m, 22, 1000); // max mastering luminance, nits
    put(&mut m, 24, 50); // min, 0.0001 nits
    put(&mut m, 26, 1000); // max content light level
    put(&mut m, 28, 400); // max frame-average light level
    m
}

/// A screen's link as the kernel has it (None: the connector hasn't that property).
#[derive(Clone, Debug, Default, PartialEq)]
struct Link {
    /// "Colorspace": its value now, and the values of Default and BT2020_RGB
    colorspace: Option<(u64, u64, Option<u64>)>,
    /// "HDR_OUTPUT_METADATA": the bytes of the blob set now (None inside: none set)
    meta: Option<Option<Vec<u8>>>,
    /// "max bpc": now, and the most the driver takes
    bpc: Option<(u64, u64)>,
}

/// One connector property to write.
#[derive(Clone, Copy, Debug, PartialEq)]
enum LinkSet {
    /// the HDR metadata (true), or none
    Meta(bool),
    Colorspace(u64),
    Bpc(u64),
}

/// What to write so a link carries what the desktop draws: HDR (BT.2020, the PQ metadata, 10 bits a colour) or SDR
/// (the driver's default colour space, no metadata), and at least 10 bits a colour with a colour profile (so the
/// converted colours don't band). Only what differs: nothing at all when the link is already right, as when the
/// sign-in screen handed over an SDR screen to an SDR desktop. Leaving HDR puts its bits back to 8, as Settings
/// always did; otherwise the driver's bits are left alone.
fn link_plan(now: &Link, hdr: bool, profile: bool) -> Result<Vec<LinkSet>, String> {
    let mut plan = Vec::new();
    let in_hdr = matches!(&now.meta, Some(Some(_)));
    let Some((space, default, bt2020)) = now.colorspace else {
        return if hdr { Err("This connection has no colour space to set.".into()) } else { Ok(plan) };
    };
    if hdr {
        let bt2020 = bt2020.ok_or("This connection can't carry BT.2020 colours.")?;
        let meta = now.meta.as_ref().ok_or("This connection can't carry HDR metadata.")?;
        if meta.as_deref() != Some(&hdr_metadata()[..]) {
            plan.push(LinkSet::Meta(true));
        }
        if space != bt2020 {
            plan.push(LinkSet::Colorspace(bt2020));
        }
    } else {
        if in_hdr {
            plan.push(LinkSet::Meta(false));
        }
        if space != default {
            plan.push(LinkSet::Colorspace(default));
        }
    }
    if let Some((bits, max)) = now.bpc {
        let want = if hdr {
            Some(10)
        } else if profile {
            (bits < 10).then_some(10)
        } else {
            in_hdr.then_some(8)
        };
        if let Some(want) = want.map(|w: u64| w.min(max))
            && want != bits
        {
            plan.push(LinkSet::Bpc(want));
        }
    }
    Ok(plan)
}

thread_local! {
    /// The property blobs in use now (HDR metadata by connector, colour matrices by CRTC), freed when replaced.
    static BLOBS: std::cell::RefCell<HashMap<(&'static str, u32), u64>> = std::cell::RefCell::new(HashMap::new());
    /// How many times in a row each screen (by its CRTC) has failed to be set up (build_output).
    static BUILD_TRIES: std::cell::RefCell<HashMap<crtc::Handle, u32>> = std::cell::RefCell::new(HashMap::new());
}

struct SurfaceData {
    dh: DisplayHandle,
    device_id: DrmNode,
    render_node: Option<DrmNode>,
    output: Output,
    global: Option<GlobalId>,
    drm_output: DrmOutput<
        GbmAllocator<DrmDeviceFd>,
        GbmFramebufferExporter<DrmDeviceFd>,
        Option<OutputPresentationFeedback>,
        DrmDeviceFd,
    >,
    disable_direct_scanout: bool,
    #[cfg(feature = "debug")]
    fps: fps_ticker::Fps,
    #[cfg(feature = "debug")]
    fps_element: Option<FpsElement<MultiTexture>>,
    dmabuf_feedback: Option<SurfaceDmabufFeedback>,
    last_presentation_time: Option<Time<Monotonic>>,
    vblank_throttle_timer: Option<RegistrationToken>,
    /// How many times in a row there was nothing new to draw; past RESTING_AFTER the screen rests (see `parked`).
    idle_frames: u32,
    /// Resting: nothing changed for a while, so it looks again only every RESTING_POLL instead of every refresh,
    /// and anything happening (a commit, input) wakes it at once (`wake_resting`).
    parked: Option<RegistrationToken>,
    /// FreeSync / adaptive sync is on for this screen now
    vrr_on: bool,
    /// Switched off (the screen-off timer): nothing is drawn until it's on again.
    blanked: bool,
}

impl Drop for SurfaceData {
    fn drop(&mut self) {
        self.output.leave_all();
        if let Some(global) = self.global.take() {
            self.dh.remove_global::<HuginnState<UdevData>>(global);
        }
    }
}

/// A screen found while this session's terminal wasn't in front (signing in starts the session behind the sign-in
/// screen): its output exists for clients from the start, and it is set up for drawing when the session comes to the
/// front, since nothing about the card's state can be changed until then.
struct Waiting {
    connector: connector::Info,
    crtc: crtc::Handle,
    mode: smithay::reexports::drm::control::Mode,
    output: Output,
    global: GlobalId,
}

struct BackendData {
    surfaces: HashMap<crtc::Handle, SurfaceData>,
    waiting: Vec<Waiting>,
    non_desktop_connectors: Vec<(connector::Handle, crtc::Handle)>,
    leasing_global: Option<DrmLeaseState>,
    active_leases: Vec<DrmLease>,
    drm_output_manager: DrmOutputManager<
        GbmAllocator<DrmDeviceFd>,
        GbmFramebufferExporter<DrmDeviceFd>,
        Option<OutputPresentationFeedback>,
        DrmDeviceFd,
    >,
    drm_scanner: DrmScanner,
    render_node: Option<DrmNode>,
    registration_token: RegistrationToken,
}

#[derive(Debug, thiserror::Error)]
enum DeviceAddError {
    #[error("Failed to open device using libseat: {0}")]
    DeviceOpen(libseat::Error),
    #[error("Failed to initialize drm device: {0}")]
    DrmDevice(DrmError),
    #[error("Failed to initialize gbm device: {0}")]
    GbmDevice(std::io::Error),
    #[error("Failed to access drm node: {0}")]
    DrmNode(CreateDrmNodeError),
    #[error("Failed to add device to GpuManager: {0}")]
    AddNode(egl::Error),
    #[error("Primary GPU is missing")]
    PrimaryGpuMissing,
    #[error("No renderer for the device: {0}")]
    Renderer(String),
}

fn get_surface_dmabuf_feedback(
    primary_gpu: DrmNode,
    render_node: Option<DrmNode>,
    scanout_node: DrmNode,
    gpus: &mut GpuManager<GbmGlesBackend<GlesRenderer, DrmDeviceFd>>,
    surface: &DrmSurface,
) -> Option<SurfaceDmabufFeedback> {
    let primary_formats = gpus.single_renderer(&primary_gpu).ok()?.dmabuf_formats();
    let render_formats = if let Some(render_node) = render_node {
        gpus.single_renderer(&render_node).ok()?.dmabuf_formats()
    } else {
        FormatSet::default()
    };

    let all_render_formats = primary_formats
        .iter()
        .chain(render_formats.iter())
        .copied()
        .collect::<FormatSet>();

    let planes = surface.planes().clone();

    // We limit the scan-out tranche to formats we can also render from
    // so that there is always a fallback render path available in case
    // the supplied buffer can not be scanned out directly
    let planes_formats = surface
        .plane_info()
        .formats
        .iter()
        .copied()
        .chain(planes.overlay.into_iter().flat_map(|p| p.formats))
        .collect::<FormatSet>()
        .intersection(&all_render_formats)
        .copied()
        .collect::<FormatSet>();

    let builder = DmabufFeedbackBuilder::new(primary_gpu.dev_id(), primary_formats);
    let render_feedback = if let Some(render_node) = render_node {
        builder
            .clone()
            .add_preference_tranche(
                render_node.dev_id(),
                zwp_linux_dmabuf_feedback_v1::TrancheFlags::Sampling,
                render_formats.clone(),
                3u32..=6,
            )
            .build()
            .ok()?
    } else {
        builder.clone().build().ok()?
    };

    // (a screen plugged in whose feedback can't be made gets none, as when there's no renderer: not the session's end)
    let scanout_feedback = builder
        .add_preference_tranche(
            surface.device_fd().dev_id().ok()?,
            zwp_linux_dmabuf_feedback_v1::TrancheFlags::Scanout,
            planes_formats,
            4u32..=6,
        )
        .add_preference_tranche(
            scanout_node.dev_id(),
            zwp_linux_dmabuf_feedback_v1::TrancheFlags::Sampling,
            render_formats,
            4u32..=6,
        )
        .build()
        .ok()?;

    Some(SurfaceDmabufFeedback {
        render_feedback,
        scanout_feedback,
    })
}

impl HuginnState<UdevData> {
    fn device_added(&mut self, node: DrmNode, path: &Path) -> Result<(), DeviceAddError> {
        // Try to open the device
        let fd = self
            .backend_data
            .session
            .open(
                path,
                OFlags::RDWR | OFlags::CLOEXEC | OFlags::NOCTTY | OFlags::NONBLOCK,
            )
            .map_err(DeviceAddError::DeviceOpen)?;

        let fd = DrmDeviceFd::new(DeviceFd::from(fd));

        // Started behind the sign-in screen: the card belongs to the sign-in screen until this session is in front,
        // so its state is left alone now and reset then (ActivateSession).
        let in_front = self.backend_data.session.is_active();
        let (drm, notifier) = DrmDevice::new(fd.clone(), in_front).map_err(DeviceAddError::DrmDevice)?;
        let gbm = GbmDevice::new(fd).map_err(DeviceAddError::GbmDevice)?;

        let registration_token = self
            .handle
            .insert_source(
                notifier,
                move |event, metadata, data: &mut HuginnState<_>| match event {
                    DrmEvent::VBlank(crtc) => {
                        profiling::scope!("vblank", &format!("{crtc:?}"));
                        data.frame_finish(node, crtc, metadata);
                    }
                    DrmEvent::Error(error) => {
                        error!("{:?}", error);
                    }
                },
            )
            .unwrap();

        let mut try_initialize_gpu = || {
            let display = unsafe { EGLDisplay::new(gbm.clone()).map_err(DeviceAddError::AddNode)? };
            let egl_device = EGLDevice::device_for_display(&display).map_err(DeviceAddError::AddNode)?;

            // No driver for this GPU (a virtual machine without 3D, "safe graphics", a card Mesa doesn't know):
            // EGL draws in software (llvmpipe) and the screen still works, as it does under KWin. It then has no
            // render node of its own; the device's render node (or the card itself) stands for it.
            let render_node = if egl_device.is_software() {
                warn!(?node, "no GPU driver for this device: drawing in software");
                node.node_with_type(NodeType::Render).and_then(|n| n.ok()).unwrap_or(node)
            } else {
                egl_device.try_get_render_node().ok().flatten().unwrap_or(node)
            };
            self.backend_data
                .gpus
                .as_mut()
                .add_node(render_node, gbm.clone())
                .map_err(DeviceAddError::AddNode)?;

            std::result::Result::<DrmNode, DeviceAddError>::Ok(render_node)
        };

        let render_node = try_initialize_gpu()
            .inspect_err(|err| {
                warn!(?err, "failed to initialize gpu");
            })
            .ok();

        let allocator = render_node
            .is_some()
            .then(|| GbmAllocator::new(gbm.clone(), GbmBufferFlags::RENDERING | GbmBufferFlags::SCANOUT))
            .or_else(|| {
                self.backend_data
                    .backends
                    .get(&self.backend_data.primary_gpu)
                    .or_else(|| {
                        self.backend_data
                            .backends
                            .values()
                            .find(|backend| backend.render_node == Some(self.backend_data.primary_gpu))
                    })
                    .map(|backend| backend.drm_output_manager.allocator().clone())
            })
            .ok_or(DeviceAddError::PrimaryGpuMissing)?;

        let framebuffer_exporter = GbmFramebufferExporter::new(gbm.clone(), render_node.into());

        let color_formats = if std::env::var("HUGINN_DISABLE_10BIT").is_ok() {
            SUPPORTED_FORMATS_8BIT_ONLY
        } else {
            SUPPORTED_FORMATS
        };
        let mut renderer = self
            .backend_data
            .gpus
            .single_renderer(&render_node.unwrap_or(self.backend_data.primary_gpu))
            .map_err(|e| DeviceAddError::Renderer(e.to_string()))?;
        let render_formats = renderer
            .as_mut()
            .egl_context()
            .dmabuf_render_formats()
            .iter()
            .filter(|format| render_node.is_some() || format.modifier == Modifier::Linear)
            .copied()
            .collect::<FormatSet>();

        let drm_output_manager = DrmOutputManager::new(
            drm,
            allocator,
            framebuffer_exporter,
            Some(gbm),
            color_formats.iter().copied(),
            render_formats,
        );

        self.backend_data.backends.insert(
            node,
            BackendData {
                registration_token,
                drm_output_manager,
                drm_scanner: DrmScanner::new(),
                non_desktop_connectors: Vec::new(),
                render_node,
                surfaces: HashMap::new(),
                waiting: Vec::new(),
                leasing_global: DrmLeaseState::new::<HuginnState<UdevData>>(&self.display_handle, &node)
                    .inspect_err(|err| {
                        warn!(?err, "Failed to initialize drm lease global for: {}", node);
                    })
                    .ok(),
                active_leases: Vec::new(),
            },
        );

        self.device_changed(node);

        Ok(())
    }

    fn connector_connected(&mut self, node: DrmNode, connector: connector::Info, crtc: crtc::Handle) {
        let device = if let Some(device) = self.backend_data.backends.get_mut(&node) {
            device
        } else {
            return;
        };

        let output_name = format!("{}-{}", connector.interface().as_str(), connector.interface_id());
        info!(?crtc, "Trying to setup connector {}", output_name,);

        let drm_device = device.drm_output_manager.device();

        let non_desktop = drm_device
            .get_properties(connector.handle())
            .ok()
            .and_then(|props| {
                let (info, value) = props
                    .into_iter()
                    .filter_map(|(handle, value)| {
                        let info = drm_device.get_property(handle).ok()?;

                        Some((info, value))
                    })
                    .find(|(info, _)| info.name().to_str() == Ok("non-desktop"))?;

                info.value_type().convert_value(value).as_boolean()
            })
            .unwrap_or(false);

        let display_info = display_info::for_connector(drm_device, connector.handle());

        let make = display_info
            .as_ref()
            .and_then(|info| info.make())
            .unwrap_or_else(|| "Unknown".into());

        let model = display_info
            .as_ref()
            .and_then(|info| info.model())
            .unwrap_or_else(|| "Unknown".into());

        let serial_number = display_info
            .as_ref()
            .and_then(|info| info.serial())
            .unwrap_or_else(|| "Unknown".into());

        if non_desktop {
            info!("Connector {} is non-desktop, setting up for leasing", output_name);
            device.non_desktop_connectors.push((connector.handle(), crtc));
            if let Some(lease_state) = device.leasing_global.as_mut() {
                lease_state.add_connector::<HuginnState<UdevData>>(
                    connector.handle(),
                    output_name,
                    format!("{make} {model}"),
                );
            }
        } else {
            let mode_id = connector
                .modes()
                .iter()
                .position(|mode| mode.mode_type().contains(ModeTypeFlags::PREFERRED))
                .unwrap_or(0);

            // (a screen whose EDID hasn't come, or is broken, offers no modes at first: indexing an empty list ended
            // the session as the screen was plugged in. It's set up when its modes arrive: Changed, in device_changed.)
            let Some(&first) = connector.modes().get(mode_id) else {
                warn!(output_name, "A screen with no modes yet: waiting for them");
                return;
            };
            let mut drm_mode = first;
            // the screen's own resolution at the fastest refresh it offers: many 144 Hz screens name a 60 Hz mode as
            // the one they prefer (a saved choice from Settings › Displays still wins, below)
            if let Some(fast) = connector
                .modes()
                .iter()
                .filter(|m| m.size() == drm_mode.size() && !m.flags().contains(ModeFlags::INTERLACE))
                .max_by_key(|m| WlMode::from(**m).refresh)
            {
                drm_mode = *fast;
            }

            let (phys_w, phys_h) = connector.size().unwrap_or((0, 0));
            let output = Output::new(
                output_name,
                PhysicalProperties {
                    size: (phys_w as i32, phys_h as i32).into(),
                    subpixel: connector.subpixel().into(),
                    make,
                    model,
                    serial_number,
                },
            );
            // every mode the screen offers (Settings › Displays), and the one it was last set to, if any
            for m in connector.modes() {
                output.add_mode(WlMode::from(*m));
            }
            if let Some(want) = crate::displays::saved_mode(&output) {
                if let Some(m) = crate::displays::pick(&output.modes(), want) {
                    if let Some(d) = connector.modes().iter().find(|d| WlMode::from(**d) == m) {
                        drm_mode = *d;
                    }
                }
            }
            output.user_data().insert_if_missing(|| DrmModes(connector.modes().to_vec()));
            let wl_mode = WlMode::from(drm_mode);
            let global = output.create_global::<HuginnState<UdevData>>(&self.display_handle);

            let x = self
                .space
                .outputs()
                .fold(0, |acc, o| acc + self.space.output_geometry(o).map(|g| g.size.w).unwrap_or(0));
            let position = (x, 0).into();

            output.set_preferred(wl_mode);
            output.change_current_state(Some(wl_mode), None, None, Some(position));
            self.space.map_output(&output, position);

            output.user_data().insert_if_missing(|| UdevOutputId {
                crtc,
                device_id: node,
            });

            if !self.backend_data.session.is_active() {
                info!(name = output.name(), "set up for drawing once this session is in front");
                device.waiting.push(Waiting { connector: connector.clone(), crtc, mode: drm_mode, output: output.clone(), global });
                self.restore_display(&output);
                return;
            }
            self.build_output(node, &connector, crtc, drm_mode, output, global);
        }
    }

    /// This session in front again (or for the first time, after signing in): whoever had the card meanwhile may have
    /// left each screen's link (HDR, colour space, bits a colour) and curves as they wanted them, and while this
    /// session was behind nothing could be set. The link is put back where it differs (a change there can blank the
    /// screen for a moment, so nothing is written when it's right, as when the sign-in screen hands over an SDR
    /// screen); then the curves and colour matrix (never a modeset). A screen whose HDR can't be had again shows SDR,
    /// and Settings › Displays says so.
    fn settle_screens(&mut self) {
        let outputs: Vec<Output> = self
            .backend_data
            .backends
            .values()
            .flat_map(|d| d.surfaces.values().map(|s| s.output.clone()))
            .collect();
        for output in outputs {
            let hdr = crate::displays::hdr_sdr(&output).is_some();
            match self.backend_data.settle_link(&output, hdr) {
                Ok(true) => info!(name = output.name(), hdr, "the screen's connection set as this desktop has it"),
                Ok(false) => {}
                Err(why) if hdr => {
                    warn!(name = output.name(), why, "HDR couldn't be had again: the screen shows SDR");
                    crate::displays::hdr_of(&output).sdr.set(None);
                    let _ = self.backend_data.settle_link(&output, false);
                    self.backend_data.reset_buffers(&output);
                    crate::color::screen_changed(&output);
                }
                Err(why) => warn!(name = output.name(), why, "The screen's connection couldn't be set"),
            }
        }
        self.backend_data.colour();
    }

    /// Frame callbacks for every window and panel on every screen, as if each had just been drawn (see above).
    fn frames_while_hidden(&mut self) {
        let time: Duration = self.clock.now().into();
        let outputs: Vec<Output> = self.space.outputs().cloned().collect();
        for output in &outputs {
            let on = |_: &wl_surface::WlSurface, _: &smithay::wayland::compositor::SurfaceData| Some(output.clone());
            for window in self.space.elements() {
                if self.space.outputs_for_element(window).contains(output) {
                    window.send_frame(output, time, Some(Duration::ZERO), on);
                }
            }
            for layer in smithay::desktop::layer_map_for_output(output).layers() {
                layer.send_frame(output, time, Some(Duration::ZERO), on);
            }
        }
    }

    /// Sets a screen up for drawing (its DRM output and compositor) and starts drawing on it.
    fn build_output(
        &mut self,
        node: DrmNode,
        connector: &connector::Info,
        crtc: crtc::Handle,
        drm_mode: smithay::reexports::drm::control::Mode,
        output: Output,
        global: GlobalId,
    ) {
        // (what couldn't be built comes back here, to be taken away and tried again: below)
        let failed: Option<(Output, GlobalId)> = 'build: {
            let Some(device) = self.backend_data.backends.get_mut(&node) else {
                self.display_handle.remove_global::<HuginnState<UdevData>>(global);
                return;
            };
            let render_node = device.render_node.unwrap_or(self.backend_data.primary_gpu);
            let mut renderer = match self.backend_data.gpus.single_renderer(&render_node) {
                Ok(renderer) => renderer,
                Err(err) => {
                    warn!(?err, "No renderer for a new screen");
                    break 'build Some((output, global));
                }
            };
            let drm_device = device.drm_output_manager.device();

            #[cfg(feature = "debug")]
            let fps_element = self.backend_data.fps_texture.clone().map(FpsElement::new);

            let driver = match drm_device.get_driver() {
                Ok(driver) => driver,
                Err(err) => {
                    warn!("Failed to query drm driver: {}", err);
                    break 'build Some((output, global));
                }
            };

            let mut planes = match drm_device.planes(&crtc) {
                Ok(planes) => planes,
                Err(err) => {
                    warn!("Failed to query crtc planes: {}", err);
                    break 'build Some((output, global));
                }
            };

            // Using an overlay plane on a nvidia card breaks
            if driver.name().to_string_lossy().to_lowercase().contains("nvidia")
                || driver
                    .description()
                    .to_string_lossy()
                    .to_lowercase()
                    .contains("nvidia")
            {
                planes.overlay = vec![];
            }

            let drm_output = match device
                .drm_output_manager
                .lock()
                .initialize_output::<_, OutputRenderElements<UdevRenderer<'_>, WindowRenderElement<UdevRenderer<'_>>>>(
                    crtc,
                    drm_mode,
                    &[connector.handle()],
                    &output,
                    Some(planes),
                    &mut renderer,
                    &DrmOutputRenderElements::default(),
                ) {
                Ok(drm_output) => drm_output,
                Err(err) => {
                    warn!("Failed to initialize drm output: {}", err);
                    break 'build Some((output, global));
                }
            };

            let disable_direct_scanout = std::env::var("HUGINN_DISABLE_DIRECT_SCANOUT").is_ok();

            let dmabuf_feedback = drm_output.with_compositor(|compositor| {
                compositor.set_debug_flags(self.backend_data.debug_flags);

                get_surface_dmabuf_feedback(
                    self.backend_data.primary_gpu,
                    device.render_node,
                    node,
                    &mut self.backend_data.gpus,
                    compositor.surface(),
                )
            });

            let restore = output.clone();
            let surface = SurfaceData {
                dh: self.display_handle.clone(),
                device_id: node,
                render_node: device.render_node,
                output,
                global: Some(global),
                drm_output,
                disable_direct_scanout,
                #[cfg(feature = "debug")]
                fps: fps_ticker::Fps::default(),
                #[cfg(feature = "debug")]
                fps_element,
                dmabuf_feedback,
                last_presentation_time: None,
                vblank_throttle_timer: None,
                idle_frames: 0,
                parked: None,
                vrr_on: false,
                blanked: false,
            };

            device.surfaces.insert(crtc, surface);
            // its saved rotation, size of things and place (displays.rs)
            self.restore_display(&restore);
            // (HDR off: a link left in HDR by whoever had the screen before is put back to SDR; nothing is written if
            // it's SDR already)
            if crate::displays::hdr_sdr(&restore).is_none()
                && let Err(why) = self.backend_data.settle_link(&restore, false)
            {
                warn!(name = restore.name(), why, "The screen's connection couldn't be set to SDR");
            }

            // kick-off rendering
            self.handle.insert_idle(move |state| {
                state.render_surface(node, crtc, state.clock.now());
            });
            None
        };
        // A screen that couldn't be set up (a modeset or plane that wouldn't take, mid hand-over or hot-plug) was left
        // as a screen the desktop laid out on but nothing drew to, never tried again. Now it's taken away and tried
        // again, a few times, a little later (the connector itself stays "connected", so no scan would bring it back).
        if let Some((output, global)) = failed {
            output.leave_all();
            self.display_handle.remove_global::<HuginnState<UdevData>>(global);
            self.space.unmap_output(&output);
            self.space.refresh();
            let tries = BUILD_TRIES.with(|t| {
                let mut t = t.borrow_mut();
                let n = t.entry(crtc).or_insert(0);
                *n += 1;
                *n
            });
            if tries <= 3 {
                let connector = connector.clone();
                let _ = self.handle.insert_source(Timer::from_duration(Duration::from_secs(2 * tries as u64)), move |_, _, data| {
                    // (still plugged in, and not set up some other way meanwhile)
                    let still = data.backend_data.backends.get(&node).is_some_and(|d| {
                        !d.surfaces.contains_key(&crtc)
                            && d.drm_output_manager
                                .device()
                                .get_connector(connector.handle(), false)
                                .is_ok_and(|c| c.state() == connector::State::Connected)
                    });
                    if still {
                        data.connector_connected(node, connector.clone(), crtc);
                    }
                    TimeoutAction::Drop
                });
            } else {
                error!(name = output.name(), "A screen couldn't be set up");
            }
        } else {
            BUILD_TRIES.with(|t| t.borrow_mut().remove(&crtc));
            // (night light and colour filters were only set when they changed: a screen plugged in meanwhile went
            // without until the next change)
            self.backend_data.colour();
        }
    }

    fn connector_disconnected(&mut self, node: DrmNode, connector: connector::Info, crtc: crtc::Handle) {
        self.huginn.off_outputs.retain(|o| o.user_data().get::<UdevOutputId>() != Some(&UdevOutputId { device_id: node, crtc }));
        let device = if let Some(device) = self.backend_data.backends.get_mut(&node) {
            device
        } else {
            return;
        };

        if let Some(pos) = device
            .non_desktop_connectors
            .iter()
            .position(|(handle, _)| *handle == connector.handle())
        {
            let _ = device.non_desktop_connectors.remove(pos);
            if let Some(leasing_state) = device.leasing_global.as_mut() {
                leasing_state.withdraw_connector(connector.handle());
            }
        } else if let Some(mut surface) = device.surfaces.remove(&crtc) {
            // (its timers go with it, rather than firing once for a screen that isn't there)
            for token in [surface.vblank_throttle_timer.take(), surface.parked.take()].into_iter().flatten() {
                self.handle.remove(token);
            }
            self.space.unmap_output(&surface.output);
            self.space.refresh();
        } else if let Some(pos) = device.waiting.iter().position(|w| w.crtc == crtc) {
            let w = device.waiting.remove(pos);
            w.output.leave_all();
            self.display_handle.remove_global::<HuginnState<UdevData>>(w.global);
            self.space.unmap_output(&w.output);
            self.space.refresh();
            return;
        }

        let render_node = device.render_node.unwrap_or(self.backend_data.primary_gpu);
        let mut renderer = match self.backend_data.gpus.single_renderer(&render_node) {
            Ok(renderer) => renderer,
            Err(err) => {
                warn!(?err, "No renderer to restore the card's modifiers with");
                return;
            }
        };
        let _ = device.drm_output_manager.lock().try_to_restore_modifiers::<_, OutputRenderElements<
            UdevRenderer<'_>,
            WindowRenderElement<UdevRenderer<'_>>,
        >>(
            &mut renderer,
            // FIXME: For a flicker free operation we should return the actual elements for this output..
            // Instead we just use black to "simulate" a modeset :)
            &DrmOutputRenderElements::default(),
        );
    }

    fn device_changed(&mut self, node: DrmNode) {
        let device = if let Some(device) = self.backend_data.backends.get_mut(&node) {
            device
        } else {
            return;
        };

        let scan_result = match device
            .drm_scanner
            .scan_connectors(device.drm_output_manager.device())
        {
            Ok(scan_result) => scan_result,
            Err(err) => {
                tracing::warn!(?err, "Failed to scan connectors");
                return;
            }
        };
        let scan_result: Vec<_> = scan_result.into_iter().collect();
        if !scan_result.is_empty() {
            self.screens_changing();
        }

        for event in scan_result {
            match event {
                DrmScanEvent::Connected {
                    connector,
                    crtc: Some(crtc),
                } => {
                    self.connector_connected(node, connector, crtc);
                }
                DrmScanEvent::Disconnected {
                    connector,
                    crtc: Some(crtc),
                } => {
                    self.connector_disconnected(node, connector, crtc);
                }
                // The connector's mode list changed while it stayed connected (an EDID that came late, a screen
                // whose own menu changed what it offers): set up again from what it offers now, as if plugged in
                // (and one that offered nothing at first, and so wasn't set up at all, is set up now).
                DrmScanEvent::Changed {
                    connector,
                    crtc: Some(crtc),
                } => {
                    self.connector_disconnected(node, connector.clone(), crtc);
                    self.connector_connected(node, connector, crtc);
                }
                _ => {}
            }
        }

        // fixup window coordinates; windows back on their own screens
        crate::shell::fixup_positions(&mut self.space, self.pointer.current_location());
        self.update_mirrors();
        self.screens_changed();
    }

    fn device_removed(&mut self, node: DrmNode) {
        let device = if let Some(device) = self.backend_data.backends.get_mut(&node) {
            device
        } else {
            return;
        };

        let crtcs: Vec<_> = device
            .drm_scanner
            .crtcs()
            .map(|(info, crtc)| (info.clone(), crtc))
            .collect();
        self.screens_changing();

        for (connector, crtc) in crtcs {
            self.connector_disconnected(node, connector, crtc);
        }

        debug!("Surfaces dropped");

        // drop the backends on this side
        if let Some(mut backend_data) = self.backend_data.backends.remove(&node) {
            if let Some(mut leasing_global) = backend_data.leasing_global.take() {
                leasing_global.disable_global::<HuginnState<UdevData>>();
                self.backend_data.gone_leases.insert(node, leasing_global);
            }

            if let Some(render_node) = backend_data.render_node {
                self.backend_data.gpus.as_mut().remove_node(&render_node);
            }

            self.handle.remove(backend_data.registration_token);

            debug!("Dropping device");
        }

        crate::shell::fixup_positions(&mut self.space, self.pointer.current_location());
        self.update_mirrors();
        self.screens_changed();
    }

    fn frame_finish(&mut self, dev_id: DrmNode, crtc: crtc::Handle, metadata: &mut Option<DrmEventMetadata>) {
        profiling::scope!("frame_finish", &format!("{crtc:?}"));

        let device_backend = match self.backend_data.backends.get_mut(&dev_id) {
            Some(backend) => backend,
            None => {
                error!("Trying to finish frame on non-existent backend {}", dev_id);
                return;
            }
        };

        let surface = match device_backend.surfaces.get_mut(&crtc) {
            Some(surface) => surface,
            None => {
                error!("Trying to finish frame on non-existent crtc {:?}", crtc);
                return;
            }
        };

        if let Some(timer_token) = surface.vblank_throttle_timer.take() {
            self.handle.remove(timer_token);
        }

        let output = if let Some(output) = self.space.outputs().find(|o| {
            o.user_data().get::<UdevOutputId>()
                == Some(&UdevOutputId {
                    device_id: surface.device_id,
                    crtc,
                })
        }) {
            output.clone()
        } else {
            // somehow we got called with an invalid output
            return;
        };

        let Some(frame_duration) = output.current_mode().map(|mode| frame_time(mode.refresh)) else {
            return;
        };

        let tp = metadata.as_ref().and_then(|metadata| match metadata.time {
            smithay::backend::drm::DrmEventTime::Monotonic(tp) => tp.is_zero().not().then_some(tp),
            smithay::backend::drm::DrmEventTime::Realtime(_) => None,
        });

        let seq = metadata.as_ref().map(|metadata| metadata.sequence).unwrap_or(0);

        let (clock, flags) = if let Some(tp) = tp {
            (
                tp.into(),
                wp_presentation_feedback::Kind::Vsync
                    | wp_presentation_feedback::Kind::HwClock
                    | wp_presentation_feedback::Kind::HwCompletion,
            )
        } else {
            (self.clock.now(), wp_presentation_feedback::Kind::Vsync)
        };

        let vblank_remaining_time = surface.last_presentation_time.map(|last_presentation_time| {
            frame_duration.saturating_sub(Time::elapsed(&last_presentation_time, clock))
        });

        if let Some(vblank_remaining_time) = vblank_remaining_time
            && vblank_remaining_time > frame_duration / 2
        {
            static WARN_ONCE: Once = Once::new();
            WARN_ONCE.call_once(|| {
                warn!("display running faster than expected, throttling vblanks and disabling HwClock")
            });
            let throttled_time = tp
                .map(|tp| tp.saturating_add(vblank_remaining_time))
                .unwrap_or(Duration::ZERO);
            let throttled_metadata = DrmEventMetadata {
                sequence: seq,
                time: DrmEventTime::Monotonic(throttled_time),
            };
            let timer_token = self
                .handle
                .insert_source(Timer::from_duration(vblank_remaining_time), move |_, _, data| {
                    data.frame_finish(dev_id, crtc, &mut Some(throttled_metadata));
                    TimeoutAction::Drop
                })
                .expect("failed to register vblank throttle timer");
            surface.vblank_throttle_timer = Some(timer_token);
            return;
        }
        surface.last_presentation_time = Some(clock);
        crate::frames::shown(&output.name(), 1_000_000.0 / frame_duration.as_micros().max(1) as f64);

        let submit_result = surface
            .drm_output
            .frame_submitted()
            .map_err(Into::<SwapBuffersError>::into);

        let schedule_render = match submit_result {
            Ok(user_data) => {
                if let Some(mut feedback) = user_data.flatten() {
                    feedback.presented(clock, Refresh::fixed(frame_duration), seq as u64, flags);
                }

                true
            }
            Err(err) => {
                warn!("Error during rendering: {:?}", err);
                match err {
                    SwapBuffersError::AlreadySwapped => true,
                    // If the device has been deactivated do not reschedule, this will be done
                    // by session resume
                    SwapBuffersError::TemporaryFailure(err)
                        if matches!(err.downcast_ref::<DrmError>(), Some(&DrmError::DeviceInactive)) =>
                    {
                        false
                    }
                    SwapBuffersError::TemporaryFailure(err) => matches!(
                        err.downcast_ref::<DrmError>(),
                        Some(DrmError::Access(DrmAccessError {
                            source,
                            ..
                        })) if source.kind() == io::ErrorKind::PermissionDenied
                    ),
                    // (the GPU reset or its driver restarted: the session ends cleanly, its programs told, and the
                    // sign-in service brings it back, rather than a panic tearing everything down mid-frame)
                    SwapBuffersError::ContextLost(err) => {
                        error!("Rendering loop lost: {err}");
                        self.running.store(false, Ordering::SeqCst);
                        false
                    }
                }
            }
        };

        if schedule_render {
            let next_frame_target = clock + frame_duration;

            // What are we trying to solve by introducing a delay here:
            //
            // Basically it is all about latency of client provided buffers.
            // A client driven by frame callbacks will wait for a frame callback
            // to repaint and submit a new buffer. As we send frame callbacks
            // as part of the repaint in the compositor the latency would always
            // be approx. 2 frames. By introducing a delay before we repaint in
            // the compositor we can reduce the latency to approx. 1 frame + the
            // remaining duration from the repaint to the next VBlank.
            //
            // With the delay it is also possible to further reduce latency if
            // the client is driven by presentation feedback. As the presentation
            // feedback is directly sent after a VBlank the client can submit a
            // new buffer during the repaint delay that can hit the very next
            // VBlank, thus reducing the potential latency to below one frame.
            //
            // Choosing a good delay is a topic on its own so we just implement
            // a simple strategy here. We just split the duration between two
            // VBlanks into two steps, one for the client repaint and one for the
            // compositor repaint. Theoretically the repaint in the compositor should
            // be faster so we give the client a bit more time to repaint. On a typical
            // modern system the repaint in the compositor should not take more than 2ms
            // so this should be safe for refresh rates up to at least 120 Hz. For 120 Hz
            // this results in approx. 3.33ms time for repainting in the compositor.
            // A too big delay could result in missing the next VBlank in the compositor.
            //
            // A more complete solution could work on a sliding window analyzing past repaints
            // and do some prediction for the next repaint.
            let repaint_delay = Duration::from_secs_f64(frame_duration.as_secs_f64() * 0.6f64);

            let timer = if surface
                .render_node
                .map(|render_node| render_node != self.backend_data.primary_gpu)
                .unwrap_or(true)
            {
                // However, if we need to do a copy, that might not be enough.
                // (And without actual comparison to previous frames we cannot really know.)
                // So lets ignore that in those cases to avoid thrashing performance.
                trace!("scheduling repaint timer immediately on {:?}", crtc);
                Timer::immediate()
            } else {
                trace!(
                    "scheduling repaint timer with delay {:?} on {:?}",
                    repaint_delay, crtc
                );
                Timer::from_duration(repaint_delay)
            };

            self.handle
                .insert_source(timer, move |_, _, data| {
                    data.render(dev_id, Some(crtc), next_frame_target);
                    TimeoutAction::Drop
                })
                .expect("failed to schedule frame timer");
        }
    }

    // If crtc is `Some()`, render it, else render all crtcs
    fn render(&mut self, node: DrmNode, crtc: Option<crtc::Handle>, frame_target: Time<Monotonic>) {
        let device_backend = match self.backend_data.backends.get_mut(&node) {
            Some(backend) => backend,
            None => {
                error!("Trying to render on non-existent backend {}", node);
                return;
            }
        };

        if let Some(crtc) = crtc {
            self.render_surface(node, crtc, frame_target);
        } else {
            let crtcs: Vec<_> = device_backend.surfaces.keys().copied().collect();
            for crtc in crtcs {
                self.render_surface(node, crtc, frame_target);
            }
        };
    }

    /// A colour-profiled screen's profile goes to its display hardware while nothing on it needs the colour pass for
    /// itself (no app's own colours, no colour filter, no inverted colours, HDR off) and every sRGB colour fits the
    /// screen: then nothing is converted on the graphics card, and a game goes straight to the screen. It goes back to
    /// the pass at once when something needs it, and to the hardware after a second without (no flipping to and fro).
    /// HUGINN_NO_HW_COLOUR=1 keeps the pass.
    fn hw_colour_choice(&mut self, node: DrmNode, crtc: crtc::Handle, output: &Output) {
        let st = crate::displays::hw_state(output);
        let want = std::env::var_os("HUGINN_NO_HW_COLOUR").is_none()
            && crate::displays::hdr_sdr(output).is_none()
            && crate::displays::profile(output).is_some_and(|p| p.holds_srgb())
            && !self.backend_data.filter.invert
            && self.backend_data.filter.matrix.is_none()
            && crate::color::described_parts(&self.space, output, None).is_empty()
            && st.capable.get().unwrap_or_else(|| {
                let can = self
                    .backend_data
                    .backends
                    .get(&node)
                    .is_some_and(|d| hw_props(d.drm_output_manager.device(), crtc).is_some());
                st.capable.set(Some(can));
                can
            });
        let now = std::time::Instant::now();
        if want {
            let since = st.wanted_since.get().unwrap_or(now);
            st.wanted_since.set(Some(since));
            if !st.on.get() && now.duration_since(since) >= Duration::from_secs(1) {
                st.on.set(true);
                self.backend_data.colour();
            }
        } else {
            st.wanted_since.set(None);
            if st.on.get() {
                st.on.set(false);
                self.backend_data.colour();
            }
        }
    }

    fn render_surface(&mut self, node: DrmNode, crtc: crtc::Handle, frame_target: Time<Monotonic>) {
        profiling::scope!("render_surface", &format!("{crtc:?}"));

        // Switched to another console: nothing to draw until we're back (coming back draws everything again).
        if !self.backend_data.session.is_active() {
            return;
        }

        let this = |o: &&Output| o.user_data().get::<UdevOutputId>() == Some(&UdevOutputId { device_id: node, crtc });
        // a screen turned off in Settings › Displays is kept dark, and looked at again now and then
        let off = self.huginn.off_outputs.iter().any(|o| this(&o));
        let output = if let Some(output) = self.space.outputs().find(this).or_else(|| self.huginn.off_outputs.iter().find(this)) {
            output.clone()
        } else {
            // somehow we got called with an invalid output
            return;
        };

        if !off {
            self.pre_repaint(&output, frame_target);
            self.hw_colour_choice(node, crtc, &output);
        }
        let view = self.scene_view(&output);

        let device = if let Some(device) = self.backend_data.backends.get_mut(&node) {
            device
        } else {
            return;
        };

        let surface = if let Some(surface) = device.surfaces.get_mut(&crtc) {
            surface
        } else {
            return;
        };

        // The screen-off timer: the screen goes dark (DPMS off) and nothing is drawn; look again every quarter
        // second for it to come back on (any key or movement does that).
        if self.huginn.blank || off {
            if !surface.blanked {
                surface.blanked = true;
                if let Err(err) = surface.drm_output.with_compositor(|c| c.clear()) {
                    warn!(?err, "couldn't switch the screen off");
                }
            }
            let timer = Timer::from_duration(Duration::from_millis(250));
            self.handle
                .insert_source(timer, move |_, _, data| {
                    data.render(node, Some(crtc), data.clock.now());
                    TimeoutAction::Drop
                })
                .expect("failed to schedule frame timer");
            return;
        }
        if surface.blanked {
            surface.blanked = false;
            surface.drm_output.reset_buffers();
        }

        let start = Instant::now();

        // the pointer's picture: the shape asked for, sharp at this screen's size of things
        let cursor_scale = output.current_scale().fractional_scale().ceil().max(1.0) as u32;
        let mut icon = match &self.cursor_status {
            CursorImageStatus::Named(icon) => *icon,
            _ => smithay::input::pointer::CursorIcon::Default,
        };
        // an app is starting: busy, where nothing else asked for a pointer of its own (huginn.rs)
        if let Some(until) = self.huginn.launching {
            if Instant::now() >= until {
                self.huginn.launching = None;
            } else if icon == smithay::input::pointer::CursorIcon::Default && !matches!(self.cursor_status, CursorImageStatus::Surface(_)) {
                icon = smithay::input::pointer::CursorIcon::Progress;
            }
        }
        let frame = self.backend_data.pointer_image.get_image(icon, cursor_scale, self.clock.now().into());
        let named_hotspot = Point::<i32, Logical>::from(((frame.xhot / cursor_scale) as i32, (frame.yhot / cursor_scale) as i32));

        let primary_gpu = self.backend_data.primary_gpu;
        let render_node = surface.render_node.unwrap_or(primary_gpu);
        let renderer = if primary_gpu == render_node {
            self.backend_data.gpus.single_renderer(&render_node)
        } else {
            let format = surface.drm_output.format();
            self.backend_data
                .gpus
                .renderer(&primary_gpu, &render_node, format)
        };
        // (no renderer for this frame, as after a GPU reset: tried again in a moment, rather than a panic per frame)
        let mut renderer = match renderer {
            Ok(renderer) => renderer,
            Err(err) => {
                warn!(?err, "No renderer for this frame: trying again in a moment");
                let _ = self.handle.insert_source(Timer::from_duration(Duration::from_millis(500)), move |_, _, data| {
                    data.render_surface(node, crtc, data.clock.now());
                    TimeoutAction::Drop
                });
                return;
            }
        };

        let pointer_images = &mut self.backend_data.pointer_images;
        let pointer_image = pointer_images
            .iter()
            .find_map(|(image, at, texture)| {
                if image == &frame && *at == cursor_scale {
                    Some(texture.clone())
                } else {
                    None
                }
            })
            .unwrap_or_else(|| {
                let buffer = MemoryRenderBuffer::from_slice(
                    &frame.pixels_rgba,
                    Fourcc::Argb8888,
                    (frame.width as i32, frame.height as i32),
                    cursor_scale as i32,
                    Transform::Normal,
                    None,
                );
                pointer_images.push((frame, cursor_scale, buffer.clone()));
                buffer
            });

        let lock_view = self.huginn.lock.as_ref().map(|l| crate::render::LockView { client: l.client.clone() });
        let result = render_surface(
            surface,
            &mut renderer,
            &self.space,
            &output,
            self.pointer.current_location(),
            &pointer_image,
            named_hotspot,
            &mut self.backend_data.pointer_element,
            &self.dnd_icon,
            &mut self.cursor_status,
            self.show_window_preview,
            lock_view.as_ref(),
            &view,
        );
        let reschedule = match result {
            Ok((has_rendered, states)) => {
                let dmabuf_feedback = surface.dmabuf_feedback.clone();
                self.post_repaint(&output, frame_target, dmabuf_feedback, &states);
                if has_rendered {
                    self.drawn_on(&output);
                }
                !has_rendered
            }
            Err(err) => {
                warn!("Error during rendering: {:#?}", err);
                match err {
                    SwapBuffersError::AlreadySwapped => false,
                    SwapBuffersError::TemporaryFailure(err) => match err.downcast_ref::<DrmError>() {
                        Some(DrmError::DeviceInactive) => true,
                        Some(DrmError::Access(DrmAccessError { source, .. })) => {
                            source.kind() == io::ErrorKind::PermissionDenied
                        }
                        _ => false,
                    },
                    SwapBuffersError::ContextLost(err) => match err.downcast_ref::<DrmError>() {
                        Some(DrmError::TestFailed(_)) => {
                            // reset the complete state, disabling all connectors and planes in case we hit a test failed
                            // most likely we hit this after a tty switch when a foreign master changed CRTC <-> connector bindings
                            // and we run in a mismatch
                            if let Err(err) = device.drm_output_manager.device_mut().reset_state() {
                                error!(?err, "The graphics card couldn't be reset: this screen stops being drawn");
                                false
                            } else {
                                true
                            }
                        }
                        _ => {
                            error!("Rendering loop lost: {err}");
                            self.running.store(false, Ordering::SeqCst);
                            false
                        }
                    },
                }
            }
        };

        if reschedule {
            let output_refresh = match output.current_mode() {
                Some(mode) => mode.refresh,
                None => return,
            };

            // If reschedule is true we either hit a temporary failure or more likely rendering
            // did not cause any damage on the output. In this case we just re-schedule a repaint
            // after approx. one frame to re-test for damage.
            let next_frame_target = frame_target + frame_time(output_refresh);
            let mut reschedule_timeout =
                Duration::from(next_frame_target).saturating_sub(self.clock.now().into());
            // Nothing new for a while: rest, looking again only now and then (a commit or input wakes it at once).
            let resting = match self.backend_data.backends.get_mut(&node).and_then(|d| d.surfaces.get_mut(&crtc)) {
                Some(surface) => {
                    if let Some(token) = surface.parked.take() {       // drawn some other way meanwhile: one timer only
                        self.handle.remove(token);
                    }
                    surface.idle_frames = surface.idle_frames.saturating_add(1);
                    surface.idle_frames > RESTING_AFTER
                }
                None => false,
            };
            if resting {
                reschedule_timeout = RESTING_POLL;
            }
            trace!(
                "reschedule repaint timer with delay {:?} on {:?}",
                reschedule_timeout, crtc,
            );
            let timer = Timer::from_duration(reschedule_timeout);
            let token = self
                .handle
                .insert_source(timer, move |_, _, data| {
                    if let Some(surface) = data.backend_data.backends.get_mut(&node).and_then(|d| d.surfaces.get_mut(&crtc)) {
                        surface.parked = None;
                    }
                    let target = if resting { data.clock.now() } else { next_frame_target };
                    data.render(node, Some(crtc), target);
                    TimeoutAction::Drop
                })
                .expect("failed to schedule frame timer");
            if resting && let Some(surface) = self.backend_data.backends.get_mut(&node).and_then(|d| d.surfaces.get_mut(&crtc)) {
                surface.parked = Some(token);
            }
        } else {
            if let Some(surface) = self.backend_data.backends.get_mut(&node).and_then(|d| d.surfaces.get_mut(&crtc)) {
                surface.idle_frames = 0;
                if let Some(token) = surface.parked.take() {
                    self.handle.remove(token);
                }
            }
            let elapsed = start.elapsed();
            crate::frames::drawn(&output.name(), elapsed);
            tracing::trace!(?elapsed, "rendered surface");
        }

        profiling::finish_frame!();
    }
}

thread_local! {
    /// The screens that have drawn a frame (until every one has, and the desktop is said to be drawn).
    static DRAWN_ON: std::cell::RefCell<Option<std::collections::HashSet<String>>> = std::cell::RefCell::new(Some(std::collections::HashSet::new()));
}

impl HuginnState<UdevData> {
    /// A frame drawn on `output`. The desktop is drawn once every screen set up has drawn one (it used to be the
    /// first screen's: the sign-in screen could go while a second screen, slow to set its mode, showed nothing, and
    /// its arrival fade was over before it began), or three seconds after the first, so a screen that never draws
    /// can't keep the sign-in screen up.
    fn drawn_on(&mut self, output: &Output) {
        let all: Vec<String> = self.backend_data.backends.values().flat_map(|b| b.surfaces.values().map(|s| s.output.name())).collect();
        let done = DRAWN_ON.with(|d| {
            let mut d = d.borrow_mut();
            let Some(seen) = d.as_mut() else { return false };
            let first = seen.is_empty();
            seen.insert(output.name());
            if first {
                let _ = self.handle.insert_source(Timer::from_duration(Duration::from_secs(3)), |_, _, _| {
                    DRAWN_ON.with(|d| d.borrow_mut().take());
                    say_drawn();
                    TimeoutAction::Drop
                });
            }
            if all.iter().all(|name| seen.contains(name)) {
                d.take();
                true
            } else {
                false
            }
        });
        if done {
            say_drawn();
        }
    }
}

#[allow(clippy::too_many_arguments)]
#[profiling::function]
/// The first frame on the screen: say so in the runtime folder ($XDG_RUNTIME_DIR/huginn/drawn). The sign-in service
/// keeps the sign-in screen's last picture up until then, so handing the screen over is never a black moment
/// (apps/huginn_signind.py). Nothing is drawn while another console is in front, so this is the frame people see.
fn say_drawn() {
    static SAID: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    if SAID.swap(true, std::sync::atomic::Ordering::Relaxed) {
        return;
    }
    crate::render::arrival_shown();                                // (the sign-in screen's last picture fades from now)
    if let Some(run) = std::env::var_os("XDG_RUNTIME_DIR") {
        let dir = std::path::PathBuf::from(run).join("huginn");
        if let Err(err) = std::fs::create_dir_all(&dir).and_then(|_| std::fs::write(dir.join("drawn"), b"")) {
            warn!(?err, "couldn't say the first frame is drawn");
        }
    }
}

fn render_surface<'a>(
    surface: &'a mut SurfaceData,
    renderer: &mut UdevRenderer<'a>,
    space: &Space<WindowElement>,
    output: &Output,
    pointer_location: Point<f64, Logical>,
    pointer_image: &MemoryRenderBuffer,
    named_hotspot: Point<i32, Logical>,
    pointer_element: &mut PointerElement,
    dnd_icon: &Option<DndIcon>,
    cursor_status: &mut CursorImageStatus,
    show_window_preview: bool,
    lock: Option<&crate::render::LockView>,
    view: &crate::wm::SceneView,
) -> Result<(bool, RenderElementStates), SwapBuffersError> {
    // (a screen being taken out of the space between being chosen and drawn: nothing drawn this time)
    let Some(output_geometry) = space.output_geometry(output) else {
        return Ok((false, RenderElementStates::default()));
    };
    let scale = Scale::from(output.current_scale().fractional_scale());

    let mut custom_elements: Vec<CustomRenderElements<_>> = Vec::new();

    if output_geometry.to_f64().contains(pointer_location) {
        let cursor_hotspot = if let CursorImageStatus::Surface(surface) = cursor_status {
            compositor::with_states(surface, |states| {
                states
                    .data_map
                    .get::<Mutex<CursorImageAttributes>>()
                    .unwrap()
                    .lock()
                    .unwrap()
                    .hotspot
            })
        } else {
            named_hotspot
        };
        // on a zoomed screen, over what it points at as the zoom shows it (look.rs)
        let cursor_pos = crate::look::zoomed_pointer(view, pointer_location - output_geometry.loc.to_f64(), scale);

        // set cursor
        pointer_element.set_buffer(pointer_image.clone());

        // draw the cursor as relevant
        {
            // reset the cursor if the surface is no longer alive
            let mut reset = false;
            if let CursorImageStatus::Surface(ref surface) = *cursor_status {
                reset = !surface.alive();
            }
            if reset {
                *cursor_status = CursorImageStatus::default_named();
            }

            pointer_element.set_status(cursor_status.clone());
        }

        custom_elements.extend(
            pointer_element.render_elements(
                renderer,
                (cursor_pos - cursor_hotspot.to_f64())
                    .to_physical(scale)
                    .to_i32_round(),
                scale,
                1.0,
            ),
        );

        // draw the dnd icon if applicable
        {
            if let Some(icon) = dnd_icon.as_ref() {
                let dnd_icon_pos = (cursor_pos + icon.offset.to_f64())
                    .to_physical(scale)
                    .to_i32_round();
                if icon.surface.alive() {
                    custom_elements.extend(AsRenderElements::<UdevRenderer<'a>>::render_elements(
                        &SurfaceTree::from_surface(&icon.surface),
                        renderer,
                        dnd_icon_pos,
                        scale,
                        1.0,
                    ));
                }
            }
        }
    }

    #[cfg(feature = "debug")]
    if let Some(element) = surface.fps_element.as_mut() {
        element.update_fps(surface.fps.avg().round() as u32);
        surface.fps.tick();
        custom_elements.push(CustomRenderElements::Fps(element.clone()));
    }

    let cursor_n = custom_elements.len();
    let (elements, clear_color) =
        output_elements(output, space, custom_elements, renderer, show_window_preview, lock, view);

    // FreeSync / adaptive sync: on while a game or a video fills the screen, off otherwise (and for Huginn's own
    // apps filling it, which made the installer flicker: huginn.rs, output_wants_vrr)
    let want_vrr = lock.is_none()
        && !crate::look::NO_VRR.load(std::sync::atomic::Ordering::Relaxed)
        && crate::state::HuginnState::<UdevData>::output_wants_vrr(output);
    if want_vrr != surface.vrr_on {
        let ok = surface.drm_output.with_compositor(|c| c.use_vrr(want_vrr).is_ok());
        surface.vrr_on = want_vrr && ok;
    }

    // a game that asked to tear (tearing.rs), filling the screen: flips that don't wait for the refresh
    let tear = lock.is_none()
        && output
            .user_data()
            .get::<crate::shell::FullscreenSurface>()
            .and_then(|f| f.get())
            .and_then(|w| w.wl_surface().map(|s| crate::tearing::wants(&s)))
            .unwrap_or(false);
    surface.drm_output.with_compositor(|c| c.surface().set_tearing(tear));
    // zoom draws from what's in the framebuffer, so nothing may go straight to the screen
    let frame_mode = if surface.disable_direct_scanout || view.zoom > 1.0 {
        FrameFlags::empty()
    } else {
        FrameFlags::DEFAULT
    };
    // the display pass (color.rs, look.rs): an HDR screen's signal, a colour profile's colours, apps' HDR and
    // wide-colour pictures. Over everything (the pointer too, as sRGB) when the whole screen is converted; else
    // under the pointer, and under zoom so it magnifies what's been converted.
    // (a profile the display hardware is carrying out isn't the pass's: hw_colour_choice)
    let whole = crate::displays::hdr_sdr(output).is_some()
        || (crate::displays::profile(output).is_some() && !crate::displays::hw_colour(output));
    let bits = match surface.drm_output.format() {
        Fourcc::Abgr2101010 | Fourcc::Argb2101010 | Fourcc::Xbgr2101010 | Fourcc::Xrgb2101010 => 10,
        _ => 8,
    };
    let plan = crate::color::plan(space, output, whole.then_some(pointer_location), lock.is_none() && !view.active(), bits);
    let converting = !plan.is_empty();
    let mut elements = elements;
    if converting {
        let size = output.current_mode().map(|m| output.current_transform().transform_size(m.size)).unwrap_or_default();
        let at = if whole { 0 } else { (cursor_n + (view.zoom > 1.0) as usize).min(elements.len()) };
        elements.insert(
            at,
            OutputRenderElements::Colour(crate::look::ColourPass::new(
                crate::displays::hdr_of(output).id.clone(),
                smithay::utils::Rectangle::from_size(size),
                plan,
            )),
        );
    }
    // the pass draws from the framebuffer, so nothing may go straight to the screen
    let frame_mode = if converting { FrameFlags::empty() } else { frame_mode };
    let (rendered, states) = surface
        .drm_output
        .render_frame(renderer, &elements, clear_color, frame_mode)
        .map(|render_frame_result| {
            // Where the screen's driver can't be handed a fence to wait for (a virtual machine without 3D, "safe
            // graphics", an old Nvidia driver), the drawing is waited for here: queued sooner, the screen would be given
            // a half-drawn picture, and a driver that copies it once keeps showing that until the next frame. Other
            // drivers wait for the fence by themselves, so this costs them nothing.
            if render_frame_result.needs_sync()
                && let PrimaryPlaneElement::Swapchain(element) = render_frame_result.primary_element
                && let Err(err) = element.sync.wait()
            {
                warn!(?err, "Waiting for the frame to finish failed");
            }
            (!render_frame_result.is_empty, render_frame_result.states)
        })
        .map_err(|err| match err {
            smithay::backend::drm::compositor::RenderFrameError::PrepareFrame(err) => {
                SwapBuffersError::from(err)
            }
            smithay::backend::drm::compositor::RenderFrameError::RenderFrame(
                OutputDamageTrackerError::Rendering(err),
            ) => SwapBuffersError::from(err),
            _ => unreachable!(),
        })?;

    update_primary_scanout_output(space, output, dnd_icon, cursor_status, &states);
    let now = smithay::utils::Clock::<smithay::utils::Monotonic>::new().now();
    // screen pictures and sharing get sRGB: not the whole screen's conversion into the screen's own signal
    let shown = if converting && whole { &elements[1..] } else { &elements[..] };
    crate::capture::serve(renderer, output, shown, cursor_n, clear_color, now.into());
    #[cfg(feature = "rdp")]
    crate::rdp::serve(renderer, output, shown, clear_color);
    crate::capture::serve_windows(renderer, space, output, lock.is_some());

    if rendered {
        let output_presentation_feedback = take_presentation_feedback(output, space, &states);
        surface
            .drm_output
            .queue_frame(Some(output_presentation_feedback))
            .map_err(Into::<SwapBuffersError>::into)?;
    }

    Ok((rendered, states))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_screen_at_0_hz_does_not_end_the_session() {
        assert_eq!(frame_time(60_000), Duration::from_nanos(16_666_666));
        assert_eq!(frame_time(144_000), Duration::from_nanos(6_944_444));
        for odd in [0, -1, 1, i32::MIN, i32::MAX] {
            assert_eq!(frame_time(odd), frame_time(60_000), "{odd} mHz");
        }
    }

    // Colorspace values as amdgpu and i915 number them (Default 0, BT2020_RGB 9)
    fn sdr_link(bits: u64) -> Link {
        Link { colorspace: Some((0, 0, Some(9))), meta: Some(None), bpc: Some((bits, 16)) }
    }

    fn hdr_link() -> Link {
        Link { colorspace: Some((9, 0, Some(9))), meta: Some(Some(hdr_metadata().to_vec())), bpc: Some((10, 16)) }
    }

    #[test]
    fn taking_over_from_the_sign_in_screen_puts_on_hdr_in_one_go() {
        // the sign-in screen leaves an SDR link at 8 bits; the person had HDR on: metadata, colour space and bits,
        // all three in the one commit (one blank, not three)
        assert_eq!(link_plan(&sdr_link(8), true, false).unwrap(), vec![LinkSet::Meta(true), LinkSet::Colorspace(9), LinkSet::Bpc(10)]);
        // a colour profile (no HDR): only the bits
        assert_eq!(link_plan(&sdr_link(8), false, true).unwrap(), vec![LinkSet::Bpc(10)]);
        // back from a session that turned HDR off under us: on again
        assert_eq!(link_plan(&sdr_link(10), true, false).unwrap(), vec![LinkSet::Meta(true), LinkSet::Colorspace(9)]);
        // and one that left HDR on for a desktop that hasn't it: off, bits back to 8
        assert_eq!(link_plan(&hdr_link(), false, false).unwrap(), vec![LinkSet::Meta(false), LinkSet::Colorspace(0), LinkSet::Bpc(8)]);
        // other metadata than ours (another compositor's): ours
        let mut theirs = hdr_link();
        theirs.meta = Some(Some(vec![1; 32]));
        assert_eq!(link_plan(&theirs, true, false).unwrap(), vec![LinkSet::Meta(true)]);
    }

    #[test]
    fn a_link_that_is_already_right_is_left_alone() {
        // SDR handed to SDR (the usual sign-in): nothing written, so no modeset on top of the unchanged mode
        assert!(link_plan(&sdr_link(8), false, false).unwrap().is_empty());
        assert!(link_plan(&sdr_link(12), false, false).unwrap().is_empty());
        // HDR already on (back from a text console that didn't touch it, or Settings asked twice)
        assert!(link_plan(&hdr_link(), true, false).unwrap().is_empty());
        // a profile and enough bits already; the driver's higher choice isn't lowered
        assert!(link_plan(&sdr_link(10), false, true).unwrap().is_empty());
        assert!(link_plan(&sdr_link(12), false, true).unwrap().is_empty());
        // a connector with none of these properties: nothing to do, nothing to fail
        assert!(link_plan(&Link::default(), false, true).unwrap().is_empty());
    }

    #[test]
    fn hdr_on_a_link_that_cannot_carry_it_fails_and_writes_nothing() {
        assert!(link_plan(&Link::default(), true, false).is_err());
        let no_bt2020 = Link { colorspace: Some((0, 0, None)), ..sdr_link(8) };
        assert!(link_plan(&no_bt2020, true, false).is_err());
        let no_meta = Link { meta: None, ..sdr_link(8) };
        assert!(link_plan(&no_meta, true, false).is_err());
        // a driver that tops out at 8 bits: HDR without asking for more
        let eight = Link { bpc: Some((8, 8)), ..sdr_link(8) };
        assert_eq!(link_plan(&eight, true, false).unwrap(), vec![LinkSet::Meta(true), LinkSet::Colorspace(9)]);
    }
}
