use std::{
    sync::{Mutex, atomic::Ordering},
    time::Duration,
};

#[cfg(feature = "debug")]
use smithay::{
    backend::{allocator::Fourcc, renderer::ImportMem},
    reexports::winit::raw_window_handle::{HasWindowHandle, RawWindowHandle},
};

use smithay::{
    backend::{
        SwapBuffersError,
        allocator::dmabuf::Dmabuf,
        egl::EGLDevice,
        renderer::{
            ImportDma, ImportMemWl,
            damage::{Error as OutputDamageTrackerError, OutputDamageTracker},
            element::AsRenderElements,
            gles::GlesRenderer,
        },
        winit::{self, WinitEvent, WinitGraphicsBackend},
    },
    input::{
        keyboard::LedState,
        pointer::{CursorImageAttributes, CursorImageStatus},
    },
    output::{Mode, Output, PhysicalProperties, Subpixel},
    reexports::{
        calloop::EventLoop,
        wayland_protocols::wp::presentation_time::server::wp_presentation_feedback,
        wayland_server::{Display, protocol::wl_surface},
        winit::event_loop::pump_events::PumpStatus,
    },
    utils::{IsAlive, Scale, Transform},
    wayland::{
        compositor,
        dmabuf::{
            DmabufFeedback, DmabufFeedbackBuilder, DmabufGlobal, DmabufHandler, DmabufState, ImportNotifier,
        },
        presentation::Refresh,
    },
};
use tracing::{error, info, warn};

use crate::state::{HuginnState, Backend, take_presentation_feedback, update_primary_scanout_output};
use crate::{drawing::*, render::*};

pub const OUTPUT_NAME: &str = "winit";

pub struct WinitData {
    backend: WinitGraphicsBackend<GlesRenderer>,
    damage_tracker: OutputDamageTracker,
    dmabuf_state: (DmabufState, DmabufGlobal, Option<DmabufFeedback>),
    full_redraw: u8,
    #[cfg(feature = "debug")]
    pub fps: fps_ticker::Fps,
}

impl DmabufHandler for HuginnState<WinitData> {
    fn dmabuf_state(&mut self) -> &mut DmabufState {
        &mut self.backend_data.dmabuf_state.0
    }

    fn dmabuf_imported(&mut self, _global: &DmabufGlobal, dmabuf: Dmabuf, notifier: ImportNotifier) {
        if self
            .backend_data
            .backend
            .renderer()
            .import_dmabuf(&dmabuf, None)
            .is_ok()
        {
            let _ = notifier.successful::<HuginnState<WinitData>>();
        } else {
            notifier.failed();
        }
    }
}

impl Backend for WinitData {
    const HAS_GESTURES: bool = true;

    fn seat_name(&self) -> String {
        String::from("winit")
    }
    fn reset_buffers(&mut self, _output: &Output) {
        self.full_redraw = 4;
    }
    fn early_import(&mut self, _surface: &wl_surface::WlSurface) {}
    fn update_led_state(&mut self, _led_state: LedState) {}
}

pub fn run_winit() {
    // (as run_udev: what can't start is logged, and it returns, rather than a panic)
    let (mut event_loop, display) = match (EventLoop::try_new(), Display::new()) {
        (Ok(l), Ok(d)) => (l, d),
        (l, d) => {
            error!(loop_err = ?l.err(), display_err = ?d.err(), "The event loop or the Wayland display couldn't be made");
            return;
        }
    };
    let mut display_handle = display.handle();

    #[cfg_attr(not(feature = "egl"), allow(unused_mut))]
    let (mut backend, mut winit) = match winit::init::<GlesRenderer>() {
        Ok(ret) => ret,
        Err(err) => {
            error!("Failed to initialize Winit backend: {}", err);
            return;
        }
    };
    let size = backend.window_size();

    let mode = Mode {
        size,
        refresh: 60_000,
    };
    let output = Output::new(
        OUTPUT_NAME.to_string(),
        PhysicalProperties {
            size: (0, 0).into(),
            subpixel: Subpixel::Unknown,
            make: "Smithay".into(),
            model: "Winit".into(),
            serial_number: "Unknown".into(),
        },
    );
    let _global = output.create_global::<HuginnState<WinitData>>(&display.handle());
    output.change_current_state(Some(mode), Some(Transform::Flipped180), None, Some((0, 0).into()));
    output.set_preferred(mode);

    #[cfg(feature = "debug")]
    #[allow(deprecated)]
    let fps_image =
        image::io::Reader::with_format(std::io::Cursor::new(FPS_NUMBERS_PNG), image::ImageFormat::Png)
            .decode()
            .unwrap();
    #[cfg(feature = "debug")]
    let fps_texture = backend
        .renderer()
        .import_memory(
            &fps_image.to_rgba8(),
            Fourcc::Abgr8888,
            (fps_image.width() as i32, fps_image.height() as i32).into(),
            false,
        )
        .expect("Unable to upload FPS texture");
    #[cfg(feature = "debug")]
    let mut fps_element = FpsElement::new(fps_texture);

    let render_node = EGLDevice::device_for_display(backend.renderer().egl_context().display())
        .and_then(|device| device.try_get_render_node());

    let dmabuf_default_feedback = match render_node {
        Ok(Some(node)) => {
            let dmabuf_formats = backend.renderer().dmabuf_formats();
            DmabufFeedbackBuilder::new(node.dev_id(), dmabuf_formats).build().ok()
        }
        Ok(None) => {
            warn!("failed to query render node, dmabuf will use v3");
            None
        }
        Err(err) => {
            warn!(?err, "failed to egl device for display, dmabuf will use v3");
            None
        }
    };

    // if we failed to build dmabuf feedback we fall back to dmabuf v3
    // Note: egl on Mesa requires either v4 or wl_drm, and there's no wl_drm here (Cargo.toml)
    let dmabuf_state = if let Some(default_feedback) = dmabuf_default_feedback {
        let mut dmabuf_state = DmabufState::new();
        let dmabuf_global = dmabuf_state.create_global_with_default_feedback::<HuginnState<WinitData>>(
            &display.handle(),
            &default_feedback,
        );
        (dmabuf_state, dmabuf_global, Some(default_feedback))
    } else {
        let dmabuf_formats = backend.renderer().dmabuf_formats();
        let mut dmabuf_state = DmabufState::new();
        let dmabuf_global =
            dmabuf_state.create_global::<HuginnState<WinitData>>(&display.handle(), dmabuf_formats);
        (dmabuf_state, dmabuf_global, None)
    };

    let data = {
        let damage_tracker = OutputDamageTracker::from_output(&output);

        WinitData {
            backend,
            damage_tracker,
            dmabuf_state,
            full_redraw: 0,
            #[cfg(feature = "debug")]
            fps: fps_ticker::Fps::default(),
        }
    };
    let mut state = HuginnState::init(display, event_loop.handle(), data, true);
    state
        .shm_state
        .update_formats(state.backend_data.backend.renderer().shm_formats());
    state.space.map_output(&output, (0, 0));
    // HUGINN_DEV=1 HUGINN_DEV_SECOND_SCREEN=1280x800 (only here, in a window): a second screen to the right of the
    // first, not drawn, to try what more than one screen does (wm.rs: windows moving between them, screens going
    // away and coming back, the dock moving). Its windows are told to draw as the first screen's are (their frame
    // callbacks, below), so they don't stall waiting for one, though nothing shows them.
    let second = (std::env::var("HUGINN_DEV").as_deref() == Ok("1"))
        .then(|| std::env::var("HUGINN_DEV_SECOND_SCREEN").ok())
        .flatten()
        .and_then(|v| {
            let (w, h) = v.split_once('x')?;
            Some((w.parse::<i32>().ok()?, h.parse::<i32>().ok()?))
        })
        .map(|(w, h)| {
            let o = Output::new(
                "Virtual-2".into(),
                PhysicalProperties {
                    size: (600, 340).into(),
                    subpixel: Subpixel::Unknown,
                    make: "Huginn".into(),
                    model: "Second".into(),
                    serial_number: "2".into(),
                },
            );
            let global = o.create_global::<HuginnState<WinitData>>(&state.display_handle);
            let mode = Mode { size: (w, h).into(), refresh: 60_000 };
            o.change_current_state(Some(mode), Some(Transform::Normal), None, Some((size.w, 0).into()));
            o.set_preferred(mode);
            state.space.map_output(&o, (size.w, 0));
            (o, global)
        });

    #[cfg(feature = "xwayland")]
    state.huginn_start();
    state.start_xwayland();

    info!("Initialization completed, starting the main loop.");

    let mut pointer_element = PointerElement::default();
    // HUGINN_SOFT_POINTER=1: the compositor draws the arrow itself, as on a real screen when the pointer can't go on
    // its own plane (HDR, zoom), instead of the host's pointer showing
    if std::env::var_os("HUGINN_SOFT_POINTER").is_some() {
        let f = crate::cursor::Cursor::load().get_image(smithay::input::pointer::CursorIcon::Default, 1, Duration::ZERO);
        pointer_element.set_buffer(smithay::backend::renderer::element::memory::MemoryRenderBuffer::from_slice(
            &f.pixels_rgba,
            smithay::backend::allocator::Fourcc::Argb8888,
            (f.width as i32, f.height as i32),
            1,
            Transform::Normal,
            None,
        ));
    }
    let soft_pointer = std::env::var_os("HUGINN_SOFT_POINTER").is_some();
    let mut strikes = crate::guard::Strikes::new(3, Duration::from_secs(60));

    while state.running.load(Ordering::SeqCst) && !crate::keep::ending() {
        let status = winit.dispatch_new_events(|event| match event {
            WinitEvent::Resized { size, .. } => {
                // the window's own screen (a dev second screen may be in the space too)
                let Some(output) = state.space.outputs().find(|o| o.name() == OUTPUT_NAME).cloned() else {
                    return;
                };
                state.space.map_output(&output, (0, 0));
                let mode = Mode {
                    size,
                    refresh: 60_000,
                };
                output.change_current_state(Some(mode), None, None, None);
                output.set_preferred(mode);
                crate::shell::fixup_positions(&mut state.space, state.pointer.current_location());
            }
            WinitEvent::Input(event) => state.process_input_event_windowed(event, OUTPUT_NAME),
            _ => (),
        });

        if let PumpStatus::Exit(_) = status {
            state.running.store(false, Ordering::SeqCst);
            break;
        }

        // drawing logic
        {
            let now = state.clock.now();
            let frame_target = now
                + output
                    .current_mode()
                    .map(|mode| Duration::from_secs_f64(1_000f64 / mode.refresh as f64))
                    .unwrap_or_default();
            let frame_started = std::time::Instant::now();
            state.pre_repaint(&output, frame_target);
            let view = state.scene_view(&output);

            let backend = &mut state.backend_data.backend;

            // draw the cursor as relevant
            // reset the cursor if the surface is no longer alive
            let mut reset = false;
            if let CursorImageStatus::Surface(ref surface) = state.cursor_status {
                reset = !surface.alive();
            }
            if reset {
                state.cursor_status = CursorImageStatus::default_named();
            }
            let cursor_visible = !matches!(state.cursor_status, CursorImageStatus::Surface(_));

            pointer_element.set_status(state.cursor_status.clone());

            #[cfg(feature = "debug")]
            let fps = state.backend_data.fps.avg().round() as u32;
            #[cfg(feature = "debug")]
            fps_element.update_fps(fps);

            let full_redraw = &mut state.backend_data.full_redraw;
            *full_redraw = full_redraw.saturating_sub(1);
            let space = &mut state.space;
            let damage_tracker = &mut state.backend_data.damage_tracker;
            let show_window_preview = state.show_window_preview;
            let lock_view = state.huginn.lock.as_ref().map(|l| crate::render::LockView { client: l.client.clone() });

            let dnd_icon = state.dnd_icon.as_ref();

            let scale = Scale::from(output.current_scale().fractional_scale());
            let cursor_hotspot = if let CursorImageStatus::Surface(ref surface) = state.cursor_status {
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
                (0, 0).into()
            };
            let cursor_pos = state.pointer.current_location();

            #[cfg(feature = "debug")]
            let mut renderdoc = state.renderdoc.as_mut();

            let age = if *full_redraw > 0 {
                0
            } else {
                backend.buffer_age().unwrap_or(0)
            };
            #[cfg(feature = "debug")]
            let window_handle = backend
                .window()
                .window_handle()
                .map(|handle| {
                    if let RawWindowHandle::Wayland(handle) = handle.as_raw() {
                        handle.surface.as_ptr()
                    } else {
                        std::ptr::null_mut()
                    }
                })
                .unwrap_or_else(|_| std::ptr::null_mut());
            let render_res = backend.bind().and_then(|(renderer, mut fb)| {
                #[cfg(feature = "debug")]
                if let Some(renderdoc) = renderdoc.as_mut() {
                    renderdoc.start_frame_capture(renderer.egl_context().get_context_handle(), window_handle);
                }

                let mut elements = Vec::<CustomRenderElements<GlesRenderer>>::new();

                elements.extend(
                    pointer_element.render_elements(
                        renderer,
                        (cursor_pos - cursor_hotspot.to_f64())
                            .to_physical(scale)
                            .to_i32_round(),
                        scale,
                        1.0,
                    ),
                );

                // draw the dnd icon if any
                if let Some(icon) = dnd_icon {
                    let dnd_icon_pos = (cursor_pos + icon.offset.to_f64())
                        .to_physical(scale)
                        .to_i32_round();
                    if icon.surface.alive() {
                        elements.extend(AsRenderElements::<GlesRenderer>::render_elements(
                            &smithay::desktop::space::SurfaceTree::from_surface(&icon.surface),
                            renderer,
                            dnd_icon_pos,
                            scale,
                            1.0,
                        ));
                    }
                }

                #[cfg(feature = "debug")]
                elements.push(CustomRenderElements::Fps(fps_element.clone()));

                render_output(
                    &output,
                    space,
                    elements,
                    renderer,
                    &mut fb,
                    damage_tracker,
                    age,
                    show_window_preview,
                    lock_view.as_ref(),
                    &view,
                )
                .map_err(|err| match err {
                    OutputDamageTrackerError::Rendering(err) => err.into(),
                    _ => unreachable!(),
                })
            });

            // pictures of windows (the dock's cards, closing windows) and of the screen (capture.rs)
            crate::capture::serve_windows(backend.renderer(), &state.space, &output, lock_view.is_some());
            if crate::capture::wanted(&output) {
                let renderer = backend.renderer();
                let (els, clear) = crate::render::output_elements(
                    &output,
                    &state.space,
                    Vec::<CustomRenderElements<GlesRenderer>>::new(),
                    renderer,
                    state.show_window_preview,
                    lock_view.as_ref(),
                    &view,
                );
                let now = state.clock.now();
                crate::capture::serve(renderer, &output, &els, 0, clear, now.into());
            }
            #[cfg(feature = "rdp")]
            if crate::rdp::sharing(&output) {
                let renderer = backend.renderer();
                let (els, clear) = crate::render::output_elements(
                    &output,
                    &state.space,
                    Vec::<CustomRenderElements<GlesRenderer>>::new(),
                    renderer,
                    state.show_window_preview,
                    lock_view.as_ref(),
                    &view,
                );
                crate::rdp::serve(renderer, &output, &els, clear);
            }

            match render_res {
                Ok(render_output_result) => {
                    let has_rendered = render_output_result.damage.is_some();
                    if let Some(damage) = render_output_result.damage
                        && let Err(err) = backend.submit(Some(damage))
                    {
                        warn!("Failed to submit buffer: {}", err);
                    }
                    if has_rendered {
                        crate::frames::shown(OUTPUT_NAME, 60.0);
                        crate::frames::drawn(OUTPUT_NAME, frame_started.elapsed());
                    }

                    #[cfg(feature = "debug")]
                    if let Some(renderdoc) = renderdoc.as_mut() {
                        renderdoc.end_frame_capture(
                            backend.renderer().egl_context().get_context_handle(),
                            backend
                                .window()
                                .window_handle()
                                .map(|handle| {
                                    if let RawWindowHandle::Wayland(handle) = handle.as_raw() {
                                        handle.surface.as_ptr()
                                    } else {
                                        std::ptr::null_mut()
                                    }
                                })
                                .unwrap_or_else(|_| std::ptr::null_mut()),
                        );
                    }

                    backend.window().set_cursor_visible(cursor_visible && !soft_pointer);
                    if let CursorImageStatus::Named(icon) = &state.cursor_status {
                        backend.window().set_cursor((*icon).into());   // (in a window: the host's own pointer, in that shape)
                    }

                    let states = render_output_result.states;

                    update_primary_scanout_output(
                        &state.space,
                        &output,
                        &state.dnd_icon,
                        &state.cursor_status,
                        &states,
                    );

                    if has_rendered {
                        let mut output_presentation_feedback =
                            take_presentation_feedback(&output, &state.space, &states);
                        output_presentation_feedback.presented(
                            frame_target,
                            output
                                .current_mode()
                                .map(|mode| {
                                    Refresh::fixed(Duration::from_secs_f64(1_000f64 / mode.refresh as f64))
                                })
                                .unwrap_or(Refresh::Unknown),
                            0,
                            wp_presentation_feedback::Kind::Vsync,
                        )
                    }

                    // Send frame events so that client start drawing their next frame
                    state.post_repaint(&output, frame_target, None, &states);
                    if let Some((other, _)) = second.as_ref() {
                        let time: Duration = frame_target.into();
                        let on = |_: &wl_surface::WlSurface, _: &smithay::wayland::compositor::SurfaceData| Some(other.clone());
                        for window in state.space.elements() {
                            if state.space.outputs_for_element(window).contains(other) {
                                window.send_frame(other, time, Some(Duration::ZERO), on);
                            }
                        }
                        for layer in smithay::desktop::layer_map_for_output(other).layers() {
                            layer.send_frame(other, time, Some(Duration::ZERO), on);
                        }
                    }
                }
                Err(SwapBuffersError::ContextLost(err)) => {
                    #[cfg(feature = "debug")]
                    if let Some(renderdoc) = renderdoc.as_mut() {
                        renderdoc.discard_frame_capture(
                            backend.renderer().egl_context().get_context_handle(),
                            backend
                                .window()
                                .window_handle()
                                .map(|handle| {
                                    if let RawWindowHandle::Wayland(handle) = handle.as_raw() {
                                        handle.surface.as_ptr()
                                    } else {
                                        std::ptr::null_mut()
                                    }
                                })
                                .unwrap_or_else(|_| std::ptr::null_mut()),
                        );
                    }

                    error!("Critical Rendering Error: {}", err);
                    state.running.store(false, Ordering::SeqCst);
                }
                Err(err) => warn!("Rendering error: {}", err),
            }
        }

        // (as on the screens: a panic is skipped, too many end it; guard.rs)
        let round = crate::guard::catch(&mut strikes, || event_loop.dispatch(Some(Duration::from_millis(1)), &mut state));
        let result = round.unwrap_or(Ok(()));
        if std::mem::take(&mut state.app_panicked) {
            state.backend_data.full_redraw = 4; // (an app whose request panicked is gone: guard.rs)
        }
        if result.is_err() {
            state.running.store(false, Ordering::SeqCst);
        } else {
            state.space.refresh();
            state.popups.cleanup();
            if let Err(err) = display_handle.flush_clients() {
                warn!(?err, "Flushing to clients failed");
            }
        }

        #[cfg(feature = "debug")]
        state.backend_data.fps.tick();
    }
    state.last_save();
}
