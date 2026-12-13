import QtQuick

// A scene wallpaper: one of the painted scenes (Haust, Myrkviðr, Yggdrasil, Sunna, Hvergelmir, Draupnir, Sköll,
// Miðgarðr, Ginnungagap) in layers that slide at their own depths, the near ones furthest, with the scene's moving
// things on top (falling leaves, rain, waterfall foam, motes, mist, and the space scenes' turning subjects).
//
// The layers are painted here, on the graphics card, once (scenes/<scene>.frag.qsb with `layerSel` 1, 2, 3, each a
// little larger than the screen so it has room to slide), and painted again only when the sun has moved. Then each
// frame only slides them and draws the moving layer (scenes/<scene>.particles.frag.qsb). When the pointer is over the
// desktop the layers follow it; otherwise each scene makes its own slow move: in along Haust's path, sideways past
// Myrkviðr's trunks, up Yggdrasil toward the crown, afloat on Sunna's fjord, circling in to Hvergelmir, round Draupnir's
// ring, a slow figure of eight at Sköll, along an arc over Miðgarðr, in and out of Ginnungagap.
//
// The sun follows the clock (sunrise and sunset in minutes after midnight), or the appearance (day for light, night for
// dark) with `followSun: false`. Without a graphics card, or where painting is too slow, the scene's still shows.
Item {
    id: sw
    property string scene: "haust"
    property bool moving: true
    property real pace: 1.0
    property real time: 30.0                          // where the moving layer is in its motion
    property bool dark: true                          // the appearance, for when the sun doesn't follow the clock
    property bool followSun: true
    property int sunrise: 420                         // minutes after midnight (huginn_sun.py works them out)
    property int sunset: 1140
    property point pointer: Qt.point(0, 0)            // -1 … 1 each way: where the pointer is over the desktop
    property bool pointerActive: false
    property real amp: 0.032                          // the foreground's furthest slide, as a share of the height
    readonly property var depth: ({ bg: 0.12, mg: 0.40, fg: 1.0 })   // how far each layer slides, and grows, for one move
    readonly property string base: Qt.resolvedUrl("scenes/")

    // the colours the scenes were painted in: the Sunna realm's (tokens.json), night tints with the amber and coral glow
    property color tintA: "#2A1C14"
    property color tintB: "#24161C"
    property color glowA: "#FFB547"
    property color glowB: "#FF6F7D"

    // which layers a scene paints: the space scenes are a painted sky with their subject drawn live over it
    readonly property int painted: ({ draupnir: 1, skoll: 1, midgard: 1, hvergelmir: 1, ginnungagap: 2 })[scene] || 3

    // each scene's own move while the pointer is away: what it does, how long one round takes (seconds), how far in it
    // goes (the foreground's growth; the nearer a layer, the more it grows) and the point it moves in toward (zoomAt)
    readonly property var presets: ({
        haust:       { motion: "walk",    period: 36, zoom: 0.09, zoomAt: Qt.point(0.03, 0.43) },
        myrkvidr:    { motion: "truck",   period: 36 },
        yggdrasil:   { motion: "crane",   period: 40 },
        sunna:       { motion: "float",   period: 40 },
        hvergelmir:  { motion: "spiral",  period: 40, zoom: 0.20, zoomAt: Qt.point(0.10, 0.52) },
        draupnir:    { motion: "orbit",   period: 48 },
        skoll:       { motion: "drift",   period: 48 },
        midgard:     { motion: "swing",   period: 40 },
        ginnungagap: { motion: "breathe", period: 44, zoom: 0.15, zoomAt: Qt.point(0.10, 0.52) } })
    readonly property var preset: presets[scene] || { motion: "drift", period: 48 }
    readonly property real zoom: preset.zoom || 0
    readonly property point zoomAt: preset.zoomAt !== undefined ? preset.zoomAt : Qt.point(0, 0.5)

    // where the layers have slid to (-1 … 1 each way) and how far in (0 … 1), eased toward the pointer or the move
    property real sx: 0
    property real sy: 0
    property real sz: 0
    property real wander: 0
    property real speed: moving ? 1 : 0

    // ---------------------------------------------------------------- the sun
    // Four tuned moments (dawn, day, dusk, night) the sun moves between as the clock goes round: by day from dawn to
    // full day over the first quarter of the daylight, full day until the last quarter, then to dusk; after sunset down
    // to night over an hour, and back up to dawn over the hour before sunrise.
    readonly property var moments: ({ dawn: [0.24, 0.16, 0.0], day: [0.34, 0.50, 0.5], dusk: [-0.27, 0.15, 1.0], night: [-0.30, -0.30, 1.0] })
    property int minute: 0                           // minutes after midnight, now
    function stamp() { var d = new Date(); minute = d.getHours() * 60 + d.getMinutes() }
    Timer { interval: 60000; running: sw.followSun; repeat: true; triggeredOnStart: true; onTriggered: sw.stamp() }
    function blend(a, b, k) { k = Math.max(0, Math.min(1, k)); k = k * k * (3 - 2 * k)
        return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k] }
    function sunAt(m) {
        var M = sw.moments, rise = sw.sunrise, set = Math.max(sw.sunset, rise + 60), lit = set - rise
        if (m >= rise && m <= set) {
            var f = (m - rise) / lit
            return f < 0.25 ? blend(M.dawn, M.day, f / 0.25) : f > 0.75 ? blend(M.day, M.dusk, (f - 0.75) / 0.25) : M.day
        }
        var after = (m - set + 1440) % 1440, before = (rise - m + 1440) % 1440
        if (after < 60) return blend(M.dusk, M.night, after / 60)
        if (before < 60) return blend(M.dawn, M.night, before / 60)
        return M.night
    }
    readonly property var sunNow: followSun ? sunAt(minute) : (dark ? moments.night : moments.day)
    readonly property vector3d sun: Qt.vector3d(sunNow[0], sunNow[1], sunNow[2])
    readonly property real day: Math.max(0, Math.min(1, (sunNow[1] + 0.3) / 0.8))
    // what the layers were last painted for: they're painted again when the sun has moved enough to see
    property vector3d paintedSun: sun
    onSunChanged: if (Math.abs(sun.x - paintedSun.x) + Math.abs(sun.y - paintedSun.y) + Math.abs(sun.z - paintedSun.z) > 0.01) paintedSun = sun

    // ---------------------------------------------------------------- drawing
    readonly property bool gpu: [GraphicsInfo.OpenGL, GraphicsInfo.Vulkan, GraphicsInfo.Metal, GraphicsInfo.Direct3D11,
                                 GraphicsInfo.Direct3D12].indexOf(GraphicsInfo.api) >= 0
    property bool slow: false                         // painting it held things up too long: the still, for good
    readonly property bool still: !gpu || slow || moving_.status === ShaderEffect.Error
    readonly property bool shown: still ? stillPicture.status === Image.Ready : moving_.status === ShaderEffect.Compiled

    // the painted size: a tenth larger than the screen each way, and no larger than 2816 across (the scenes are soft)
    readonly property real over: 1.1
    readonly property size paintSize: {
        var w = Math.max(1, width * over), h = Math.max(1, height * over), k = Math.min(1, 2816 / w)
        return Qt.size(Math.round(w * k), Math.round(h * k))
    }

    FrameAnimation {
        running: sw.visible && !sw.still && (sw.moving || sw.speed > 0.001 || Math.abs(sw.sx) + Math.abs(sw.sy) + sw.sz > 0.001)
        property int frames: 0
        property real spent: 0
        onTriggered: {
            frames += 1
            if (frames > 3 && frames < 200) {                // too slow to move (drawing in software): rest on the still
                spent += frameTime
                if (spent > 1.5 && (frames - 3) / spent < 10) sw.slow = true
            }
            var dt = Math.min(frameTime, 0.1)
            sw.speed += ((sw.moving ? 1 : 0) - sw.speed) * Math.min(1, dt * 1.1)
            sw.time += dt * sw.speed * sw.pace
            sw.wander = (sw.wander + dt * sw.speed / Math.max(sw.preset.period, 1)) % 1
            var m = sw.moving ? sw.moveAt(sw.preset.motion, sw.wander) : [0, 0, 0]
            if (sw.moving && sw.pointerActive) {             // the pointer leads; a move in carries on under it
                m[0] = Math.max(-1, Math.min(1, sw.pointer.x)); m[1] = Math.max(-1, Math.min(1, sw.pointer.y))
            }
            var ease = Math.min(1, dt * 2.0)
            sw.sx += (m[0] - sw.sx) * ease
            sw.sy += (m[1] - sw.sy) * ease
            sw.sz += (m[2] - sw.sz) * ease
        }
    }
    // where the view is at u (0 … 1 round its period): the slide x, y (-1 … 1, times amp) and how far in, 0 … 1
    function moveAt(kind, u) {
        var a = 2 * Math.PI * u, s = Math.sin(a), c = Math.cos(a), into = 0.5 - 0.5 * c
        switch (kind) {
        case "walk":    return [0.22 * s, 0, into]
        case "truck":   return [s, 0, 0]
        case "crane":   return [0.15 * s, craneY(u), 0]
        case "float":   return [0.8 * s, 0.18 * Math.sin(3 * a + 0.6), 0]
        case "spiral":  return [0.4 * Math.sin(2 * a), 0.4 * Math.cos(2 * a), into]
        case "orbit":   return [0.85 * s, 0.5 * c, 0]
        case "swing":   return [s, 0.55 * s * s - 0.27, 0]
        case "breathe": return [0.5 * s, -0.3 * s, into]
        default:        return [0.7 * s, 0.35 * Math.sin(2 * a), 0]          // drift: a slow figure of eight
        }
    }
    function craneY(u) {                               // up, a pause at the top, down, a pause at the bottom
        function smoother(t) { t = Math.min(1, Math.max(0, t)); return t * t * t * (t * (t * 6 - 15) + 10) }
        if (u < 0.4) return 1 - 2 * smoother(u / 0.4)
        if (u < 0.5) return -1
        if (u < 0.9) return -1 + 2 * smoother((u - 0.5) / 0.4)
        return 1
    }
    function zoomOf(d) { return 1 + sw.zoom * d * sw.sz }

    // the still: until the layers are painted, and for good without a graphics card
    readonly property url stillSource: scene ? base + "stills/" + scene + (day > 0.5 ? "-day" : "") + ".jpg" : ""
    Image {
        id: stillPicture
        anchors.fill: parent
        visible: sw.still || !sw.layersReady
        source: sw.stillSource
        fillMode: Image.PreserveAspectCrop
        sourceSize.width: 2560
        asynchronous: true; cache: true
    }

    // One depth: painted once into a texture (over black and white in the one pass, see shaders/scenes/main.glsl), then
    // slid and grown each frame. `ready` once its first painting is done.
    property int paintedCount: 0
    readonly property bool layersReady: paintedCount >= painted
    onSceneChanged: paintedCount = 0
    component Depth: Item {
        id: depthItem
        property int sel: 1                           // which depth: 1 background, 2 midground, 3 foreground
        property real d: 0
        property bool done: false
        visible: !sw.still && sel <= sw.painted
        width: sw.width * sw.over
        height: sw.height * sw.over
        x: (sw.width - width) / 2 + sw.sx * sw.amp * d * sw.height
        y: (sw.height - height) / 2 - sw.sy * sw.amp * d * sw.height
        transform: Scale {
            origin.x: depthItem.width / 2 + sw.zoomAt.x * sw.height
            origin.y: depthItem.height / 2 - (sw.zoomAt.y - 0.5) * sw.height
            xScale: sw.zoomOf(depthItem.d)
            yScale: sw.zoomOf(depthItem.d)
        }
        ShaderEffect {
            id: painter
            anchors.fill: parent
            fragmentShader: sw.base + sw.scene + ".frag.qsb"      // (an empty one would be Qt's own, wanting a `source`)
            property real time: 40.0
            property real day: sw.day
            property size res: sw.paintSize
            property color tintA: sw.tintA
            property color tintB: sw.tintB
            property color glowA: sw.glowA
            property color glowB: sw.glowB
            property vector3d sun: sw.paintedSun
            property real overscan: sw.over
            property int layerSel: depthItem.sel
            onStatusChanged: if (status === ShaderEffect.Compiled) canvas.scheduleUpdate()
        }
        ShaderEffectSource {
            id: canvas
            anchors.fill: parent
            sourceItem: painter
            hideSource: true
            live: false
            textureSize: sw.paintSize
            smooth: true
            mipmap: true
            onScheduledUpdateCompleted: if (!depthItem.done) { depthItem.done = true; sw.paintedCount += 1 }
        }
        Connections {
            target: sw
            function onPaintedSunChanged() { canvas.scheduleUpdate() }
            function onDayChanged() { canvas.scheduleUpdate() }
            function onPaintSizeChanged() { canvas.scheduleUpdate() }
            function onSceneChanged() { depthItem.done = false; canvas.scheduleUpdate() }
        }
    }
    Depth { sel: 1; d: sw.depth.bg }
    Depth { sel: 2; d: sw.depth.mg }
    Depth { sel: 3; d: sw.depth.fg }

    // the moving layer, on top: premultiplied, and it lays the vignette and the dither over the whole picture
    ShaderEffect {
        id: moving_
        anchors.fill: parent
        visible: !sw.still && sw.layersReady
        fragmentShader: sw.gpu && sw.scene ? sw.base + sw.scene + ".particles.frag.qsb" : ""
        property real time: sw.time
        property real day: sw.day
        property size res: Qt.size(width, height)
        property color tintA: sw.tintA
        property color tintB: sw.tintB
        property color glowA: sw.glowA
        property color glowB: sw.glowB
        property vector3d sun: sw.sun
        // each layer's slide (x, y) and growth (z), so what the moving layer draws on a layer stays on it
        property vector3d shiftBG: Qt.vector3d(sw.sx * sw.amp * sw.depth.bg, sw.sy * sw.amp * sw.depth.bg, sw.zoomOf(sw.depth.bg))
        property vector3d shiftMG: Qt.vector3d(sw.sx * sw.amp * sw.depth.mg, sw.sy * sw.amp * sw.depth.mg, sw.zoomOf(sw.depth.mg))
        property vector3d shiftFG: Qt.vector3d(sw.sx * sw.amp * sw.depth.fg, sw.sy * sw.amp * sw.depth.fg, sw.zoomOf(sw.depth.fg))
        property point zoomAt: sw.zoomAt
        property real fit: 1.0                         // the layers are painted for this screen's own shape
    }
}
