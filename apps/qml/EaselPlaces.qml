import QtQuick

// Where Easel asks for a picture, a folder, or a place to save: always the desktop's own windows (Picker). Each function
// takes `then`, called with what was chosen. A closed window calls nothing, so a picture with changes stays as it is.
QtObject {
    id: places
    signal said(string words, bool bad)         // something to tell the person

    readonly property string ownEnding: ".easel"
    // an export format's name, and the endings its files have
    readonly property var formats: ({ png: ["PNG picture", "*.png"], jpg: ["JPEG picture", "*.jpg *.jpeg"], webp: ["WebP picture", "*.webp"], svg: ["SVG drawing", "*.svg"],
                                      pdf: ["PDF document", "*.pdf"], psd: ["Photoshop picture", "*.psd"], ora: ["OpenRaster picture", "*.ora"] })

    function choosePicture(title, then) { Picker.open(title, [["Pictures", Backend.openPatterns]], function (paths) { if (paths.length) then(paths[0]) }) }
    function choosePictures(title, then) { Picker.openMany(title, [["Pictures", Backend.openPatterns]], function (paths) { if (paths.length) then(paths) }) }
    function chooseFolder(title, then) { Picker.openFolder(title, function (paths) { if (paths.length) then(paths[0]) }) }

    function savePicture(then) {
        ask("Save as an Easel picture", Backend.suggestedName() + ownEnding, ["Easel picture", "*" + ownEnding], function (path) { return path.endsWith(ownEnding) }, then)
    }
    function exportPicture(format, then) {
        var endings = formats[format][1].split(" ").map(function (pattern) { return pattern.slice(1) })
        ask("Export the picture", Backend.suggestedName() + "." + format, formats[format],
            function (path) { return endings.some(function (ending) { return path.toLowerCase().endsWith(ending) }) }, then)
    }
    // Easel adds an ending to a name without the right one, and that could be another file's name, which nobody was asked
    // about. So such a name is refused here (`fits`).
    function ask(title, name, kind, fits, then) {
        var picture = Backend.pictureKey
        Picker.save(title, name, [kind], function (path, problem) {
            if (problem) places.said(problem, true)
            else if (!path) return
            else if (Backend.pictureKey !== picture || Backend.batchState.on) places.said("Another picture was opened while you chose a place, so nothing was saved.", true)
            else if (!fits(path)) places.said("The name has to end in " + kind[1].split(" ")[0].slice(1) + ". Save it again with that ending.", true)
            else then(path)
        })
    }
}
