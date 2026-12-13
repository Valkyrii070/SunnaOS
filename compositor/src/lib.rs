#![warn(rust_2018_idioms)]
#![allow(clippy::collapsible_match)]
// If no backend is enabled, a large portion of the codebase is unused.
// So silence this useless warning for the CI.
#![cfg_attr(
    not(any(feature = "winit", feature = "udev")),
    allow(dead_code, unused_imports)
)]

#[cfg(any(feature = "udev", feature = "xwayland"))]
pub mod access;
pub mod capture;
pub mod color;
pub mod icc;
pub mod cursor;
pub mod dbus;
pub mod displays;
pub mod input;
pub mod pictures;
pub mod places;
pub mod afar;
#[cfg(feature = "rdp")]
pub mod rdp;
pub mod tearing;
pub mod drawing;
pub mod focus;
pub mod frames;
pub mod gamemode;
pub mod appmenu;
pub mod gtkshell;
pub mod guard;
pub mod huginn;
pub mod input_handler;
pub mod keep;
pub mod look;
pub mod render;
pub mod shell;
pub mod shortcuts;
pub mod state;
pub mod trust;
#[cfg(feature = "udev")]
pub mod udev;
#[cfg(feature = "winit")]
pub mod winit;
pub mod wm;

pub use state::{ClientState, HuginnState};
