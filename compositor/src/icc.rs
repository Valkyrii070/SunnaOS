//! Colour sums: primaries and white points, chromatic adaptation, the curves pictures are encoded with, and screens'
//! own colour profiles (an ICC display profile, or the primaries a screen gives in its EDID).
//!
//! How a screen with a profile is drawn: windows are put together as apps drew them (sRGB, unless an app says
//! otherwise: color.rs); then the display pass (look.rs) turns each part from its own colours into the screen's, a
//! 3×3 matrix in linear light with sRGB's curve on both sides; and the screen's hardware curve (its gamma LUT,
//! udev.rs) turns sRGB's curve into the screen's own response, with the profile's calibration (vcgt) and night light.
//! The matrix is the profile's (relative colorimetric: white lands on the screen's white).

pub type Mat3 = [[f64; 3]; 3];

/// A colour space's red, green and blue and its white, as CIE 1931 xy.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Primaries {
    pub r: [f64; 2],
    pub g: [f64; 2],
    pub b: [f64; 2],
    pub w: [f64; 2],
}

pub const D65: [f64; 2] = [0.3127, 0.3290];
pub const D50: [f64; 2] = [0.3457, 0.3585];
/// Illuminant C (old NTSC, PAL-M, film)
pub const ILL_C: [f64; 2] = [0.310, 0.316];
/// DCI's projector white
pub const DCI_W: [f64; 2] = [0.314, 0.351];

impl Primaries {
    /// sRGB, and BT.709 (HD video): the same colours
    pub const SRGB: Self = Self { r: [0.64, 0.33], g: [0.30, 0.60], b: [0.15, 0.06], w: D65 };
    /// BT.2020 and BT.2100: UHD video, HDR10, HLG
    pub const BT2020: Self = Self { r: [0.708, 0.292], g: [0.170, 0.797], b: [0.131, 0.046], w: D65 };
    /// Display P3: Apple's screens, phones, the web's wide colour (P3's colours, D65 white)
    pub const DISPLAY_P3: Self = Self { r: [0.680, 0.320], g: [0.265, 0.690], b: [0.150, 0.060], w: D65 };
    /// DCI-P3: cinema projection (P3's colours, DCI's greenish white)
    pub const DCI_P3: Self = Self { r: [0.680, 0.320], g: [0.265, 0.690], b: [0.150, 0.060], w: DCI_W };
    /// Adobe RGB (1998): photography and print work
    pub const ADOBE_RGB: Self = Self { r: [0.64, 0.33], g: [0.21, 0.71], b: [0.15, 0.06], w: D65 };
    /// BT.601 625 lines (PAL, SECAM) and BT.470 B/G
    pub const PAL: Self = Self { r: [0.64, 0.33], g: [0.29, 0.60], b: [0.15, 0.06], w: D65 };
    /// BT.601 525 lines (NTSC), SMPTE 170M and 240M
    pub const NTSC: Self = Self { r: [0.630, 0.340], g: [0.310, 0.595], b: [0.155, 0.070], w: D65 };
    /// BT.470 M (PAL-M, the first NTSC)
    pub const PAL_M: Self = Self { r: [0.67, 0.33], g: [0.21, 0.71], b: [0.14, 0.08], w: ILL_C };
    /// Generic film (colour filters, illuminant C)
    pub const GENERIC_FILM: Self = Self { r: [0.681, 0.319], g: [0.243, 0.692], b: [0.145, 0.049], w: ILL_C };
    /// CIE 1931 XYZ itself (DCI's distribution master), white E
    pub const CIE1931_XYZ: Self = Self { r: [1.0, 0.0], g: [0.0, 1.0], b: [0.0, 0.0], w: [1.0 / 3.0, 1.0 / 3.0] };

    /// Linear RGB → CIE XYZ (Y of white = 1).
    pub fn to_xyz(&self) -> Mat3 {
        // XYZ's own "primaries" lie on the edge of xy (y = 0): it is XYZ already
        if *self == Self::CIE1931_XYZ {
            return IDENTITY;
        }
        let col = |p: [f64; 2]| -> [f64; 3] {
            let y = p[1].max(1e-9);
            [p[0] / y, 1.0, (1.0 - p[0] - p[1]) / y]
        };
        let (r, g, b) = (col(self.r), col(self.g), col(self.b));
        let m: Mat3 = [[r[0], g[0], b[0]], [r[1], g[1], b[1]], [r[2], g[2], b[2]]];
        let s = mul_v(&inv(&m), xyz_of(self.w));
        [
            [m[0][0] * s[0], m[0][1] * s[1], m[0][2] * s[2]],
            [m[1][0] * s[0], m[1][1] * s[1], m[1][2] * s[2]],
            [m[2][0] * s[0], m[2][1] * s[1], m[2][2] * s[2]],
        ]
    }

    /// The triangle's area in xy: how many colours (sRGB's is 0.112).
    pub fn area(&self) -> f64 {
        ((self.g[0] - self.r[0]) * (self.b[1] - self.r[1]) - (self.b[0] - self.r[0]) * (self.g[1] - self.r[1])).abs() / 2.0
    }

    /// From x, y × 1 000 000 (wp-color-management's units): red, green, blue, white.
    pub fn from_millionths(c: [i32; 8]) -> Self {
        let f = |v: i32| v as f64 / 1_000_000.0;
        Self { r: [f(c[0]), f(c[1])], g: [f(c[2]), f(c[3])], b: [f(c[4]), f(c[5])], w: [f(c[6]), f(c[7])] }
    }

    pub fn millionths(&self) -> [i32; 8] {
        let f = |v: f64| (v * 1_000_000.0).round() as i32;
        [f(self.r[0]), f(self.r[1]), f(self.g[0]), f(self.g[1]), f(self.b[0]), f(self.b[1]), f(self.w[0]), f(self.w[1])]
    }

    /// Wild numbers (a white with y = 0, colours outside xy's 0..1) aren't a colour space.
    pub fn plausible(&self) -> bool {
        [self.r, self.g, self.b, self.w].iter().all(|p| (-0.1..=1.1).contains(&p[0]) && (-0.1..=1.1).contains(&p[1]))
            && self.w[1] > 0.01
            && self.area() > 0.001
    }
}

pub fn xyz_of(xy: [f64; 2]) -> [f64; 3] {
    let y = xy[1].max(1e-9);
    [xy[0] / y, 1.0, (1.0 - xy[0] - xy[1]) / y]
}

pub fn mul(a: &Mat3, b: &Mat3) -> Mat3 {
    let mut m = [[0.0; 3]; 3];
    for (i, row) in m.iter_mut().enumerate() {
        for (j, v) in row.iter_mut().enumerate() {
            *v = (0..3).map(|k| a[i][k] * b[k][j]).sum();
        }
    }
    m
}

pub fn mul_v(a: &Mat3, v: [f64; 3]) -> [f64; 3] {
    [0, 1, 2].map(|i| a[i][0] * v[0] + a[i][1] * v[1] + a[i][2] * v[2])
}

pub fn inv(m: &Mat3) -> Mat3 {
    let c = |r1: usize, c1: usize, r2: usize, c2: usize| m[r1][c1] * m[r2][c2] - m[r1][c2] * m[r2][c1];
    let co = [
        [c(1, 1, 2, 2), -c(1, 0, 2, 2), c(1, 0, 2, 1)],
        [-c(0, 1, 2, 2), c(0, 0, 2, 2), -c(0, 0, 2, 1)],
        [c(0, 1, 1, 2), -c(0, 0, 1, 2), c(0, 0, 1, 1)],
    ];
    let det = m[0][0] * co[0][0] + m[0][1] * co[0][1] + m[0][2] * co[0][2];
    let d = if det.abs() < 1e-12 { 1e-12 } else { det };
    // the adjugate is the cofactors turned over
    [[co[0][0] / d, co[1][0] / d, co[2][0] / d], [co[0][1] / d, co[1][1] / d, co[2][1] / d], [co[0][2] / d, co[1][2] / d, co[2][2] / d]]
}

pub const IDENTITY: Mat3 = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]];

const BRADFORD: Mat3 = [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]];

/// Chromatic adaptation (Bradford): XYZ under one white → XYZ as it looks under another.
pub fn adapt(from: [f64; 2], to: [f64; 2]) -> Mat3 {
    if (from[0] - to[0]).abs() < 1e-6 && (from[1] - to[1]).abs() < 1e-6 {
        return IDENTITY;
    }
    let s = mul_v(&BRADFORD, xyz_of(from));
    let d = mul_v(&BRADFORD, xyz_of(to));
    let scale: Mat3 = [[d[0] / s[0], 0.0, 0.0], [0.0, d[1] / s[1], 0.0], [0.0, 0.0, d[2] / s[2]]];
    mul(&inv(&BRADFORD), &mul(&scale, &BRADFORD))
}

/// Linear RGB in one colour space → linear RGB in another, white onto white (relative colorimetric).
pub fn convert(src: &Primaries, dst: &Primaries) -> Mat3 {
    mul(&inv(&dst.to_xyz()), &mul(&adapt(src.w, dst.w), &src.to_xyz()))
}

/// The same with no adaptation of white (absolute colorimetric: DCI's white stays greenish on a D65 screen).
pub fn convert_absolute(src: &Primaries, dst: &Primaries) -> Mat3 {
    mul(&inv(&dst.to_xyz()), &src.to_xyz())
}

// ---------------------------------------------------------------------------------------------- curves
/// sRGB's curve: encoded → linear.
pub fn srgb_eotf(v: f64) -> f64 {
    if v <= 0.04045 { v / 12.92 } else { ((v + 0.055) / 1.055).powf(2.4) }
}

/// sRGB's curve: linear → encoded.
pub fn srgb_oetf(l: f64) -> f64 {
    if l <= 0.0031308 { l * 12.92 } else { 1.055 * l.powf(1.0 / 2.4) - 0.055 }
}

/// A tone response curve: what a channel's number becomes in light (0..1 → 0..1).
#[derive(Clone, Debug, PartialEq)]
pub enum Curve {
    Gamma(f64),
    /// ICC's parametric curves (types 0 to 4): g, a, b, c, d, e, f
    Param(u16, [f64; 7]),
    /// sampled evenly from 0 to 1
    Table(Vec<f64>),
}

impl Curve {
    pub fn eval(&self, x: f64) -> f64 {
        let x = x.clamp(0.0, 1.0);
        match self {
            Curve::Gamma(g) => x.powf(*g),
            Curve::Param(kind, p) => {
                let [g, a, b, c, d, e, f] = *p;
                let pw = |v: f64| if v <= 0.0 { 0.0 } else { v.powf(g) };
                match kind {
                    0 => pw(x),
                    1 => if x >= -b / a { pw(a * x + b) } else { 0.0 },
                    2 => if x >= -b / a { pw(a * x + b) + c } else { c },
                    3 => if x >= d { pw(a * x + b) } else { c * x },
                    _ => if x >= d { pw(a * x + b) + e } else { c * x + f },
                }
            }
            Curve::Table(t) => {
                if t.is_empty() {
                    return x;
                }
                if t.len() == 1 {
                    return t[0];
                }
                let at = x * (t.len() - 1) as f64;
                let i = (at.floor() as usize).min(t.len() - 2);
                let k = at - i as f64;
                t[i] * (1.0 - k) + t[i + 1] * k
            }
        }
    }

    /// The number that gives this much light (the curves only go up, so halving finds it).
    pub fn inverse(&self, y: f64) -> f64 {
        if let Curve::Gamma(g) = self {
            return y.clamp(0.0, 1.0).powf(1.0 / g);
        }
        let (mut lo, mut hi) = (0.0f64, 1.0f64);
        let rising = self.eval(1.0) >= self.eval(0.0);
        for _ in 0..48 {
            let mid = (lo + hi) / 2.0;
            if (self.eval(mid) < y) == rising { lo = mid } else { hi = mid }
        }
        (lo + hi) / 2.0
    }

    /// The single gamma closest to this curve (for an app's ICC picture, which the display pass draws with a named
    /// or a power curve): sRGB-like curves are called sRGB.
    pub fn nearest(&self) -> (bool, f64) {
        // relative, so the shadows count (a plain 2.2 is within 0.004 of sRGB in absolute terms, but a third darker
        // near black)
        let srgb_off: f64 = (1..50)
            .map(|i| i as f64 / 50.0)
            .map(|x| (self.eval(x) - srgb_eotf(x)).abs() / srgb_eotf(x).max(0.002))
            .fold(0.0, f64::max);
        if srgb_off < 0.03 {
            return (true, 2.2);
        }
        // the best power, by least squares in log space over the middle
        let (mut num, mut den) = (0.0, 0.0);
        for i in 2..19 {
            let x = i as f64 / 20.0;
            let y = self.eval(x).max(1e-6);
            num += x.ln() * y.ln();
            den += x.ln() * x.ln();
        }
        (false, if den > 0.0 { (num / den).clamp(1.0, 3.0) } else { 2.2 })
    }
}

/// Calibration curves (an ICC profile's vcgt): what each channel's number is changed to on its way to the screen.
#[derive(Clone, Debug, PartialEq)]
pub enum Vcgt {
    Table([Vec<f64>; 3]),
    /// gamma, min, max per channel
    Formula([[f64; 3]; 3]),
}

impl Vcgt {
    pub fn eval(&self, ch: usize, x: f64) -> f64 {
        let x = x.clamp(0.0, 1.0);
        match self {
            Vcgt::Table(t) => Curve::Table(t[ch].clone()).eval(x),
            Vcgt::Formula(f) => {
                let [g, lo, hi] = f[ch];
                lo + (hi - lo) * x.powf(g)
            }
        }
    }
}

// --------------------------------------------------------------------------------------------- profiles
/// What a screen can show: its colours (as a matrix to the ICC's D50 connection space), its response per channel,
/// and its calibration.
#[derive(Clone, Debug)]
pub struct DisplayProfile {
    /// what Settings shows ("Calibrated 2026-12-05", "From the display")
    pub name: String,
    /// "edid", or "file:" and the profile's path
    pub source: String,
    /// linear display RGB → XYZ, D50 (the ICC's connection space)
    pub to_xyz_d50: Mat3,
    pub trc: [Curve; 3],
    pub vcgt: Option<Vcgt>,
}

impl DisplayProfile {
    /// The screen's colours as xy, white taken as D65 (for apps asking, and for Settings).
    pub fn primaries(&self) -> Primaries {
        let back = adapt(D50, D65);
        let xy = |col: usize| {
            let v = mul_v(&back, [self.to_xyz_d50[0][col], self.to_xyz_d50[1][col], self.to_xyz_d50[2][col]]);
            let s = (v[0] + v[1] + v[2]).max(1e-9);
            [v[0] / s, v[1] / s]
        };
        Primaries { r: xy(0), g: xy(1), b: xy(2), w: D65 }
    }

    /// More colours than sRGB (a wide-gamut screen: P3, Adobe RGB or more)?
    pub fn wide(&self) -> bool {
        self.primaries().area() > Primaries::SRGB.area() * 1.12
    }

    /// Linear RGB in `src`'s colours → linear RGB for this screen (relative colorimetric through D50).
    pub fn matrix_from(&self, src: &Primaries) -> Mat3 {
        mul(&inv(&self.to_xyz_d50), &mul(&adapt(src.w, D50), &src.to_xyz()))
    }

    /// The same, white kept as it is (absolute colorimetric).
    pub fn matrix_from_absolute(&self, src: &Primaries) -> Mat3 {
        mul(&inv(&self.to_xyz_d50), &mul(&adapt(D65, D50), &src.to_xyz()))
    }

    /// The hardware curve for one channel, `n` long: the display pass writes linear light with sRGB's curve; this
    /// turns that into what this screen needs to show it (its own response, inverted), then the calibration, then
    /// `k` (night light's share of this channel).
    pub fn lut(&self, ch: usize, n: usize, k: f64) -> Vec<u16> {
        (0..n)
            .map(|i| {
                let v = i as f64 / (n.max(2) - 1) as f64;
                let drive = self.trc[ch].inverse(srgb_eotf(v));
                let calibrated = self.vcgt.as_ref().map_or(drive, |c| c.eval(ch, drive));
                (calibrated * k * 65535.0).round().clamp(0.0, 65535.0) as u16
            })
            .collect()
    }

    /// The same curve for the display hardware's own colour pipeline, which hands it linear light (after its degamma
    /// and colour matrix: udev.rs, the hardware path) rather than sRGB-encoded values.
    pub fn lut_linear(&self, ch: usize, n: usize, k: f64) -> Vec<u16> {
        (0..n)
            .map(|i| {
                let v = i as f64 / (n.max(2) - 1) as f64;
                let drive = self.trc[ch].inverse(v);
                let calibrated = self.vcgt.as_ref().map_or(drive, |c| c.eval(ch, drive));
                (calibrated * k * 65535.0).round().clamp(0.0, 65535.0) as u16
            })
            .collect()
    }

    /// Whether every sRGB colour is one this screen can show, so the display hardware's 3×3 matrix gives exactly what
    /// the colour pass would (it can't keep hue for colours outside the screen's range, as the pass does: a narrower
    /// screen stays with the pass).
    pub fn holds_srgb(&self) -> bool {
        let m = self.matrix_from(&Primaries::SRGB);
        (0..8).all(|corner| {
            let c = [(corner & 1) as f64, (corner >> 1 & 1) as f64, (corner >> 2 & 1) as f64];
            (0..3).all(|row| {
                let v = m[row][0] * c[0] + m[row][1] * c[1] + m[row][2] * c[2];
                (-0.002..=1.002).contains(&v)
            })
        })
    }

    /// From the primaries and gamma in a screen's EDID (bytes 23 and 25 to 34).
    pub fn from_edid(edid: &[u8]) -> Option<Self> {
        if edid.len() < 128 || edid[0..8] != [0, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0] {
            return None;
        }
        let lo = (edid[25] as u16, edid[26] as u16);
        let v = |hi: u8, bits: u16| ((hi as u16) << 2 | bits) as f64 / 1024.0;
        let p = Primaries {
            r: [v(edid[27], lo.0 >> 6 & 3), v(edid[28], lo.0 >> 4 & 3)],
            g: [v(edid[29], lo.0 >> 2 & 3), v(edid[30], lo.0 & 3)],
            b: [v(edid[31], lo.1 >> 6 & 3), v(edid[32], lo.1 >> 4 & 3)],
            w: [v(edid[33], lo.1 >> 2 & 3), v(edid[34], lo.1 & 3)],
        };
        if !p.plausible() {
            return None;
        }
        let gamma = if edid[23] == 0xFF { 2.2 } else { (edid[23] as f64 + 100.0) / 100.0 };
        let g = if (1.0..=3.5).contains(&gamma) { gamma } else { 2.2 };
        Some(Self {
            name: "From the display".into(),
            source: "edid".into(),
            to_xyz_d50: mul(&adapt(p.w, D50), &p.to_xyz()),
            trc: [Curve::Gamma(g), Curve::Gamma(g), Curve::Gamma(g)],
            vcgt: None,
        })
    }

    /// From an ICC profile (version 2 or 4) with red, green and blue colorants and tone curves: what calibration
    /// software makes for a screen (DisplayCAL, ArgyllCMS, a display maker's). LUT-only profiles aren't read.
    pub fn from_icc(data: &[u8], source: &str) -> Result<Self, String> {
        let icc = Icc::parse(data)?;
        if icc.colour_space != *b"RGB " {
            return Err("That profile isn't for an RGB screen.".into());
        }
        let xyz = |sig: &[u8; 4]| icc.xyz(sig).ok_or_else(|| "That profile has only tables (no colorants), which Huginn can't use for a screen yet. Make a profile with a matrix (in DisplayCAL: Profile type, \"XYZ LUT + matrix\" or \"Single curve + matrix\").".to_string());
        let (r, g, b) = (xyz(b"rXYZ")?, xyz(b"gXYZ")?, xyz(b"bXYZ")?);
        let m: Mat3 = [[r[0], g[0], b[0]], [r[1], g[1], b[1]], [r[2], g[2], b[2]]];
        let curve = |sig: &[u8; 4]| icc.curve(sig).unwrap_or(Curve::Gamma(2.2));
        let trc = [curve(b"rTRC"), curve(b"gTRC"), curve(b"bTRC")];
        let name = icc.description().unwrap_or_else(|| "Colour profile".into());
        let profile = Self { name, source: source.into(), to_xyz_d50: m, trc, vcgt: icc.vcgt() };
        if !profile.primaries().plausible() {
            return Err("That profile's colours don't make sense.".into());
        }
        Ok(profile)
    }
}

/// An ICC profile's header and tags.
pub struct Icc<'a> {
    data: &'a [u8],
    pub class: [u8; 4],
    pub colour_space: [u8; 4],
    tags: Vec<([u8; 4], usize, usize)>,
}

fn be32(d: &[u8], at: usize) -> Option<u32> {
    d.get(at..at + 4).map(|b| u32::from_be_bytes([b[0], b[1], b[2], b[3]]))
}

fn be16(d: &[u8], at: usize) -> Option<u16> {
    d.get(at..at + 2).map(|b| u16::from_be_bytes([b[0], b[1]]))
}

fn s15f16(d: &[u8], at: usize) -> Option<f64> {
    be32(d, at).map(|v| v as i32 as f64 / 65536.0)
}

impl<'a> Icc<'a> {
    pub fn parse(data: &'a [u8]) -> Result<Self, String> {
        if data.len() < 132 || data.get(36..40) != Some(b"acsp") {
            return Err("That isn't an ICC colour profile.".into());
        }
        let four = |at: usize| -> [u8; 4] { [data[at], data[at + 1], data[at + 2], data[at + 3]] };
        let count = be32(data, 128).unwrap_or(0) as usize;
        if count > 200 {
            return Err("That profile is damaged.".into());
        }
        let mut tags = Vec::new();
        for i in 0..count {
            let at = 132 + i * 12;
            let (Some(off), Some(size)) = (be32(data, at + 4), be32(data, at + 8)) else { break };
            let (off, size) = (off as usize, size as usize);
            if off.checked_add(size).is_some_and(|end| end <= data.len()) {
                tags.push((four(at), off, size));
            }
        }
        Ok(Self { data, class: four(12), colour_space: four(16), tags })
    }

    fn tag(&self, sig: &[u8; 4]) -> Option<&'a [u8]> {
        self.tags.iter().find(|t| &t.0 == sig).map(|t| &self.data[t.1..t.1 + t.2])
    }

    pub fn xyz(&self, sig: &[u8; 4]) -> Option<[f64; 3]> {
        let t = self.tag(sig)?;
        (t.get(0..4) == Some(b"XYZ ")).then_some(())?;
        Some([s15f16(t, 8)?, s15f16(t, 12)?, s15f16(t, 16)?])
    }

    pub fn curve(&self, sig: &[u8; 4]) -> Option<Curve> {
        let t = self.tag(sig)?;
        match t.get(0..4)? {
            b"curv" => {
                let n = be32(t, 8)? as usize;
                match n {
                    0 => Some(Curve::Gamma(1.0)),
                    1 => Some(Curve::Gamma(be16(t, 12)? as f64 / 256.0)),
                    _ if n <= 65536 => Some(Curve::Table((0..n).map(|i| be16(t, 12 + i * 2).map(|v| v as f64 / 65535.0)).collect::<Option<_>>()?)),
                    _ => None,
                }
            }
            b"para" => {
                let kind = be16(t, 8)?;
                let n = [1, 3, 4, 5, 7].get(kind as usize).copied()?;
                let mut p = [1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0];
                for (i, v) in p.iter_mut().enumerate().take(n) {
                    *v = s15f16(t, 12 + i * 4)?;
                }
                Some(Curve::Param(kind, p))
            }
            _ => None,
        }
    }

    /// The profile's name: 'desc' (version 2, ASCII) or 'mluc' (version 4, the first record, UTF-16).
    pub fn description(&self) -> Option<String> {
        let t = self.tag(b"desc")?;
        let text = match t.get(0..4)? {
            b"desc" => {
                let n = be32(t, 8)? as usize;
                String::from_utf8_lossy(t.get(12..12 + n.min(t.len().saturating_sub(12)))?).trim_end_matches('\0').to_string()
            }
            b"mluc" => {
                let (len, off) = (be32(t, 20)? as usize, be32(t, 24)? as usize);
                let raw = t.get(off..off + len)?;
                let units: Vec<u16> = raw.chunks_exact(2).map(|c| u16::from_be_bytes([c[0], c[1]])).collect();
                String::from_utf16_lossy(&units).trim_end_matches('\0').to_string()
            }
            _ => return None,
        };
        let text = text.trim().to_string();
        (!text.is_empty()).then_some(text)
    }

    /// Calibration curves ('vcgt', Apple's tag, which every calibration tool writes).
    pub fn vcgt(&self) -> Option<Vcgt> {
        let t = self.tag(b"vcgt")?;
        if t.get(0..4)? != b"vcgt" {
            return None;
        }
        match be32(t, 8)? {
            0 => {
                let (channels, entries, size) = (be16(t, 12)? as usize, be16(t, 14)? as usize, be16(t, 16)? as usize);
                if !(channels == 1 || channels == 3) || entries < 2 || !(size == 1 || size == 2) {
                    return None;
                }
                let read = |c: usize| -> Option<Vec<f64>> {
                    (0..entries)
                        .map(|i| {
                            let at = 18 + (c * entries + i) * size;
                            if size == 1 { t.get(at).map(|v| *v as f64 / 255.0) } else { be16(t, at).map(|v| v as f64 / 65535.0) }
                        })
                        .collect()
                };
                let r = read(0)?;
                let (g, b) = if channels == 3 { (read(1)?, read(2)?) } else { (r.clone(), r.clone()) };
                Some(Vcgt::Table([r, g, b]))
            }
            1 => {
                let mut f = [[1.0, 0.0, 1.0]; 3];
                for (c, row) in f.iter_mut().enumerate() {
                    for (k, v) in row.iter_mut().enumerate() {
                        *v = s15f16(t, 12 + (c * 3 + k) * 4)?;
                    }
                }
                Some(Vcgt::Formula(f))
            }
            _ => None,
        }
    }
}

/// An app's ICC picture (wp-color-management's ICC creator): its colours and the nearest curve the display pass
/// draws with. `(primaries, srgb curve?, gamma)`.
pub fn app_profile(data: &[u8]) -> Result<(Primaries, bool, f64), String> {
    let p = DisplayProfile::from_icc(data, "app")?;
    let (srgb, gamma) = p.trc[1].nearest();
    Ok((p.primaries(), srgb, gamma))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: f64, b: f64, by: f64) -> bool {
        (a - b).abs() < by
    }

    #[test]
    fn srgb_to_xyz_is_the_known_matrix() {
        let m = Primaries::SRGB.to_xyz();
        assert!(close(m[0][0], 0.4124, 1e-3) && close(m[0][1], 0.3576, 1e-3) && close(m[0][2], 0.1805, 1e-3));
        assert!(close(m[1][0], 0.2126, 1e-3) && close(m[1][1], 0.7152, 1e-3) && close(m[1][2], 0.0722, 1e-3));
        assert!(close(m[2][2], 0.9505, 1e-3));
    }

    #[test]
    fn bt2020_to_srgb_matches_the_shaders_old_constant() {
        // look.rs used this matrix before (BT.2020 → BT.709)
        let m = convert(&Primaries::BT2020, &Primaries::SRGB);
        assert!(close(m[0][0], 1.6605, 2e-3) && close(m[0][1], -0.5876, 2e-3) && close(m[0][2], -0.0728, 2e-3));
        assert!(close(m[1][0], -0.1246, 2e-3) && close(m[1][1], 1.1329, 2e-3));
        assert!(close(m[2][2], 1.1187, 2e-3));
    }

    #[test]
    fn white_stays_white_and_matrices_invert() {
        for p in [Primaries::DISPLAY_P3, Primaries::ADOBE_RGB, Primaries::BT2020, Primaries::DCI_P3, Primaries::NTSC, Primaries::PAL_M] {
            let m = convert(&p, &Primaries::SRGB);
            let w = mul_v(&m, [1.0, 1.0, 1.0]);
            assert!(w.iter().all(|v| close(*v, 1.0, 2e-3)), "{p:?} white → {w:?}");
            let back = mul(&convert(&Primaries::SRGB, &p), &m);
            for (i, row) in back.iter().enumerate() {
                for (j, v) in row.iter().enumerate() {
                    assert!(close(*v, if i == j { 1.0 } else { 0.0 }, 1e-6));
                }
            }
        }
    }

    #[test]
    fn curves_and_their_inverses() {
        for c in [Curve::Gamma(2.2), Curve::Param(3, [2.4, 1.0 / 1.055, 0.055 / 1.055, 1.0 / 12.92, 0.04045, 0.0, 0.0]), Curve::Table((0..256).map(|i| (i as f64 / 255.0).powf(1.8)).collect())] {
            for i in 0..=20 {
                let x = i as f64 / 20.0;
                assert!(close(c.inverse(c.eval(x)), x, 2e-3), "{c:?} at {x}");
            }
        }
        // ICC's sRGB parametric curve is sRGB's
        let p = Curve::Param(3, [2.4, 1.0 / 1.055, 0.055 / 1.055, 1.0 / 12.92, 0.04045, 0.0, 0.0]);
        assert!(close(p.eval(0.5), srgb_eotf(0.5), 1e-6));
        assert!(p.nearest().0);
        assert!(!Curve::Gamma(2.6).nearest().0 && close(Curve::Gamma(2.6).nearest().1, 2.6, 0.02));
    }

    /// An ICC version 2 display profile, written here: colorants, curves, a description and a vcgt.
    pub fn sample_icc(p: &Primaries, gamma: f64, vcgt_gamma: Option<f64>) -> Vec<u8> {
        let to = mul(&adapt(p.w, D50), &p.to_xyz());
        let fixed = |v: f64| ((v * 65536.0).round() as i32).to_be_bytes();
        let xyz = |c: usize| {
            let mut t = b"XYZ \0\0\0\0".to_vec();
            for r in 0..3 {
                t.extend_from_slice(&fixed(to[r][c]));
            }
            t
        };
        let mut curv = b"curv\0\0\0\0".to_vec();
        curv.extend_from_slice(&1u32.to_be_bytes());
        curv.extend_from_slice(&((gamma * 256.0).round() as u16).to_be_bytes());
        curv.extend_from_slice(&[0, 0]);
        let name = b"Test screen";
        let mut desc = b"desc\0\0\0\0".to_vec();
        desc.extend_from_slice(&(name.len() as u32 + 1).to_be_bytes());
        desc.extend_from_slice(name);
        desc.push(0);
        desc.extend_from_slice(&[0; 79]);
        let mut tags: Vec<([u8; 4], Vec<u8>)> =
            vec![(*b"rXYZ", xyz(0)), (*b"gXYZ", xyz(1)), (*b"bXYZ", xyz(2)), (*b"rTRC", curv.clone()), (*b"gTRC", curv.clone()), (*b"bTRC", curv), (*b"desc", desc)];
        if let Some(vg) = vcgt_gamma {
            let mut v = b"vcgt\0\0\0\0".to_vec();
            v.extend_from_slice(&0u32.to_be_bytes());
            v.extend_from_slice(&3u16.to_be_bytes());
            v.extend_from_slice(&256u16.to_be_bytes());
            v.extend_from_slice(&2u16.to_be_bytes());
            for _ in 0..3 {
                for i in 0..256 {
                    v.extend_from_slice(&(((i as f64 / 255.0).powf(vg) * 65535.0).round() as u16).to_be_bytes());
                }
            }
            tags.push((*b"vcgt", v));
        }
        let mut out = vec![0u8; 128];
        out[12..16].copy_from_slice(b"mntr");
        out[16..20].copy_from_slice(b"RGB ");
        out[20..24].copy_from_slice(b"XYZ ");
        out[36..40].copy_from_slice(b"acsp");
        out.extend_from_slice(&(tags.len() as u32).to_be_bytes());
        let mut at = 128 + 4 + tags.len() * 12;
        let mut body = Vec::new();
        for (sig, data) in &tags {
            out.extend_from_slice(sig);
            out.extend_from_slice(&(at as u32).to_be_bytes());
            out.extend_from_slice(&(data.len() as u32).to_be_bytes());
            body.extend_from_slice(data);
            while body.len() % 4 != 0 {
                body.push(0);
            }
            at = 128 + 4 + tags.len() * 12 + body.len();
        }
        out.extend_from_slice(&body);
        let size = out.len() as u32;
        out[0..4].copy_from_slice(&size.to_be_bytes());
        out
    }

    #[test]
    fn reads_an_icc_display_profile() {
        let data = sample_icc(&Primaries::DISPLAY_P3, 2.2, Some(1.1));
        let p = DisplayProfile::from_icc(&data, "file:/x.icc").unwrap();
        assert_eq!(p.name, "Test screen");
        let prim = p.primaries();
        assert!(close(prim.r[0], 0.680, 3e-3) && close(prim.g[1], 0.690, 3e-3) && close(prim.b[0], 0.150, 3e-3), "{prim:?}");
        assert!(p.wide());
        assert!(matches!(p.trc[0], Curve::Gamma(g) if close(g, 2.2, 0.01)));
        assert!(p.vcgt.is_some());
        // sRGB white goes to the screen's white; sRGB's red is inside P3 (no channel below 0)
        let m = p.matrix_from(&Primaries::SRGB);
        assert!(mul_v(&m, [1.0, 1.0, 1.0]).iter().all(|v| close(*v, 1.0, 3e-3)));
        assert!(mul_v(&m, [1.0, 0.0, 0.0]).iter().all(|v| *v > -1e-3));
        // the hardware curve: black stays black, white is the calibration's white, and it rises
        let lut = p.lut(0, 1024, 1.0);
        assert_eq!(lut[0], 0);
        assert!(lut[1023] > 65000);
        assert!(lut.windows(2).all(|w| w[1] >= w[0]));
        // an sRGB screen with a plain 2.2 curve isn't wide
        let plain = DisplayProfile::from_icc(&sample_icc(&Primaries::SRGB, 2.2, None), "file:/y.icc").unwrap();
        assert!(!plain.wide());
        let (srgb_like, g) = plain.trc[1].nearest();
        assert!(!srgb_like && close(g, 2.2, 0.02));
    }

    #[test]
    fn the_hardware_path_matches_the_pass() {
        // a wide screen (Display P3's primaries, gamma 2.2, a calibration curve)
        let p3 = Primaries { r: [0.68, 0.32], g: [0.265, 0.69], b: [0.15, 0.06], w: D65 };
        let wide = DisplayProfile::from_icc(&sample_icc(&p3, 2.2, Some(1.1)), "file:/p3.icc").unwrap();
        assert!(wide.holds_srgb(), "every sRGB colour fits a P3 screen");
        // its linear-light curve at sRGB's linear value gives what the pass's curve gives at the encoded one
        let (n, m) = (4096, 1024);
        let linear = wide.lut_linear(1, n, 1.0);
        let encoded = wide.lut(1, m, 1.0);
        for i in (0..m).step_by(37) {
            let lin = srgb_eotf(i as f64 / (m - 1) as f64);
            let at = lin * (n - 1) as f64;
            let (lo, hi) = (at.floor() as usize, (at.ceil() as usize).min(n - 1));
            let got = linear[lo] as f64 + (linear[hi] as f64 - linear[lo] as f64) * (at - lo as f64);
            assert!((got - encoded[i] as f64).abs() < 700.0, "at {i}: {got} vs {}", encoded[i]);
        }
        // a narrower screen than sRGB stays with the pass (it keeps hue where the hardware would clip)
        let narrow = Primaries { r: [0.60, 0.34], g: [0.32, 0.55], b: [0.16, 0.08], w: D65 };
        let small = DisplayProfile::from_icc(&sample_icc(&narrow, 2.2, None), "file:/n.icc").unwrap();
        assert!(!small.holds_srgb());
    }

    #[test]
    fn refuses_what_isnt_a_profile() {
        assert!(DisplayProfile::from_icc(b"hello", "x").is_err());
        assert!(DisplayProfile::from_icc(&[0u8; 400], "x").is_err());
        let mut bad = sample_icc(&Primaries::SRGB, 2.2, None);
        bad[128..132].copy_from_slice(&5000u32.to_be_bytes());
        assert!(DisplayProfile::from_icc(&bad, "x").is_err());
    }

    #[test]
    fn reads_edid_primaries() {
        let mut e = vec![0u8; 128];
        e[0..8].copy_from_slice(&[0, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0]);
        e[23] = 120; // gamma 2.2
        let put = |e: &mut Vec<u8>, i: usize, v: f64| {
            let n = (v * 1024.0).round() as u16;
            e[27 + i] = (n >> 2) as u8;
            let (byte, shift) = if i < 4 { (25, 6 - 2 * i) } else { (26, 6 - 2 * (i - 4)) };
            e[byte] |= ((n & 3) << shift) as u8;
        };
        for (i, v) in [0.680, 0.320, 0.265, 0.690, 0.150, 0.060, 0.3127, 0.3290].iter().enumerate() {
            put(&mut e, i, *v);
        }
        let p = DisplayProfile::from_edid(&e).unwrap();
        let prim = p.primaries();
        assert!(close(prim.r[0], 0.680, 2e-3) && close(prim.g[0], 0.265, 2e-3) && close(prim.b[1], 0.060, 2e-3), "{prim:?}");
        assert!(matches!(p.trc[0], Curve::Gamma(g) if close(g, 2.2, 1e-9)));
        assert!(DisplayProfile::from_edid(&[0u8; 128]).is_none());
    }
}
