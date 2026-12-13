import QtQuick
import QtMultimedia

// The real playback engine (Qt Multimedia). Kept in its own file so previews with sample content never load it.
// Eclipsa Audio (IAMF): Qt can't render it, so while a file's sound is Eclipsa Audio the player plays with its own sound
// off, for the picture and the clock, and Eclipsa (huginn_iamf, in Music and Video) plays the rendered 7.1.4 in step.
Item {
    id: eng
    property alias player: mp
    property alias audio: out
    property bool hasVideo: mp.hasVideo
    readonly property bool hasEclipsa: typeof Eclipsa !== "undefined" && Eclipsa !== null
    readonly property bool eclipsa: hasEclipsa && Eclipsa.active        // this file's sound is Eclipsa Audio
    readonly property string eclipsaStatus: hasEclipsa ? Eclipsa.status : ""
    signal ended()
    signal loaded()                         // a new file is ready to play (its length is known: a place to carry on from can be set)
    AudioOutput { id: out; volume: 0.75 }
    MediaPlayer { id: mp; videoOutput: screen; audioOutput: eng.eclipsa ? null : out
        onSourceChanged: if (eng.hasEclipsa) Eclipsa.open(source.toString())
        onMediaStatusChanged: { if (mediaStatus === MediaPlayer.EndOfMedia) eng.ended(); else if (mediaStatus === MediaPlayer.LoadedMedia || mediaStatus === MediaPlayer.BufferedMedia) eng.loaded() } }
    VideoOutput { id: screen; anchors.fill: parent }
    Timer { interval: 200; repeat: true; running: eng.eclipsa
        onTriggered: Eclipsa.sync(mp.playbackState === MediaPlayer.PlayingState, mp.position, mp.playbackRate, out.volume, out.muted)
        onRunningChanged: if (!running && eng.hasEclipsa) Eclipsa.stop() }
}
