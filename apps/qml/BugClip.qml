import QtQuick
import QtMultimedia

// A bug report's clip (the game's last 30 seconds), in Forge's bug report view. Kept in a file of its own so that
// a computer without video support still opens Forge (the view then shows the screenshot).
Item {
    id: clip
    property url source
    property url poster
    readonly property bool playing: player.playbackState === MediaPlayer.PlayingState
    readonly property real position: player.position
    readonly property real duration: player.duration
    property bool started: false
    readonly property string problem: player.error !== MediaPlayer.NoError ? (player.errorString || "The clip couldn't be played.") : ""
    property alias muted: sound.muted
    function toggle() { if (problem) return; if (playing) player.pause(); else { started = true; player.play() } }
    function seek(ms) { if (problem) return; started = true; player.position = Math.max(0, Math.min(duration, ms)) }
    MediaPlayer { id: player; source: clip.source; videoOutput: out; audioOutput: AudioOutput { id: sound; volume: 0.8 } }
    VideoOutput { id: out; anchors.fill: parent; fillMode: VideoOutput.PreserveAspectFit }
    // the picture until it plays, and again if the clip can't be played (with why), never a black box
    Image { anchors.fill: parent; visible: (!clip.started || clip.problem !== "") && clip.poster != ""; source: clip.poster; fillMode: Image.PreserveAspectFit; asynchronous: true }
    Rectangle { visible: clip.problem !== ""; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 8 } height: why.implicitHeight + 12; radius: 8
        color: "#C0000000"
        Text { id: why; anchors { fill: parent; margins: 6 } wrapMode: Text.WordWrap; color: "white"; font.pixelSize: 11; text: "The clip couldn't be played: " + clip.problem } }
}
