"""The compositor round of 2026-12-05 evening: a profile in the display hardware, scRGB drawn as HDR10, the last
reachable unwraps, and the ready-built compositor matching. (The compositor's own `cargo test` covers the curves.)
    python3 compositor_hw_colour_test.py <kit root>"""
import sys
from pathlib import Path
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(ROOT / "apps"))
SRC = ROOT / "compositor/src"
ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


udev = (SRC / "udev.rs").read_text()
color = (SRC / "color.rs").read_text()
look = (SRC / "look.rs").read_text()
element = (SRC / "shell/element.rs").read_text()
icc = (SRC / "icc.rs").read_text()

check("a profile goes to the CRTC's degamma, matrix and gamma", all(k in udev for k in ('"DEGAMMA_LUT"', '"GAMMA_LUT"', '"CTM"', "fn hw_profile")))
check("…only while nothing needs the pass, and after a second without", "fn hw_colour_choice" in udev and "described_parts(&self.space, output, None).is_empty()" in udev
      and "Duration::from_secs(1)" in udev and "HUGINN_NO_HW_COLOUR" in udev)
check("…and the pass leaves such a screen alone", "!crate::displays::hw_colour(output)" in udev and "crate::displays::hw_colour(output)" in color)
check("…only for screens every sRGB colour fits", "pub fn holds_srgb" in icc and "p.holds_srgb()" in udev)
check("…with the linear-light curve", "pub fn lut_linear" in icc and "p.lut_linear(0, props.gamma_size" in udev)
check("scRGB is accepted, not refused", "scRGB isn't supported" not in color and "fresh(Tf::ExtLinear, Primaries::SRGB" in color
      and "Feature::WindowsScrgb" in color and "TransferFunction::ExtLinear => Tf::ExtLinear" in color)
check("…drawn as HDR10, and passed on as that", "const SCRGB" in look and "pq(max(wide, 0.0) * 80.0)" in look and "d.as_drawn()" in color)
check("…for the surfaces that are scRGB, games filling the screen too", "crate::color::is_scrgb(states)" in element and ".scrgb(true)" in element)
for what, bad in (("a minimised window's buffer offset", "self.space.element_location(&window).unwrap()"),
                  ("a client's seat", "Seat::from_resource(&seat).unwrap()"),
                  ("a lease on an unplugged card", "backends.get_mut(&node).unwrap()"),
                  ("a screen leaving the space while drawn", "let output_geometry = space.output_geometry(output).unwrap();")):
    check(f"no crash on {what}", bad not in udev + (SRC / "shell/mod.rs").read_text() + (SRC / "shell/xdg.rs").read_text())
import huginn_osupdate as o
note = (ROOT / "prebuilt/huginn-compositor.for").read_text()
check("the ready-built compositor is for exactly these sources", o.tree_hash(ROOT / "compositor", ROOT / "third_party/smithay") in note)
print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
