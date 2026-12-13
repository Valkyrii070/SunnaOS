import QtQuick

// Code, "the workbench", in glass panels: a slim rail of tools down the left (files, search, Git, problems, tests,
// the outline) beside the panel it opens, the open files as pills floating across the top, and the code on a deeper
// pane of Code's own indigo glass that takes up the rest. The terminal slides up under the code; the status line is a
// row of small islands along the bottom. Everything has a key, and the palette (Ctrl+P, or Ctrl+Shift+P for every
// command) reaches all of it.
GlassWindow {
    id: win
    dropOpens: true                                     // a file dragged onto the window opens here
    title: "Forge"; heading: Backend.rootName; width: 1280; height: 820; minimumWidth: 900; minimumHeight: 560; glow: "left"; glowBoost: 1.3
    islandColor: glass; islandLineColor: glassLine
    visible: true
    property string panel: "files"
    property bool side: true
    // ---- zen mode: nothing but the code (the side panel, tabs, tools, terminal and status come back when you leave it)
    property bool zen: false
    property var zenWas: ({})
    function toggleZen() {
        if (!zen) { zenWas = { side: side, term: term }; side = false; term = false; zen = true }
        else { zen = false; side = !!zenWas.side; term = !!zenWas.term }
        var v = view(); if (v) v.focusEditor()
    }
    readonly property int curTab: Backend.current
    onCurTabChanged: Backend.autoSave("focus")
    onActiveChanged: if (!active) Backend.autoSave("focus")
    property bool term: false
    property string bottom: "terminal"                     // what the bottom panel shows: terminal or debug
    property bool split: false                             // two editors side by side
    property bool blameOn: false                           // who changed each line, beside the code
    property string gitView: "changes"                     // changes | history
    property var historyRows: []
    property int otherTab: -1                              // the tab in the pane that hasn't got the keyboard
    property int pane: 0                                   // which side has the keyboard: 0 left, 1 right
    property int lastCurrent: -1
    readonly property var dbg: Backend.debug ? Backend.debug : idleDbg
    QtObject { id: idleDbg                                   // stands in while the window closes
        signal changed()
        property string state: "idle"; property bool active: false; property string reason: ""; property string adapter: ""
        property var frames: []; property int frame: -1; property var variables: []; property var output: []
        property string whereFile: ""; property int whereLine: -1
        function resume() {} function pause() {} function stepOver() {} function stepIn() {} function stepOut() {} function restart() {} function stop() {}
        function selectFrame(f) {} function expand(r) {} function evaluate(x) {} function clearConsole() {} }
    property var sheet: null
    property var trustSheet: null
    Connections { target: win
        function onSheetChanged() {
            if (!win.sheet && win.replaceTold) Qt.callLater(win.tellReplaced)
            var old = win.trustSheet
            win.trustSheet = win.sheet && win.sheet.trust ? win.sheet : null
            if (old && old !== win.sheet) Backend.dismissTrust()
        }
    }
    property var bug: null                                 // the bug report open beside the code (Backend.bugs.read)
    property bool studioOpen: false                        // the studio setup asked for (Ctrl+Shift+P, Build), over open files
    property string studioTab: "clone"
    function saidImport(text) { toast.say(text, text.indexOf("Brought from VS Code") !== 0) }     // (one that didn't come is said as one)
    function openBug(folder) { var r = Backend.bugs.read(folder); if (r && r.crash && r.crash.at && r.crash.at.rel) openCrash(r); else if (r && r.folder) bug = r; else toast.say("That bug report couldn't be read" + (r && r.why ? ": " + r.why : " (its report.json is missing or damaged, in " + folder + ").") , true) }
    // a crash: Forge at the line that crashed, the crash and its stack beside it (the Bug Reports panel)
    property var crash: null
    function openCrash(r) {
        if (!r || !r.folder) return
        crash = r; showPanel("bugs")
        if (r.crash && r.crash.at && r.crash.at.rel) Backend.openRel(r.crash.at.rel, r.crash.at.line0, 0)
        toast.say(r.crash && r.crash.headline ? r.crash.headline : "The game crashed.", true) }
    property bool shipping: false           // the Ship sheet (ShipSheet.qml): builds to itch.io and Steam
    property bool palOpen: false
    property bool finding: false
    property bool replacing: false
    property var comp: []
    property var compAll: []
    property int compAt: 0
    property string compPrefix: ""
    property string tip: ""
    property var sig: null                         // the call being typed: {label, a, b, doc}
    property var fixMenu: null                     // quick fixes for the cursor's line: {items, k}
    property bool mdPreview: false                 // Markdown shown as it reads, beside its text
    property bool shaderPreview: true              // a Godot shader drawn beside its code (Ctrl+Shift+V puts it away)
    function togglePreview() { var t = win.tab; if (t && t.lang === "Godot Shader") shaderPreview = !shaderPreview; else mdPreview = !mdPreview }
    property var outlineRows: []
    property var matches: []
    property int matchAt: -1
    property int curLine: 1
    property int curCol: 1
    property var menuFor: null
    property bool bpEditing: false                       // a breakpoint's condition is being typed (Escape closes that first)
    property string browseAt: Backend.home
    readonly property int sideW: !side ? 0 : panel === "ai" ? Math.max(300, Math.min(440, width * 0.3)) : panel === "game" || panel === "bugs" ? 300 : 240
    readonly property int foot: zen ? 12 : 52              // room under the panels: the status islands
    // ---- the glass: the panels are Code's own tinted glass and the code sits on a deeper pane of it, with the window's
    // light coming through. Reduce Transparency makes them solid; a VS Code theme you imported keeps its own paper.
    // (glass, glassLine, glassHover and topGlass are GlassWindow's: the same in Clips and Tempo)
    readonly property bool clear: clearGlass
    // ligatures (-> != as joined glyphs) only when asked for, as VS Code: shaping them makes laying out a long file over twice as slow
    readonly property var fontFeatures: Backend.options.ligatures ? ({}) : ({ "calt": 0, "liga": 0 })
    readonly property string mono: Qt.fontFamilies().indexOf(Theme.t.fontMono) >= 0 ? Theme.t.fontMono : Qt.fontFamilies().indexOf("DejaVu Sans Mono") >= 0 ? "DejaVu Sans Mono" : "monospace"
    readonly property var tab: Backend.current >= 0 && Backend.current < Backend.tabs.length ? Backend.tabs[Backend.current] : null
    // A VS Code colour theme you imported (Backend.theme) takes the editor's colours; without one, the system's light and dark.
    readonly property var vsTheme: Backend.theme
    readonly property bool themed: !!vsTheme.name
    readonly property bool codeDark: themed ? !!vsTheme.dark : Theme.t.dark
    readonly property color solidSlab: themed && vsTheme.paper ? vsTheme.paper : Theme.t.dark ? "#111318" : "#FCFCFE"
    readonly property color slabFill: (themed && vsTheme.paper) || !clear ? solidSlab : Theme.t.dark ? Qt.rgba(0.035, 0.043, 0.086, 0.74) : Qt.rgba(1, 1, 1, 0.84)
    readonly property color slab: slabFill.a >= 1 ? slabFill : Qt.tint(baseColor, slabFill)   // what the glass looks like, for what covers code
    readonly property color codeInk: themed && vsTheme.ink ? vsTheme.ink : themed ? (codeDark ? "#D4D4D4" : "#1F2328") : Theme.t.text
    readonly property color gutterInk: themed && vsTheme.gutter ? vsTheme.gutter : codeDark ? "#5A6170" : "#A3A9B4"
    readonly property color lineGlow: themed && vsTheme.line ? vsTheme.line : themed ? Qt.alpha(codeInk, 0.07) : !clear ? (Theme.t.dark ? "#1A1D24" : "#F1F2F8") : Qt.alpha(Theme.t.accent, Theme.t.dark ? 0.12 : 0.08)
    readonly property color addInk: "#3FB950"
    readonly property color modInk: "#4D8DFF"
    readonly property color delInk: "#F85149"
    // a warning over the code: the theme's own, unless an imported colour theme is light in the dark or dark in the light
    readonly property color codeWarn: codeDark === Theme.t.dark ? Theme.t.cautionText : codeDark ? "#FFB340" : "#8F4A00"
    readonly property string unit: Backend.status.indentText || "    "
    function colours() {
        var d = codeDark, t = themed ? vsTheme : ({})
        return { key: t.key || (d ? "#C792EA" : "#7C3AED"), comment: t.comment || (d ? "#6B7385" : "#8A909C"), string: t.string || (d ? "#A5D6A7" : "#2E7D32"),
                 number: t.number || (d ? "#F78C6C" : "#C2410C"), type: t.type || (d ? "#7FDBCA" : "#0F766E"), func: t.func || (d ? "#82AAFF" : "#1D4ED8"),
                 deco: t.deco || (d ? "#FF8FA3" : "#BE185D"), head: t.head || Theme.t.accent,
                 // what the language's helper knows each name is (semantic colours)
                 param: d ? "#F2C38F" : "#B45309", prop: d ? "#B2CCD6" : "#0E7490", ns: d ? "#FFCB6B" : "#A16207", enumm: d ? "#F78C6C" : "#C2410C", plain: String(codeInk),
                 // brackets by how deep they are (VS Code's three)
                 br0: Backend.options.brackets ? (d ? "#FFD700" : "#0431FA") : "", br1: Backend.options.brackets ? (d ? "#DA70D6" : "#319331") : "",
                 br2: Backend.options.brackets ? (d ? "#179FFF" : "#7B3814") : "" }
    }
    function view() { return docs.itemAt(Backend.current) }
    // what Replace All did, file by file (waiting its turn behind another sheet)
    property string replaceWith: ""
    property var replaceTold: null
    function tellReplaced() { if (replaceTold && !sheet) { var r = replaceTold; replaceTold = null; ask("replaced", { report: r }) } }
    // Closing the window while it's still going: it can't say what it did once the window is gone, so it's asked first
    onClosing: function (c) {
        if (Backend.replacing.phase !== "working") return
        c.accepted = false
        win.sure({ title: "Forge is still replacing", text: "It has done " + Backend.replacing.done + " of " + Backend.replacing.total + " files. Stop after the file it's on, and see which were changed and which weren't?",
                   button: "Stop", cancel: "Keep Going", act: function () { Backend.replaceStop(); return "" } }) }
    function ask(kind, extra) { var s = extra || {}; s.kind = kind; sheet = s }
    // "Are you sure?" before something that can't be taken back: { title, text, button, danger, act } (act returns
    // why it didn't work, or ""). Asked from another sheet, that sheet comes back afterwards.
    function sure(o) { o.back = win.sheet && win.sheet.kind !== "sure" ? win.sheet : null; ask("sure", o) }
    function unsure(accepted, keepEditing) {
        var s = win.sheet
        if (accepted || keepEditing) win.trustSheet = null
        win.sheet = s && s.back ? s.back : null
        if (keepEditing) Backend.trustAnswer(false)
    }
    // Huginn AI (Settings › AI): explain, fix, change or write code, on what's selected or else the whole file
    readonly property bool aiOn: aiPanel.on("code")
    readonly property bool aiInline: aiOn && !!(demo || AI.state.onThisComputer ? AI.state.inline : AI.state.inlineCloud)
    property int aiConversation: 0
    property var crumbs: []                                                     // the scopes the cursor is in: Shop › add
    function aiCode(mode, asked) {
        var v = view()
        if (!v || !win.tab) { toast.say("Open a file first.", false); return }
        var r = v.selRange(), all = r[0] === r[1], text = v.allText()
        var a = all ? 0 : r[0], b = all ? text.length : r[1]
        if (mode === "write") { a = r[0]; b = r[1] }
        var orig = text.slice(a, b), tabNo = Backend.current, lang = win.tab.lang || ""
        if (mode !== "write" && orig.trim() === "") { toast.say("There's no code here yet.", false); return }
        function lineOf(pos) { return text.slice(0, pos).split("\n").length - 1 }
        var problem = ""
        if (mode === "fix") {
            var l0 = lineOf(a), l1 = lineOf(b)
            problem = Backend.problems.filter(function (p) { return p.tab === tabNo && (all || (p.line >= l0 && p.line <= l1)) }).slice(0, 6)
                      .map(function (p) { return "line " + (p.line - (all ? 0 : l0) + 1) + ": " + p.message }).join("; ")
        }
        function put(t) {
            var now = win.view()
            if (Backend.current !== tabNo || !now || now.allText().slice(a, b) !== orig) { aiPanel.copyIt(); toast.say("The file changed meanwhile, so the code is copied: paste it where you want it.", false); return }
            var why = Backend.project.checkRedactionEdit(orig, t)
            if (why) { toast.say(why, true); return }
            now.replaceRange(a, b, t); now.selectRange(a, a + t.length); now.focusEditor()
        }
        var task = { explain: "explain-code", fix: "fix-code", edit: "edit-code", write: "write-code" }[mode]
        var excerpt = mode === "write" ? asked : Backend.project.codeExcerpt(win.tab.path, text, orig)
        var job = { task: task, text: excerpt,
                    extra: { lang: lang, problem: problem, ask: asked || "", conversation: ++win.aiConversation }, mono: mode !== "explain",
                    heading: { explain: "What it does", fix: "Fixed", edit: "Changed", write: "Written" }[mode] }
        if (mode === "write" || (mode !== "explain" && excerpt === orig)) {
            job.accept = mode === "write" ? (all ? "Insert" : "Replace the Selection") : all ? "Replace the File" : "Replace"
            job.onAccept = put
        }
        aiPanel.run(job)
    }
    // New File: in an open folder, a name (its ending picks the language); with no folder, which language
    function newFile() { if (Backend.root) ask("new", { folder: Backend.root, dir: false }); else ask("langs", { mode: "new" }) }
    function closeTab(i) { if (Backend.close(i, false) === "dirty") ask("dirty", { tab: i, name: Backend.tabs[i].name }) }
    function save() { if (Backend.current < 0) return; if (Backend.save(Backend.current, false) === "changed") ask("clash", { tab: Backend.current }) }
    function openPalette(prefix) { palBox.text = prefix; palList.model = paletteRows(prefix); palOpen = true; palBox.forceActiveFocus(); palBox.cursorPosition = prefix.length; palList.currentIndex = 0 }
    function closeOverlays() { palOpen = false; comp = []; tip = ""; sig = null; fixMenu = null; menuFor = null; var v = view(); if (v) v.focusEditor() }
    function branches() { if (Backend.isGit) ask("branches"); else toast.say("This folder isn't a Git project.", false) }
    function toBracket() { var v = view(); if (!v) return; v.findPair(); if (v.pair.length === 2) { var to = v.pair[1]; v.cursorTo(to + (to > v.pair[0] ? 1 : 0)) } }
    function refreshOutline() { outlineRows = Backend.current >= 0 ? Backend.outline(Backend.current) : [] }
    // Huginn AI across the project: ask with what's open (where the cursor is, what's selected); its changes are
    // looked at in the diff view and put in one file at a time (Backend.project, huginn_code_ai.py)
    function askProject(q) {
        var v = win.view(), lc = v ? v.lineCol() : [0, 0]
        if (!q || !q.trim()) return
        Backend.project.ask(q, { tab: Backend.current, line: lc[0], selected: v ? v.selected() : "" })
        showPanel("ai")
    }
    function reviewProposal(k) {
        var p = Backend.project.proposals[k]
        if (p) win.ask("diff", { rel: p.rel + (p.isNew ? "  ·  a new file" : ""), staged: false, rows: Backend.project.reviewRows(k), proposal: k })
    }
    function showPanel(p) { side = true; panel = p; if (p === "outline") refreshOutline(); if (p === "search") Qt.callLater(function () { searchBox.forceActiveFocus() }); if (p === "ai") Qt.callLater(function () { askBox.forceActiveFocus() }); if (p === "tests" && Backend.tests.length === 0 && Backend.testBusy === "") Backend.discoverTests() }
    function syncDocs() {
        var tabs = Backend.tabs, i, j, k
        for (i = docModel.count - 1; i >= 0; i--) {
            var p = docModel.get(i).path, keep = false
            for (j = 0; j < tabs.length; j++) if (tabs[j].path === p) keep = true
            if (!keep) docModel.remove(i)
        }
        for (j = 0; j < tabs.length; j++) {
            var at = -1
            for (k = j; k < docModel.count; k++) if (docModel.get(k).path === tabs[j].path) { at = k; break }
            if (at < 0) docModel.insert(j, { path: tabs[j].path })
            else if (at !== j) docModel.move(at, j, 1)
        }
    }
    readonly property var commands: [
        { name: "Save", key: "Ctrl+S", run: function () { win.save() } },
        { name: "Save All", key: "Ctrl+Alt+S", run: function () { toast.say(Backend.saveAll() + " saved", false) } },
        { name: "Close Tab", key: "Ctrl+W", run: function () { if (Backend.current >= 0) win.closeTab(Backend.current) } },
        { name: "Quick Open a File", key: "Ctrl+P", run: function () { win.openPalette("") } },
        { name: "Go to Line…", key: "Ctrl+G", run: function () { win.openPalette(":") } },
        { name: "Go Back", key: "Alt+Left", run: function () { win.travel(-1) } },
        { name: "Go Forward", key: "Alt+Right", run: function () { win.travel(1) } },
        { name: "Reopen Closed File", key: "Ctrl+Alt+W", run: function () { Backend.reopenClosed() } },
        { name: (Backend.options.guides ? "Hide Indent Guides" : "Show Indent Guides"), key: "", run: function () { Backend.setOption("guides", !Backend.options.guides) } },
        { name: (Backend.options.occurrences ? "Stop Highlighting the Word Under the Cursor" : "Highlight the Word Under the Cursor"), key: "", run: function () { Backend.setOption("occurrences", !Backend.options.occurrences) } },
        { name: "Go to Symbol…", key: "Ctrl+Shift+O", run: function () { win.openPalette("@") } },
        { name: "Go to Symbol in the Project…", key: "Ctrl+T", run: function () { win.openPalette("#") } },
        { name: "Go to Definition", key: "F12", run: function () { var v = win.view(); if (v) v.definition() } },
        { name: "Show Information Here", key: "Ctrl+I", run: function () { var v = win.view(); if (v) v.hover() } },
        { name: "Suggest", key: "Ctrl+Space", run: function () { var v = win.view(); if (v) v.suggest() } },
        { name: "Find", key: "Ctrl+F", run: function () { win.startFind(false) } },
        { name: "Replace", key: "Ctrl+H", run: function () { win.startFind(true) } },
        { name: "Search the Project", key: "Ctrl+Shift+F", run: function () { win.showPanel("search") } },
        { name: "Show Files", key: "Ctrl+Shift+E", run: function () { win.showPanel("files") } },
        { name: "Show Changes (Git)", key: "Ctrl+Shift+G", run: function () { win.showPanel("git") } },
        { name: "Show Problems", key: "Ctrl+Shift+M", run: function () { win.showPanel("problems") } },
        { name: "Show Tests", key: "Ctrl+Shift+T", run: function () { win.showPanel("tests") } },
        { name: "Run All Tests", key: "", run: function () { win.showPanel("tests"); Backend.runTests([]) } },
        { name: "Frame Budget: Add One for This Scene", key: "", run: function () { var why = Backend.addBudget(Backend.current); if (why) toast.say(why, true); else win.showPanel("tests") } },
        { name: "Steam Deck: Pair or Choose One…", key: "", run: function () { Backend.decks.checkAll(); win.ask("deck", {}) } },
        { name: "Studio Setup…", key: "", run: function () { Backend.studio.reopen(); win.studioOpen = true } },
        { name: "Git: Blame (Who Changed Each Line)", key: "Ctrl+Alt+B", run: function () { win.blameOn = !win.blameOn } },
        { name: "Git: History", key: "", run: function () { win.showPanel("git"); win.gitView = "history"; win.historyRows = Backend.history("") } },
        { name: "Git: This File's History", key: "", run: function () { var v = win.view(); if (v) { win.showPanel("git"); win.gitView = "history"; win.historyRows = Backend.history(Backend.relOf ? Backend.relOf(Backend.current) : "") } } },
        { name: "Toggle the Side Panel", key: "Ctrl+B", run: function () { win.side = !win.side } },
        { name: "Toggle the Terminal", key: "Ctrl+`", run: function () { win.toggleTerm() } },
        { name: "Terminal: New", key: "Ctrl+Shift+`", run: function () { win.newTerm() } },
        { name: "Terminal: Close This One", key: "", run: function () { if (Backend.terminals.length) Backend.closeTerminal(Backend.terminalIndex) } },
        { name: "Terminal: Next", key: "Ctrl+PgDown", run: function () { win.nextTerm(1) } },
        { name: "Terminal: Previous", key: "Ctrl+PgUp", run: function () { win.nextTerm(-1) } },
        { name: "Start Debugging / Continue", key: "F5", run: function () { win.debugIt() } },
        { name: "Run Without Debugging", key: "Ctrl+F5", run: function () { win.runIt() } },
        { name: "Stop Debugging", key: "Shift+F5", run: function () { win.dbg.stop() } },
        { name: "Step Over", key: "F10", run: function () { win.dbg.stepOver() } },
        { name: "Step Into", key: "F11", run: function () { win.dbg.stepIn() } },
        { name: "Step Out", key: "Shift+F11", run: function () { win.dbg.stepOut() } },
        { name: "Toggle Breakpoint", key: "F9", run: function () { var v = win.view(); if (v) { var lc = v.lineCol(); Backend.toggleBreakpoint(Backend.current, lc[0]) } } },
        { name: "Debug: Run to Cursor", key: "Ctrl+F10", run: function () { var v = win.view(); if (v) Backend.runToCursor(Backend.current, v.lineCol()[0]) } },
        { name: "Debug: Add Conditional Breakpoint…", key: "", run: function () { var v = win.view(); if (v) v.editBreakpoint(v.lineCol()[0], "condition") } },
        { name: "Debug: Add Logpoint…", key: "", run: function () { var v = win.view(); if (v) v.editBreakpoint(v.lineCol()[0], "log") } },
        { name: "Debug: Edit Breakpoint…", key: "", run: function () { var v = win.view(); if (v) v.editBreakpoint(v.lineCol()[0]) } },
        { name: "Debug: Add a Function Breakpoint…", key: "", run: function () { win.ask("fnbreak") } },
        { name: "Debug: Add to Watch", key: "", run: function () { var v = win.view(); if (!v) return; var w = v.selected() || Backend.wordAt(Backend.current, v.lineCol()[0], v.lineCol()[1])
            if (w) { win.dbg.addWatch(w); Backend.keepDebug(); win.bottom = "debug"; win.term = true } } },
        { name: "Debug: Turn All Breakpoints Off", key: "", run: function () { win.dbg.enableAll(false); Backend.refreshMarks() } },
        { name: "Debug: Turn All Breakpoints On", key: "", run: function () { win.dbg.enableAll(true); Backend.refreshMarks() } },
        { name: "Debug: Remove All Breakpoints", key: "", run: function () { win.sure({ title: "Remove every breakpoint?", text: "In every file of the project, and the function breakpoints too.", button: "Remove All", danger: true,
                                                                                         act: function () { win.dbg.removeAll(); Backend.refreshMarks(); return "" } }) } },
        { name: "Debug: Show the Breakpoints", key: "", run: function () { win.bottom = "debug"; win.term = true; dbgPanel.leftShows = "bps" } },
        { name: "Go to Implementations", key: "Ctrl+F12", run: function () { var v = win.view(); if (!v) return; var lc = v.lineCol(); Backend.goTo(Backend.current, lc[0], lc[1], "implementation") } },
        { name: "Go to Type Definition", key: "", run: function () { var v = win.view(); if (!v) return; var lc = v.lineCol(); Backend.goTo(Backend.current, lc[0], lc[1], "typeDefinition") } },
        { name: "Go to Declaration", key: "", run: function () { var v = win.view(); if (!v) return; var lc = v.lineCol(); Backend.goTo(Backend.current, lc[0], lc[1], "declaration") } },
        { name: "Expand the Selection", key: "Shift+Alt+Right", run: function () { var v = win.view(); if (v) v.growSel(true) } },
        { name: "Shrink the Selection", key: "Shift+Alt+Left", run: function () { var v = win.view(); if (v) v.growSel(false) } },
        { name: "Show Call Hierarchy (who calls this)", key: "Shift+Alt+H", run: function () { var v = win.view(); if (!v) return; var lc = v.lineCol(); win.showPanel("search"); Backend.showHierarchy(Backend.current, lc[0], lc[1], "calls") } },
        { name: "Show Type Hierarchy", key: "", run: function () { var v = win.view(); if (!v) return; var lc = v.lineCol(); win.showPanel("search"); Backend.showHierarchy(Backend.current, lc[0], lc[1], "types") } },
        { name: "Rename Symbol…", key: "F2", run: function () { var v = win.view(); if (v) v.renameHere() } },
        { name: "Find All References", key: "Shift+F12", run: function () { var v = win.view(); if (v) v.referencesHere() } },
        { name: "Split the Editor", key: "Ctrl+\\", run: function () { win.toggleSplit() } },
        { name: "Toggle the Minimap", key: "", run: function () { Backend.setMinimap(!Backend.minimap) } },
        { name: "Show the Debug Console", key: "", run: function () { win.bottom = "debug"; win.term = true } },
        { name: "Extensions…", key: "", run: function () { win.ask("extensions") } },
        { name: "Workspace: Add a Folder…", key: "", run: function () { win.browseAt = Backend.root ? Backend.root.replace(/\/[^\/]+\/?$/, "") || "/" : Backend.home; win.ask("open", { add: true }) } },
        { name: "Workspace: Save as a .code-workspace File…", key: "", run: function () { if (Backend.folders.length) win.ask("space", { now: Backend.workspaceFile || (Backend.folders[0].path + ".code-workspace") }); else toast.say("One folder isn't a workspace: add another first.", true) } },
        { name: "Debug: Attach to a Running Program…", key: "", run: function () { win.attachAsk("") } },
        { name: "Debug: The Game in Godot (main scene)", key: "", run: function () { win.bottom = "debug"; win.term = true; Backend.debugGame("godot") }, when: function () { return Backend.gameDebug.godot } },
        { name: "Debug: The Scene Open in Godot's Editor", key: "", run: function () { win.bottom = "debug"; win.term = true; Backend.debugGame("godot-current") }, when: function () { return Backend.gameDebug.godot } },
        { name: "Debug: This Scene in Godot", key: "", run: function () { win.bottom = "debug"; win.term = true; Backend.debugGame("godot-scene") }, when: function () { return Backend.gameDebug.godot } },
        { name: "Debug: Unreal Editor with This Project", key: "", run: function () { win.bottom = "debug"; win.term = true; Backend.debugGame("unreal-editor") }, when: function () { return Backend.gameDebug.unreal } },
        { name: "Debug: The Game on Its Own (Unreal)", key: "", run: function () { win.bottom = "debug"; win.term = true; Backend.debugGame("unreal-game") }, when: function () { return Backend.gameDebug.unreal } },
        { name: "Container: Open This Project in Its Container…", key: "", run: function () { win.containerAsk() } },
        { name: "Container: Open a Shell Inside", key: "", run: function () { if (Backend.container.running) { win.bottom = "terminal"; win.term = true; Backend.containerShell() } else toast.say("No container is running for this project.", true) } },
        { name: "Container: Stop", key: "", run: function () { if (Backend.container.running || Backend.container.starting) Backend.containerStop(false); else toast.say("No container is running for this project.", true) } },
        { name: "Container: Stop and Remove (rebuilt at the next start)", key: "", run: function () { if (Backend.container.has) Backend.containerStop(true); else toast.say("This project has no devcontainer.json.", true) } },
        { name: "Remote: Open a Folder on Another Computer (SSH)…", key: "", run: function () { win.ask("remote", { now: "" }) } },
        { name: "Remote: Open a Shell There", key: "", run: function () { if (Backend.remote.spec) { win.bottom = "terminal"; win.term = true; Backend.remoteShell() } else toast.say("This project isn't on another computer.", true) } },
        { name: "Remote: Disconnect", key: "", run: function () { if (Backend.remote.spec) Backend.remoteDisconnect(); else toast.say("This project isn't on another computer.", true) } },
        { name: "Fold", key: "Ctrl+Shift+[", run: function () { var v = win.view(); if (v) v.foldHere(1) } },
        { name: "Unfold", key: "Ctrl+Shift+]", run: function () { var v = win.view(); if (v) v.foldHere(-1) } },
        { name: "Fold All", key: "", run: function () { if (Backend.current >= 0) Backend.foldAll(Backend.current) } },
        { name: "Unfold All", key: "", run: function () { if (Backend.current >= 0) Backend.unfoldAll(Backend.current) } },
        { name: "Zen Mode", key: "", run: function () { win.toggleZen() } },
        { name: "File: Rename…", key: "", run: function () { var t = win.tab; if (t && t.path && t.path.indexOf("untitled:") !== 0) win.ask("rename", { path: t.path, name: t.name }) } },
        { name: "File: Move To…", key: "", run: function () { var t = win.tab; if (!t || !t.path || t.path.indexOf("untitled:") === 0) return
            win.ask("move", { path: t.path, name: t.name, targets: Backend.moveTargets().filter(function (x) { return x.path !== t.path.substring(0, t.path.lastIndexOf("/")) }) }) } },
        { name: "File: Move to Trash", key: "", run: function () { var t = win.tab; if (t && t.path && t.path.indexOf("untitled:") !== 0) win.ask("trash", { path: t.path, name: t.name }) } },
        { name: "File: Show in Files", key: "", run: function () { var t = win.tab; if (t && t.path) Backend.reveal(t.path) } },
        { name: "Peek at the Definition", key: "Alt+F12", run: function () { var v = win.view(); if (v) v.peek() } },
        { name: "Emmet: Expand the Abbreviation", key: "", run: function () { var v = win.view(); if (v) v.emmet() } },
        { name: "File History…", key: "", run: function () { if (Backend.current >= 0) win.ask("history", { tab: Backend.current, name: Backend.tabs[Backend.current].name, rows: Backend.historyOf(Backend.current) }) } },
        { name: "Show All Commands", key: "Ctrl+Shift+P", run: function () { win.openPalette(">") } },
        { name: "Settings…", key: "Ctrl+,", run: function () { win.ask("settings") } },
        { name: "Keyboard Shortcuts…", key: "", run: function () { win.ask("keys") } },
        { name: "Settings: Open settings.json", key: "", run: function () { Backend.openSettingsFile() } },
        { name: "Colour Theme: Import a VS Code Theme…", key: "", run: function () { win.ask("theme", { now: "" }) } },
        { name: "Colour Theme: Use the System's Colours", key: "", run: function () { Backend.clearTheme() } },
        { name: "VS Code: Bring My Snippets, Settings and Keys", key: "", run: function () { win.saidImport(Backend.importFromVSCode()) } },
        { name: "Build", key: "Ctrl+Shift+B", run: function () { win.buildIt() } },
        { name: "Build: Show Tasks and Output", key: "", run: function () { win.showBuild() } },
        { name: "Build: Run the Last Task Again", key: "", run: function () { win.showBuild(); win.bld.again() } },
        { name: "Build: Stop", key: "", run: function () { win.bld.stop() } },
        { name: "Build: Next Error", key: "F8", run: function () { win.bld.step(1) } },
        { name: "Build: Previous Error", key: "Shift+F8", run: function () { win.bld.step(-1) } },
        { name: "Build: Choose Unreal Engine's Folder…", key: "", run: function () { win.ask("unreal", { now: win.bld.unrealRoot || (Backend.home + "/UnrealEngine") }) } },
        { name: "Set the Run Command…", key: "", run: function () { win.ask("run", { now: Backend.runCommand() }) } },
        { name: "Format Document", key: "Ctrl+Shift+I", run: function () { if (Backend.current >= 0) Backend.format(Backend.current) } },
        { name: "Quick Fix…", key: "Ctrl+.", run: function () { var v = win.view(); if (v) v.fixHere() } },
        { name: "Add the Next Match to the Selection (another cursor)", key: "Ctrl+D", run: function () { var v = win.view(); if (v) v.addNext() } },
        { name: "Select Every Match (a cursor on each)", key: "Ctrl+Shift+L", run: function () { var v = win.view(); if (v) v.selectEvery() } },
        { name: "Add a Cursor Below", key: "Ctrl+Alt+Down", run: function () { var v = win.view(); if (v) v.addVertical(1) } },
        { name: "Add a Cursor Above", key: "Ctrl+Alt+Up", run: function () { var v = win.view(); if (v) v.addVertical(-1) } },
        { name: "Markdown: Show How It Reads", key: "Ctrl+Shift+V", run: function () { win.mdPreview = !win.mdPreview } },
        { name: (win.shaderPreview ? "Shader: Hide the Preview" : "Shader: Show the Preview"), key: "", run: function () { win.shaderPreview = !win.shaderPreview } },
        { name: "Show the Outline", key: "", run: function () { win.showPanel("outline") } },
        { name: (Backend.options.formatOnSave ? "Stop Formatting When Saving" : "Format When Saving"), key: "", run: function () { Backend.setOption("formatOnSave", !Backend.options.formatOnSave) } },
        { name: (Backend.options.trimOnSave ? "Stop Tidying Line Ends When Saving" : "Tidy Line Ends When Saving"), key: "", run: function () { Backend.setOption("trimOnSave", !Backend.options.trimOnSave) } },
        { name: "Merge: Keep Ours Everywhere in This File", key: "", run: function () { if (Backend.current >= 0) Backend.resolveConflict(Backend.current, -1, "ours") } },
        { name: "Merge: Keep Theirs Everywhere in This File", key: "", run: function () { if (Backend.current >= 0) Backend.resolveConflict(Backend.current, -1, "theirs") } },
        { name: "Comment or Uncomment Lines", key: "Ctrl+/", run: function () { var v = win.view(); if (v) v.toggleComment() } },
        { name: "Move Lines Up", key: "Alt+Up", run: function () { var v = win.view(); if (v) v.lineCmd("up") } },
        { name: "Move Lines Down", key: "Alt+Down", run: function () { var v = win.view(); if (v) v.lineCmd("down") } },
        { name: "Copy Lines Up", key: "Alt+Shift+Up", run: function () { var v = win.view(); if (v) v.lineCmd("copy_up") } },
        { name: "Copy Lines Down", key: "Alt+Shift+Down", run: function () { var v = win.view(); if (v) v.lineCmd("copy_down") } },
        { name: "Delete Lines", key: "Ctrl+Shift+K", run: function () { var v = win.view(); if (v) v.lineCmd("delete") } },
        { name: "Join Lines", key: "Ctrl+J", run: function () { var v = win.view(); if (v) v.lineCmd("join") } },
        { name: "Select the Line", key: "Ctrl+L", run: function () { var v = win.view(); if (v) v.lineCmd("select") } },
        { name: "New Line Below", key: "Ctrl+Enter", run: function () { var v = win.view(); if (v) v.lineCmd("below") } },
        { name: "New Line Above", key: "Ctrl+Shift+Enter", run: function () { var v = win.view(); if (v) v.lineCmd("above") } },
        { name: "Sort Lines", key: "", run: function () { var v = win.view(); if (v) v.lineCmd("sort") } },
        { name: "Sort Lines, Z to A", key: "", run: function () { var v = win.view(); if (v) v.lineCmd("sort_desc") } },
        { name: "Remove Repeated Lines", key: "", run: function () { var v = win.view(); if (v) v.lineCmd("unique") } },
        { name: "Make Upper Case", key: "", run: function () { var v = win.view(); if (v) v.lineCmd("upper") } },
        { name: "Make Lower Case", key: "", run: function () { var v = win.view(); if (v) v.lineCmd("lower") } },
        { name: "Make Title Case", key: "", run: function () { var v = win.view(); if (v) v.lineCmd("title") } },
        { name: "Go to the Next Change", key: "F7", run: function () { var v = win.view(); if (v) v.goChange(1) } },
        { name: "Go to the Previous Change", key: "Shift+F7", run: function () { var v = win.view(); if (v) v.goChange(-1) } },
        { name: "Put This Change Back", key: "", run: function () { var v = win.view(); if (v) v.putBack() } },
        { name: "Toggle Word Wrap", key: "Alt+Z", run: function () { Backend.setWrap(!Backend.wrap) } },
        { name: "Bigger Text", key: "Ctrl+=", run: function () { Backend.setSize(Backend.size + 1) } },
        { name: "Smaller Text", key: "Ctrl+-", run: function () { Backend.setSize(Backend.size - 1) } },
        { name: "New File", key: "Ctrl+N", run: function () { win.newFile() } },
        { name: "New File in a Language…", key: "", run: function () { win.ask("langs", { mode: "new" }) } },
        { name: "AI: Ask About the Project…", key: "Ctrl+Alt+I", ai: true, run: function () { win.showPanel("ai") } },
        { name: "AI: Explain This Code", key: "", ai: true, run: function () { win.aiCode("explain", "") } },
        { name: "AI: Fix This Code", key: "", ai: true, run: function () { win.aiCode("fix", "") } },
        { name: "AI: Change This Code…", key: "", ai: true, run: function () { win.ask("aiask", { mode: "edit" }) } },
        { name: "Go to Matching Bracket", key: "Ctrl+Shift+\\", run: function () { win.toBracket() } },
        { name: "AI: Write Code…", key: "", ai: true, run: function () { win.ask("aiask", { mode: "write" }) } },
        { name: "AI: Suggest as I Type (On or Off)", key: "", ai: true, run: function () {
            if (!demo && !AI.state.onThisComputer) { win.showPanel("ai"); return }
            var on = !AI.state.inline; AI.setInline(on)
            toast.say(on ? "Sunna AI suggests code when you pause, in grey: Tab takes it, Escape drops it."
                         : "Sunna AI no longer suggests as you type.", false) } },
        { name: "Languages: Add Support…", key: "", run: function () { win.ask("langs", { mode: "manage" }) } },
        { name: "Languages: Change Folder Trust…", key: "", run: function () { Backend.changeLanguageTrust() } },
        { name: "New Folder", key: "", run: function () { win.ask("new", { folder: Backend.root, dir: true }) } },
        { name: "Open Folder…", key: "Ctrl+O", run: function () { win.browseAt = Backend.root || Backend.home; win.ask("open") } },
        { name: "Close Folder", key: "", run: function () { Backend.closeFolder() } },
        { name: "Reload This File from Disk", key: "", run: function () { if (Backend.current >= 0) Backend.reload(Backend.current) } },
        { name: "Show This File in Files", key: "", run: function () { if (win.tab) Backend.reveal(win.tab.path) } },
        { name: "Git: Switch Branch…", key: "", run: function () { if (Backend.branch) win.ask("branches"); else toast.say("This folder isn't a Git repository yet.", false) } },
        { name: "Git: Start a Branch…", key: "", run: function () { if (Backend.branch) win.ask("branches"); else toast.say("This folder isn't a Git repository yet.", false) } },
        { name: "Git: Commit…", key: "", run: function () { win.showPanel("git"); commitBox.focusIn() } },
        { name: "Git: Stage Everything", key: "", run: function () { Backend.stageAll() } },
        { name: "Git: Pull", key: "", run: function () { Backend.sync("pull") } },
        { name: "Git: Push", key: "", run: function () { Backend.sync("push") } },
        { name: "Git: Pull, Then Push", key: "", run: function () { Backend.sync("sync") } },
        { name: "Git: Make This Folder a Repository", key: "", run: function () { Backend.initRepo() } }
    ]
    // several terminals: tabs at the top of the panel; a new one starts in the project's folder
    function newTerm() { var had = Backend.terminals.length; bottom = "terminal"; term = true; if (had > 0) Backend.newTerminal(); Qt.callLater(function () { termKeys.forceActiveFocus() }) }
    function nextTerm(d) { var n = Backend.terminals.length; if (n > 1) Backend.pickTerminal((Backend.terminalIndex + d + n) % n); Qt.callLater(function () { termKeys.forceActiveFocus() }) }
    function termName(t) { var s = t && t.title && t.title !== "Terminal" ? t.title : "", c = s.lastIndexOf(":"); if (c >= 0 && c < s.length - 1) s = s.slice(c + 1).trim()
        var sl = s.lastIndexOf("/"); return sl >= 0 && sl < s.length - 1 ? s.slice(sl + 1) : s }    // "" until the shell names itself
    // a command the project brings with it, before it first runs (and again when it changes): shown whole
    Connections { target: Backend
        function onAskTrust(info) {
            if (info.languageServers) {
                win.sure({ title: "Trust this folder for language tools?", trust: true, languageTrust: true, button: "Trust Folder", cancel: "Keep Editing",
                           text: info.folder + "\n\nLanguage tools can run code from this folder to offer suggestions and check your work. You can keep opening and editing files without them.",
                           act: function () { Backend.trustAnswer(true); return "" } })
                return
            }
            win.sure({ title: "Run what this project says?", trust: true, button: "Run It",
                       text: info.what + " runs this, as you, with your files:\n\n" + info.command
                             + "\n\nOnly allow what you'd type yourself. Once allowed it runs without asking, until it changes.",
                       act: function () { Backend.trustAnswer(true); return "" } }) } }
    Connections { target: Backend; function onLastTerminalClosed() { win.term = false; var v = win.view(); if (v) v.focusEditor() } }
    Connections { target: aiPanel.have ? AI : null
        function onReviewRequested(id, service, text) {
            if (cloudReview.job >= 0) AI.review(cloudReview.job, false)
            cloudReview.job = id
            cloudReview.service = service
            cloudReview.text = text
        }
        function onDone(id, why) { if (id === cloudReview.job) cloudReview.job = -1 }
    }
    FocusScope {
        id: cloudReview
        anchors.fill: parent; z: 200; visible: job >= 0 || Backend.project.preview !== ""
        property int job: -1
        property string service: ""
        property string text: ""
        function answer(yes) {
            if (job >= 0) { var id = job; job = -1; text = ""; AI.review(id, yes) }
            else Backend.project.review(yes)
        }
        onVisibleChanged: if (visible) forceActiveFocus()
        Rectangle { anchors.fill: parent; color: Qt.alpha(Theme.t.text, 0.24) }
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }
        Rectangle {
            anchors.centerIn: parent; width: Math.min(740, parent.width - 48); height: Math.min(600, parent.height - 48)
            radius: Theme.t.radiusWindow; color: Theme.t.island; border.color: Theme.t.islandLine
            Label { id: reviewHeading; x: 20; y: 16; width: parent.width - 40; elide: Text.ElideRight; font.bold: true
                text: "Review what will be sent to " + (cloudReview.job >= 0 ? cloudReview.service : Backend.project.previewService) }
            Label { id: reviewNote; x: 20; y: 46; width: parent.width - 40; wrapMode: Text.WordWrap
                text: "Allow cloud AI for this conversation? Forge hides possible secrets, but detection can miss some. Later requests may include more files. Forge will list them here." }
            Flickable {
                id: reviewScroll; x: 20; y: reviewNote.y + reviewNote.height + 12
                width: parent.width - 40; height: parent.height - y - 58; contentHeight: reviewContent.height
                clip: true; boundsBehavior: Flickable.StopAtBounds
                TextEdit { id: reviewContent; width: reviewScroll.width; readOnly: true; selectByMouse: true
                    wrapMode: TextEdit.Wrap; textFormat: TextEdit.PlainText; color: Theme.t.text; font.family: win.mono
                    text: cloudReview.job >= 0 ? cloudReview.text : Backend.project.preview
                    onTextChanged: reviewScroll.contentY = 0 }
            }
            Row { anchors { right: parent.right; bottom: parent.bottom; margins: 16 } spacing: 8
                Btn { text: "Cancel"; onClicked: cloudReview.answer(false) }
                Btn { text: "Send Request"; primary: true; onClicked: cloudReview.answer(true) } }
        }
    }
    function toggleTerm() { term = !term; if (term) Qt.callLater(function () { termKeys.forceActiveFocus() }); else { var v = view(); if (v) v.focusEditor() } }
    readonly property var bld: Backend.build
    // ---- shortcuts you chose (Settings › Keyboard Shortcuts), and VS Code's when that keymap is on. A command's own
    // shortcut gives way when the command is given another, and when its keys are given to another command.
    readonly property var keyOver: Backend.keys
    property bool capturing: false                       // the next key press is being taken as a new shortcut
    readonly property var keyState: {
        var taken = {}, moved = {}, list = [], over = keyOver
        for (var n = 0; n < commands.length; n++) {
            var seq = over[commands[n].name]
            if (seq === undefined || seq.toLowerCase() === (commands[n].key || "").toLowerCase()) continue
            if (commands[n].key) moved[commands[n].key.toLowerCase()] = true
            if (seq) { taken[seq.toLowerCase()] = true; taken[seq.split(",")[0].trim().toLowerCase()] = true; list.push({ name: commands[n].name, seq: seq, n: n }) }
        }
        return { taken: taken, moved: moved, list: list }
    }
    function free(seq) { var k = seq.toLowerCase(); return !capturing && !keyState.taken[k] && !keyState.moved[k] }
    function keyOf(cmd) { var o = keyOver[cmd.name]; return o !== undefined ? o : cmd.key }
    // the editor's own keys (F12, Ctrl+D…) give way too: to the command's new key when it was given one, and to
    // another command that was given theirs
    function edFree(seq) { var k = seq.toLowerCase(); return !keyState.taken[k] && !keyState.moved[k] }
    function commandWith(seq, but) {                     // the command a shortcut runs now ("" when none)
        var k = seq.toLowerCase()
        for (var n = 0; n < commands.length; n++) if (commands[n].name !== but && (keyOf(commands[n]) || "").toLowerCase() === k) return commands[n].name
        return ""
    }
    Repeater { model: win.capturing ? [] : win.keyState.list
        Item { id: overKey; required property var modelData; Shortcut { sequence: overKey.modelData.seq; onActivated: win.commands[overKey.modelData.n].run() } } }
    function showBuild() { bottom = "build"; term = true; buildOut.follow = true }
    function buildIt() { showBuild(); bld.runDefault() }
    function runTask(id) { showBuild(); bld.run(id) }
    function runIt() { bottom = "terminal"; term = true; Backend.run(""); Qt.callLater(function () { termKeys.forceActiveFocus() }) }
    function attachAsk(config) { if (dbg.active) { toast.say("The debugger is busy. Stop it first.", true); return } ask("attach", { config: config || "" }) }
    function containerAsk() { var c = Backend.container
        if (!c.has) { toast.say("This project has no .devcontainer/devcontainer.json.", true); return }
        if (c.running) { toast.say("Already working in its container.", false); return }
        ask("container") }
    function debugIt() { if (dbg.active) { dbg.resume(); return } bottom = "debug"; term = true; Backend.startDebug("") }
    // ---- back and forward through the places you've been (a jump of more than a few lines, or to another file, is a place)
    property var trail: []
    property int trailAt: -1
    property bool trailBusy: false
    readonly property int tabW: Backend.status.tabWidth || 4
    function noteMove(path, line, col) {
        if (trailBusy || !path) return
        var cur = trailAt >= 0 ? trail[trailAt] : null
        if (cur && cur.path === path && Math.abs(cur.line - line) <= 8) { cur.line = line; cur.col = col; return }
        var t = trail.slice(0, trailAt + 1); t.push({ path: path, line: line, col: col })
        if (t.length > 80) t.shift()
        trail = t; trailAt = t.length - 1 }
    function travel(d) {
        var k = trailAt + d
        while (k >= 0 && k < trail.length && !Backend.fileThere(trail[k].path)) k += d      // (a file since deleted is stepped over)
        if (k < 0 || k >= trail.length) { toast.say(d < 0 ? "That's as far back as it goes." : "That's as far forward as it goes.", false); return }
        trailBusy = true; trailAt = k; trailRest.restart()
        Backend.openRel(trail[k].path, trail[k].line, trail[k].col) }
    Timer { id: trailRest; interval: 220; onTriggered: win.trailBusy = false }
    function toggleSplit() {
        if (split) { split = false; return }
        if (Backend.tabs.length < 2) { toast.say("Open another file to see two side by side.", false); return }
        otherTab = lastCurrent >= 0 && lastCurrent !== Backend.current && lastCurrent < Backend.tabs.length ? lastCurrent : (Backend.current + 1) % Backend.tabs.length
        pane = 0; split = true }
    Connections { target: Backend
        function onChanged() {
            if (Backend.current !== win.lastCurrent) {
                if (win.split && Backend.current === win.otherTab) win.otherTab = win.lastCurrent          // picked the other pane's tab: they swap
                win.lastCurrent = Backend.current }
            if (win.split && (win.otherTab < 0 || win.otherTab >= Backend.tabs.length || win.otherTab === Backend.current)) win.split = false }
        function onAskProgram(guess) { win.ask("debugprog", { now: guess }) }
        function onResultsShown() { win.showPanel("search") }
        function onReplaceReady(pv) {
            if (win.sheet) { toast.say("Press Replace All again to go on.", false); return }
            win.sure({ title: "Replace " + pv.places + (pv.places === 1 ? " place" : " places") + " in " + pv.files + (pv.files === 1 ? " file?" : " files?"),
                       text: "With “" + win.replaceWith + "”, in " + pv.names.join(", ") + (pv.files > pv.names.length ? "…" : "") + ". Open files change in their tab (Ctrl+Z undoes it)"
                             + (pv.closed ? "; the " + pv.closed + " not open are saved, and what they held is kept in their earlier versions." : ".")
                             + (pv.skipped ? " " + pv.skipped + (pv.skipped === 1 ? " other is" : " others are") + " left as they are: the list afterwards says why." : "")
                             + (pv.capped ? " The search stopped at 2,000 matches, so there may be more files: search again afterwards." : ""),
                       button: "Replace All", danger: true, act: function () { return Backend.replaceAll() } }) }
        function onReplaceDone(report) { win.replaceTold = report; win.tellReplaced() }
        function onAskNetcoredbg() { win.sure({ title: "Debugging C# needs netcoredbg", button: "Fetch It",
            text: "netcoredbg is Samsung's open-source .NET debugger (MIT licence). Forge fetches it from its releases on GitHub, about 10 MB, into Sunna's tools folder. Then press F5 again.",
            act: function () { Backend.getNetcoredbg(); return "" } }) }
        function onAskAttach(config) { win.attachAsk(config) }
        function onAskUnreal() { win.ask("unreal", { now: Backend.build.unrealRoot || (Backend.home + "/UnrealEngine") }) }
        function onAskShip() { win.shipping = true }
        function onAskDeck() { win.ask("deck", {}) }
        function onAskStudio() { win.studioOpen = true }
        function onCrashed(r) { win.openCrash(r) } }
    Connections { target: Backend.decks
        function onWantsTerminal(command) { win.bottom = "terminal"; win.term = true; Backend.run(command); Qt.callLater(function () { termKeys.forceActiveFocus() }) }
        function onSaid(msg, wrong) { toast.say(msg, wrong) } }
    Connections { target: Backend.ship
        function onWantsTask(tid) { win.shipping = false; win.bld.refresh(); win.runTask(tid) }
        function onWantsTerminal(command) { win.shipping = false; win.bottom = "terminal"; win.term = true; Backend.run(command); Qt.callLater(function () { termKeys.forceActiveFocus() }) }
        function onSaid(msg, wrong) { toast.say(msg, wrong) } }
    property var findScope: null                          // Find in Selection: [from, to] in the file, else null
    function startFind(rep) {
        finding = true; replacing = rep
        var v = view()
        if (v && v.selected() && v.selected().indexOf("\n") < 0) findBox.text = v.selected()
        else if (v && v.selected().indexOf("\n") >= 0) { var r0 = v.selRange(); findScope = [r0[0], r0[1]] }      // (several lines selected: found in them, as VS Code)
        findBox.forceActiveFocus(); findBox.selectAll(); refind()
    }
    function toggleScope() {
        if (findScope) { findScope = null; refind(); return }
        var v = view(); if (!v) return
        var r = v.selRange()
        if (r[0] === r[1]) { toast.say("Select the part to look in first.", false); return }
        findScope = [r[0], r[1]]; refind()
    }
    function sameCase(found, repl) {                      // Preserve Case: ENEMY → BOSS, Enemy → Boss, enemy → boss
        var letters = found.replace(/[^A-Za-z]/g, "")
        if (!letters || !repl) return repl
        if (letters.length > 1 && letters === letters.toUpperCase()) return repl.toUpperCase()
        if (letters === letters.toLowerCase()) return repl.toLowerCase()
        if (letters.charAt(0) === letters.charAt(0).toUpperCase() && letters.substring(1) === letters.substring(1).toLowerCase()) return repl.charAt(0).toUpperCase() + repl.substring(1)
        return repl
    }
    function replacementFor(found) {                      // a pattern's $1, $2… filled in, as VS Code does
        var r = replaceBox.text
        if (matchRe.on) { var re = pattern(); if (re) r = found.replace(new RegExp(re.source, re.flags.replace("g", "")), r) }
        return keepCase.on2 ? sameCase(found, r) : r
    }
    function pattern() {
        var q = findBox.text
        if (!q) return null
        try {
            var src = matchRe.on ? q : q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
            if (matchWord.on) src = "\\b" + src + "\\b"
            return new RegExp(src, matchCase.on ? "g" : "gi")
        } catch (e) { return null }
    }
    function refind() {
        var v = view(), re = pattern(), out = []
        if (!v || !re) { matches = []; matchAt = -1; return }
        var text = v.allText(), m, lo = findScope ? findScope[0] : 0, hi = findScope ? findScope[1] : text.length
        re.lastIndex = lo
        while ((m = re.exec(text)) !== null && out.length < 5000) { if (m[0].length === 0) { re.lastIndex++; continue } if (m.index + m[0].length > hi) break; out.push([m.index, m.index + m[0].length]) }
        matches = out
        var from = v.cursor(), best = 0
        for (var i = 0; i < out.length; i++) if (out[i][0] >= from - (out[i][1] - out[i][0])) { best = i; break }
        matchAt = out.length ? best : -1
        if (matchAt >= 0) v.selectRange(out[matchAt][0], out[matchAt][1])
    }
    function findKeys(e) {                                // Alt+C, W, R, L, P in the find bar: its switches, as VS Code's
        if (!(e.modifiers & Qt.AltModifier) || (e.modifiers & Qt.ControlModifier)) return false
        var k = e.key
        if (k === Qt.Key_C) { matchCase.on2 = !matchCase.on2; refind() }
        else if (k === Qt.Key_W) { matchWord.on2 = !matchWord.on2; refind() }
        else if (k === Qt.Key_R) { matchRe.on2 = !matchRe.on2; refind() }
        else if (k === Qt.Key_L) toggleScope()
        else if (k === Qt.Key_P) keepCase.on2 = !keepCase.on2
        else return false
        e.accepted = true; return true
    }
    function step(d) { if (!matches.length) return; matchAt = (matchAt + d + matches.length) % matches.length; view().selectRange(matches[matchAt][0], matches[matchAt][1]) }
    function replaceOne() {
        var v = view(); if (!v || matchAt < 0) return
        var m = matches[matchAt], found = v.allText().substring(m[0], m[1]), now = replacementFor(found)
        v.replaceRange(m[0], m[1], now)
        if (findScope) findScope = [findScope[0], findScope[1] + now.length - found.length]
        refind()
    }
    function replaceEvery() {
        var v = view(); if (!v || !matches.length) return
        var n = matches.length, text = v.allText(), edits = [], grow = 0
        for (var i = 0; i < matches.length; i++) { var found = text.substring(matches[i][0], matches[i][1]), now = replacementFor(found)
            edits.push([matches[i][0], matches[i][1], now]); grow += now.length - found.length }
        v.multiBusy = true; Backend.multiEdit(Backend.current, edits, false); v.multiBusy = false        // (one step for Ctrl+Z)
        if (findScope) findScope = [findScope[0], findScope[1] + grow]
        refind(); toast.say("Replaced " + n + (n === 1 ? " place." : " places."), false)
    }
    function paletteRows(text) {
        var out = [], q = text.toLowerCase(), i
        if (text.charAt(0) === ">") {
            q = q.substring(1).trim()
            for (i = 0; i < commands.length; i++) if (commands[i].name.toLowerCase().indexOf(q) >= 0 && (!commands[i].ai || win.aiOn) && (!commands[i].when || commands[i].when())) out.push({ label: commands[i].name, detail: win.keyOf(commands[i]), act: "cmd", n: i })
            var ls = Backend.launches, ts = win.bld.tasks
            for (i = 0; i < ls.length; i++) if (("debug: " + ls[i].name).toLowerCase().indexOf(q) >= 0) out.push({ label: "Debug: " + ls[i].name, detail: ls[i].ok ? "launch.json" : "can't start here", act: "launch", name: ls[i].name })
            var xs = Backend.extensionCommands
            for (i = 0; i < xs.length; i++) if (xs[i].title.toLowerCase().indexOf(q) >= 0) out.push({ label: xs[i].title, detail: "from " + xs[i].from, act: "ext", n: i })
            for (i = 0; i < ts.length; i++) if (("task: " + ts[i].name).toLowerCase().indexOf(q) >= 0) out.push({ label: "Task: " + ts[i].name, detail: ts[i].detail, act: "task", id: ts[i].id })
            return out
        }
        if (text.charAt(0) === ":") {
            var n = parseInt(text.substring(1))
            return [{ label: isNaN(n) ? "Type a line number" : "Go to line " + n, detail: win.view() ? (win.view().lines() === 1 ? "1 line" : win.view().lines() + " lines") : "", act: "line", n: isNaN(n) ? -1 : n }]
        }
        if (text.charAt(0) === "#") {
            var ps = Backend.projectSymbols(text.substring(1))
            for (i = 0; i < ps.length; i++) out.push({ label: ps[i].name, detail: ps[i].kind + " · " + ps[i].rel + ":" + (ps[i].line + 1), act: "psym", path: ps[i].path, n: ps[i].line })
            if (!out.length) out.push({ label: Backend.symbolsBusy ? "Looking through the project…" : "No symbol called that", detail: "", act: "" })
            return out
        }
        if (text.charAt(0) === "@") {
            q = q.substring(1).trim()
            var syms = Backend.symbols(Backend.current)
            for (i = 0; i < syms.length; i++) if (!q || syms[i].name.toLowerCase().indexOf(q) >= 0) out.push({ label: syms[i].name, detail: syms[i].kind + " · line " + (syms[i].line + 1), act: "sym", n: syms[i].line, depth: syms[i].depth })
            return out
        }
        var files = Backend.quickOpen(text)
        for (i = 0; i < files.length; i++) out.push({ label: files[i].name, detail: files[i].where, act: "file", rel: files[i].rel })
        return out
    }
    function choose(row) {
        palOpen = false
        if (!row) return
        if (row.act === "cmd") commands[row.n].run()
        else if (row.act === "ext") { bottom = "terminal"; term = true; Backend.runExtensionCommand(row.n) }
        else if (row.act === "launch") { bottom = "debug"; term = true; Backend.startLaunch(row.name) }
        else if (row.act === "task") runTask(row.id)
        else if (row.act === "file") Backend.openRel(row.rel, -1, 0)
        else if (row.act === "line" && row.n > 0) { var v = view(); if (v) v.goTo(row.n - 1, 0) }
        else if (row.act === "sym") { var w = view(); if (w) w.goTo(row.n, 0) }
        else if (row.act === "psym") Backend.openRel(row.path, row.n, 0)
        if (row.act !== "cmd") Qt.callLater(function () { var x = win.view(); if (x) x.focusEditor() })
    }
    function searchRows(results) {
        var out = [], last = ""
        for (var i = 0; i < results.length; i++) {
            var r = results[i]
            if (r.path !== last) { out.push({ header: true, path: r.path, count: 0 }); last = r.path }
            out.push({ header: false, path: r.path, line: r.line, col: r.col, length: r.length, text: r.text })
        }
        for (var j = 0, h = -1; j < out.length; j++) { if (out[j].header) h = j; else out[h].count++ }
        return out
    }
    function gitInk(kind) { return kind === "new" || kind === "added" ? addInk : kind === "deleted" ? delInk : kind === "conflict" ? Theme.t.cautionText : kind === "inside" ? Theme.t.text_secondary : modInk }
    function gitLetter(kind) { return ({ "new": "U", "added": "A", "deleted": "D", "renamed": "R", "conflict": "!", "changed": "M", "inside": "•" })[kind] || "" }
    function langInk(lang) {
        return ({ "Python": "#4B8BBE", "JavaScript": "#E8C547", "TypeScript": "#3178C6", "C": "#8C9EFF", "C++": "#F06292", "Rust": "#DEA584", "Go": "#00ADD8", "QML": "#41CD52",
                  "Shell": "#89E051", "JSON": "#CBA34A", "Markdown": "#8E9AAF", "HTML": "#E44D26", "CSS": "#2965F1", "YAML": "#CB171E", "TOML": "#9C4221", "Java": "#B07219", "C#": "#178600", "Lua": "#000080",
                  "GDScript": "#478CBF", "Godot Resource": "#6A9FB5", "Godot Shader": "#8FB8DE", "GLSL": "#5686A5", "HLSL": "#AACE60", "CMake": "#DA3434" })[lang] || Theme.t.text_secondary
    }

    ListModel { id: docModel }
    Connections {
        target: Backend
        function onChanged() { win.syncDocs() }
        function onSaid(msg, wrong) { toast.say(msg, wrong) }
        function onTextLoaded(i) { var v = docs.itemAt(i); if (v) v.reload() }
        function onFarDone(i) { var v = docs.itemAt(i); if (v) v.farReady(); if (i === Backend.current && win.panel === "outline") win.refreshOutline() }   // (a long file's outline and folds, ready)
        function onJump(i, line, col) { Backend.select(i); Qt.callLater(function () { var v = docs.itemAt(i); if (v) v.goTo(line, col) }) }
        function onCompletions(i, items) { var v = docs.itemAt(i); if (i === Backend.current && v) v.offer(items) }
        function onHoverText(i, text) { if (i === Backend.current) win.tip = text }
        function onSignature(i, label, a, b, doc) { var v = win.view(); if (i === Backend.current) win.sig = label && v && v.inCall() ? { label: label, a: a, b: b, doc: doc } : null }   // (it can come back after the call was closed)
        function onFixesFound(i, items) { if (i !== Backend.current) return; if (items.length) win.fixMenu = { items: items, k: 0 }; else toast.say("Nothing to fix on this line.", false) }
        function onShown() { win.show(); win.raise(); win.requestActivate() }
    }
    Component.onCompleted: { syncDocs(); if (typeof startPage === "string" && startPage.indexOf("bug:") === 0) { var f = startPage.slice(4); Qt.callLater(function () { win.openBug(f) }) } }
    Connections { target: Backend; function onBugAsked(folder) { win.openBug(folder); win.raise(); win.requestActivate() } }

    Shortcut { sequence: "Ctrl+S"; enabled: win.free("Ctrl+S"); onActivated: win.save() }
    Shortcut { sequence: "Ctrl+Alt+S"; enabled: win.free("Ctrl+Alt+S"); onActivated: toast.say(Backend.saveAll() + " saved", false) }
    Shortcut { sequence: "Ctrl+W"; enabled: win.free("Ctrl+W"); onActivated: if (Backend.current >= 0) win.closeTab(Backend.current) }
    Shortcut { sequence: "Ctrl+P"; enabled: win.free("Ctrl+P"); onActivated: win.openPalette("") }
    Shortcut { sequence: "Ctrl+Shift+P"; enabled: win.free("Ctrl+Shift+P"); onActivated: win.openPalette(">") }
    Shortcut { sequence: "Ctrl+G"; enabled: win.free("Ctrl+G"); onActivated: win.openPalette(":") }
    Shortcut { sequence: "Alt+Left"; enabled: win.free("Alt+Left"); onActivated: win.travel(-1) }
    Shortcut { sequence: "Alt+Right"; enabled: win.free("Alt+Right"); onActivated: win.travel(1) }
    Shortcut { sequence: "Ctrl+Alt+W"; enabled: win.free("Ctrl+Alt+W"); onActivated: Backend.reopenClosed() }
    Shortcut { sequence: "Ctrl+Shift+`"; enabled: win.free("Ctrl+Shift+`"); onActivated: win.newTerm() }
    Shortcut { sequence: "Ctrl+~"; enabled: win.free("Ctrl+~"); onActivated: win.newTerm() }
    Shortcut { sequence: "Ctrl+Shift+O"; enabled: win.free("Ctrl+Shift+O"); onActivated: win.openPalette("@") }
    Shortcut { sequence: "Ctrl+T"; enabled: win.free("Ctrl+T"); onActivated: win.openPalette("#") }
    Shortcut { sequence: "Ctrl+F"; enabled: win.free("Ctrl+F"); onActivated: win.startFind(false) }
    Shortcut { sequence: "Ctrl+H"; enabled: win.free("Ctrl+H"); onActivated: win.startFind(true) }
    Shortcut { sequence: "Ctrl+Shift+F"; enabled: win.free("Ctrl+Shift+F"); onActivated: win.showPanel("search") }
    Shortcut { sequence: "Ctrl+Shift+E"; enabled: win.free("Ctrl+Shift+E"); onActivated: win.showPanel("files") }
    Shortcut { sequence: "Ctrl+Alt+I"; enabled: win.free("Ctrl+Alt+I") && win.aiOn; onActivated: win.side && win.panel === "ai" ? win.side = false : win.showPanel("ai") }
    Shortcut { sequence: "Ctrl+Shift+G"; enabled: win.free("Ctrl+Shift+G"); onActivated: win.showPanel("git") }
    Shortcut { sequence: "Ctrl+Shift+M"; enabled: win.free("Ctrl+Shift+M"); onActivated: win.showPanel("problems") }
    Shortcut { sequence: "Ctrl+Shift+\\"; enabled: win.free("Ctrl+Shift+\\"); onActivated: win.toBracket() }
    Shortcut { sequence: "Ctrl+Shift+T"; enabled: win.free("Ctrl+Shift+T"); onActivated: win.showPanel("tests") }
    Shortcut { sequence: "Ctrl+Alt+B"; enabled: win.free("Ctrl+Alt+B"); onActivated: win.blameOn = !win.blameOn }
    function showCommit(sha, title) { if (!sha) return; var info = Backend.commitInfo(sha); win.ask("diff", { rel: "", staged: false, commit: info, rows: Backend.commitRows(sha, ""), scene: Backend.scenes.commitChanges(sha), words: false }) }
    Shortcut { sequence: "Ctrl+B"; enabled: win.free("Ctrl+B"); onActivated: win.side = !win.side }
    Shortcut { sequence: "Ctrl+`"; enabled: win.free("Ctrl+`"); onActivated: win.toggleTerm() }
    Shortcut { sequence: "F5"; enabled: win.free("F5"); onActivated: win.debugIt() }
    Shortcut { sequence: "Ctrl+,"; enabled: win.free("Ctrl+,"); onActivated: win.ask("settings") }
    Shortcut { sequence: "Ctrl+Shift+["; enabled: win.free("Ctrl+Shift+["); onActivated: { var v = win.view(); if (v) v.foldHere(1) } }
    Shortcut { sequence: "Ctrl+Shift+]"; enabled: win.free("Ctrl+Shift+]"); onActivated: { var v = win.view(); if (v) v.foldHere(-1) } }
    Shortcut { sequence: "Ctrl+Shift+B"; enabled: win.free("Ctrl+Shift+B"); onActivated: win.buildIt() }
    Shortcut { sequence: "F8"; enabled: win.free("F8"); onActivated: win.bld.step(1) }
    Shortcut { sequence: "Shift+F8"; enabled: win.free("Shift+F8"); onActivated: win.bld.step(-1) }
    Shortcut { sequence: "Ctrl+F5"; enabled: win.free("Ctrl+F5"); onActivated: win.runIt() }
    Shortcut { sequence: "Shift+F5"; enabled: win.free("Shift+F5"); onActivated: win.dbg.stop() }
    Shortcut { sequence: "F6"; enabled: win.free("F6"); onActivated: win.dbg.pause() }
    Shortcut { sequence: "F10"; enabled: win.free("F10"); onActivated: win.dbg.stepOver() }
    Shortcut { sequence: "Ctrl+F12"; enabled: win.free("Ctrl+F12"); onActivated: { var v = win.view(); if (!v) return; var lc = v.lineCol(); Backend.goTo(Backend.current, lc[0], lc[1], "implementation") } }
    Shortcut { sequence: "Shift+Alt+H"; enabled: win.free("Shift+Alt+H"); onActivated: { var v = win.view(); if (!v) return; var lc = v.lineCol(); win.showPanel("search"); Backend.showHierarchy(Backend.current, lc[0], lc[1], "calls") } }
    Shortcut { sequence: "Ctrl+F10"; enabled: win.free("Ctrl+F10"); onActivated: { var v = win.view(); if (v) Backend.runToCursor(Backend.current, v.lineCol()[0]) } }
    Shortcut { sequence: "F11"; enabled: win.free("F11"); onActivated: win.dbg.stepIn() }
    Shortcut { sequence: "Shift+F11"; enabled: win.free("Shift+F11"); onActivated: win.dbg.stepOut() }
    Shortcut { sequence: "Ctrl+\\"; enabled: win.free("Ctrl+\\"); onActivated: win.toggleSplit() }
    Shortcut { sequence: "Ctrl+N"; enabled: win.free("Ctrl+N"); onActivated: win.newFile() }
    Shortcut { sequence: "Ctrl+O"; enabled: win.free("Ctrl+O"); onActivated: { win.browseAt = Backend.root || Backend.home; win.ask("open") } }
    Shortcut { sequence: "Ctrl+Shift+I"; enabled: win.free("Ctrl+Shift+I"); onActivated: if (Backend.current >= 0) Backend.format(Backend.current) }
    Shortcut { sequence: "Ctrl+Shift+V"; enabled: win.free("Ctrl+Shift+V"); onActivated: win.togglePreview() }
    Shortcut { sequence: "Alt+Z"; enabled: win.free("Alt+Z"); onActivated: Backend.setWrap(!Backend.wrap) }
    Shortcut { sequences: ["Ctrl+=", "Ctrl++"]; enabled: win.free("Ctrl+="); onActivated: Backend.setSize(Backend.size + 1) }
    Shortcut { sequence: "Ctrl+-"; enabled: win.free("Ctrl+-"); onActivated: Backend.setSize(Backend.size - 1) }
    // between terminals from anywhere while they're showing (not only from inside one)
    Shortcut { sequence: "Ctrl+PgDown"; enabled: win.free("Ctrl+PgDown") && win.term && win.bottom === "terminal"; onActivated: win.nextTerm(1) }
    Shortcut { sequence: "Ctrl+PgUp"; enabled: win.free("Ctrl+PgUp") && win.term && win.bottom === "terminal"; onActivated: win.nextTerm(-1) }
    Shortcut { sequence: "Ctrl+Tab"; enabled: win.free("Ctrl+Tab"); onActivated: if (Backend.tabs.length) Backend.select((Backend.current + 1) % Backend.tabs.length) }
    Shortcut { sequence: "Ctrl+Shift+Tab"; enabled: win.free("Ctrl+Shift+Tab"); onActivated: if (Backend.tabs.length) Backend.select((Backend.current - 1 + Backend.tabs.length) % Backend.tabs.length) }
    Shortcut { sequence: "Escape"; enabled: cloudReview.visible || (!win.bpEditing && (!!win.bug || win.shipping || aiPanel.visible || win.palOpen || win.finding || win.tip !== "" || win.comp.length > 0 || win.menuFor !== null || !!win.sheet || win.sig !== null || win.fixMenu !== null || win.zen))
        onActivated: { if (cloudReview.visible) cloudReview.answer(false); else if (win.sheet) { if (win.sheet.kind === "sure") win.unsure(); else win.sheet = null } else if (win.shipping) win.shipping = false; else if (win.bug) win.bug = null; else if (aiPanel.visible) aiPanel.close(); else if (win.palOpen || win.tip || win.comp.length || win.menuFor || win.sig || win.fixMenu) win.closeOverlays(); else if (win.finding) { win.finding = false; var v = win.view(); if (v) v.focusEditor() } else if (win.zen) win.toggleZen() } }

    islands: [
        // the open files, floating across the top
        Item { id: tabsBar; objectName: "tabsBar"; x: Math.max(slab.x, win.titleEnd + 12); y: win.topY; height: 40; width: win.width - x - toolBox.width - 26; visible: Backend.tabs.length > 0 && !win.zen
            ListView { id: tabList; anchors.fill: parent; orientation: ListView.Horizontal; spacing: 6; clip: true; model: Backend.tabs; boundsBehavior: Flickable.StopAtBounds
                currentIndex: Backend.current
                onCurrentIndexChanged: positionViewAtIndex(currentIndex, ListView.Contain)
                delegate: Pressable { id: tabPill; required property var modelData; required property int index; readonly property bool on: index === Backend.current
                    width: Math.min(230, tabRow.width + 26); height: 36; y: 2; radius: 18
                    color: on ? Qt.alpha(Theme.t.accent, Theme.t.dark ? 0.26 : 0.18) : hovered ? win.glassHover : win.topGlass; border.width: 1; border.color: on ? Qt.alpha(Theme.t.accent, 0.62) : win.topGlassLine
                    onClicked: Backend.select(index)
                    Row { id: tabRow; x: 12; anchors.verticalCenter: parent.verticalCenter; spacing: 7
                        Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: win.langInk(tabPill.modelData.lang) }
                        Label { text: tabPill.modelData.name; font.pixelSize: 12; font.weight: tabPill.on ? Font.DemiBold : Font.Normal; width: Math.min(implicitWidth, 150); elide: Text.ElideMiddle
                            color: tabPill.modelData.errors > 0 ? win.delInk : tabPill.on ? Theme.t.text : Theme.t.text_secondary }
                        Item { width: 16; height: 16; anchors.verticalCenter: parent.verticalCenter
                            Rectangle { visible: tabPill.modelData.dirty && !closeX.hovered; anchors.centerIn: parent; width: 8; height: 8; radius: 4; color: Theme.t.text }
                            Pressable { id: closeX; anchors.fill: parent; radius: 8; color: hovered ? Theme.t.hover : "transparent"; visible: !tabPill.modelData.dirty || hovered || tabPill.hovered
                                onClicked: win.closeTab(tabPill.index)
                                Glyph { anchors.centerIn: parent; name: "x"; size: 10; visible: !tabPill.modelData.dirty || closeX.hovered } } } } } } },
        // The tools on the left, Run and Debug on their own at the right edge: a quick second click on the terminal
        // (or anything else) never lands on Run
        Item { id: toolBox; visible: !win.zen; anchors { right: parent.right; rightMargin: win.liftRight } y: win.topY; height: runBox.height; width: toolsIsland.width + 12 + runBox.width
            Island { id: toolsIsland; objectName: "toolsIsland"; color: win.topGlass; border.color: win.topGlassLine
                Seg { objectName: "newFileButton"; icon: "newfile"; tip: "New file (Ctrl+N)"; onClicked: win.newFile() }
                Seg { icon: "search"; tip: "Go to a file or command (Ctrl+P)"; onClicked: win.openPalette("") }
                Seg { objectName: "termButton"; icon: "terminal"; tip: "Terminal (Ctrl+`)"; on: win.term; onClicked: win.toggleTerm() }
                Seg { icon: "split"; tip: "Two editors side by side (Ctrl+\\)"; on: win.split; onClicked: win.toggleSplit() }
                Seg { objectName: "settingsButton"; icon: "gear"; tip: "Settings (Ctrl+,)"; onClicked: win.ask("settings") } }
            Island { id: runBox; objectName: "runIsland"; x: toolsIsland.width + 12; color: win.topGlass; border.color: win.topGlassLine
                Seg { icon: "bug"; text: win.dbg.active ? "Debugging" : "Debug"; on: win.dbg.active; tip: "Debug (F5)"; onClicked: win.debugIt() }
                Seg { objectName: "buildButton"; visible: win.bld.tasks.length > 0; icon: win.bld.running ? "stop" : "check"; text: win.bld.running ? "Stop" : "Build"; on: win.bld.running
                    tip: win.bld.running ? "Stop “" + win.bld.taskName + "”" : "Build (Ctrl+Shift+B)"; onClicked: win.bld.running ? win.bld.stop() : win.buildIt() }
                Seg { objectName: "runButton"; icon: "play"; text: "Run"; primary: !win.dbg.active; tip: "Run (Ctrl+F5): " + (Backend.runCommand() || "nothing yet"); onClicked: win.runIt() } } },
        Toast { id: toast; z: 60; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 56 } },
        ShipSheet { objectName: "shipSheet"; anchors.fill: parent; z: 33; visible: win.shipping; onClose: { win.shipping = false; win.bld.refresh() } },
        AiPanel { id: aiPanel; z: 27; width: Math.min(680, win.width - 80); x: (win.width - width) / 2; anchors { bottom: parent.bottom; bottomMargin: 48 } maxHeight: win.height * 0.6 },

        // a bug report beside the code: the clip and the screen, where in the code its logs point, the logs, the computer, a note
        Item { id: bugView; objectName: "bugView"; anchors.fill: parent; z: 31; visible: !!win.bug && !!win.bug.folder
            property string tab: "code"
            property int logAt: 0
            readonly property var r: win.bug || ({})
            MouseArea { anchors.fill: parent; onClicked: win.bug = null }
            Rectangle { x: 40; y: 40; width: parent.width - 80; height: parent.height - 80; radius: 18; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                MouseArea { anchors.fill: parent }
                Keys.onEscapePressed: win.bug = null
                Row { id: bugTop; x: 20; y: 16; spacing: 10; width: parent.width - 40; height: 32
                    Glyph { name: "bug"; size: 18; ink: Theme.t.accent; anchors.verticalCenter: parent.verticalCenter }
                    Column { anchors.verticalCenter: parent.verticalCenter; width: parent.width - bugActs.width - 40
                        Label { objectName: "bugTitle"; text: bugView.r.app || ""; font.weight: Font.Bold; font.pixelSize: 15; width: parent.width; elide: Text.ElideRight }
                        Label { text: bugView.r.date || ""; font.pixelSize: 11; secondary: true } } }
                Row { id: bugActs; anchors { right: parent.right; rightMargin: 16; top: parent.top; topMargin: 18 } spacing: 6
                    Btn { objectName: "bugCopy"; text: "Copy for the Issue Tracker"; onClicked: { Backend.bugs.copyIssue(bugView.r.folder); toast.say("Copied: paste it into the issue, and attach the .zip beside the report.", false) } }
                    Seg { icon: "folder"; tip: "Show in Files"; onClicked: Backend.bugs.showInFiles(bugView.r.folder) }
                    Seg { icon: "x"; tip: "Close (Esc)"; onClicked: win.bug = null } }
                // the left: the clip (or the screen as it was), and where the logs point in the code
                Item { id: bugLeft; x: 20; y: 64; width: Math.round((parent.width - 60) * 0.52); height: parent.height - 84
                    Rectangle { id: clipBox; width: parent.width; height: Math.round(width * 9 / 16); radius: 12; color: "#000000"; clip: true
                        Loader { id: clipLoader; anchors.fill: parent; active: bugView.visible && !!bugView.r.clip; source: "BugClip.qml"
                            onLoaded: { item.source = bugView.r.clip; item.poster = bugView.r.picture || "" } }
                        Image { anchors.fill: parent; visible: !bugView.r.clip || clipLoader.status === Loader.Error; source: bugView.r.picture || ""; fillMode: Image.PreserveAspectFit; asynchronous: true }
                        Label { visible: !bugView.r.clip && !bugView.r.picture; anchors.centerIn: parent; color: "#FFFFFF"; opacity: 0.7; text: "No clip or picture in this report"; font.pixelSize: 12 } }
                    Row { id: clipBar; visible: clipLoader.status === Loader.Ready; y: clipBox.height + 8; spacing: 8; width: parent.width
                        Seg { objectName: "clipPlay"; icon: clipLoader.item && clipLoader.item.playing ? "pause" : "play"; tip: clipLoader.item && clipLoader.item.playing ? "Pause" : "Play the clip"
                            onClicked: if (clipLoader.item) clipLoader.item.toggle() }
                        Rectangle { id: clipTrack; width: parent.width - 120; height: 6; radius: 3; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.hover
                            readonly property real frac: clipLoader.item && clipLoader.item.duration > 0 ? clipLoader.item.position / clipLoader.item.duration : 0
                            Rectangle { width: parent.width * parent.frac; height: parent.height; radius: 3; color: Theme.t.accent }
                            MouseArea { anchors.fill: parent; anchors.margins: -8; onClicked: function (m) { if (clipLoader.item) clipLoader.item.seek(clipLoader.item.duration * m.x / clipTrack.width); clipTrack.forceActiveFocus() } }
                            // the keyboard too: ← and → five seconds, with Shift thirty, Home and End, Space plays or pauses
                            activeFocusOnTab: true
                            border.width: activeFocus ? 2 : 0; border.color: Theme.t.accent
                            Accessible.role: Accessible.Slider; Accessible.name: "Where in the clip"; Accessible.focusable: true
                            Keys.onPressed: function (e) {
                                var c = clipLoader.item; if (!c) return
                                var step = ((e.modifiers & Qt.ShiftModifier) ? 30000 : 5000)
                                if (e.key === Qt.Key_Right || e.key === Qt.Key_Left) { c.seek(Math.max(0, Math.min(c.duration, c.position + (e.key === Qt.Key_Right ? step : -step)))); e.accepted = true }
                                else if (e.key === Qt.Key_Home) { c.seek(0); e.accepted = true }
                                else if (e.key === Qt.Key_End) { c.seek(c.duration); e.accepted = true }
                                else if (e.key === Qt.Key_Space && typeof c.toggle === "function") { c.toggle(); e.accepted = true } } }
                        Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; secondary: true
                            text: clipLoader.item ? Math.floor(clipLoader.item.position / 1000) + " / " + Math.round(clipLoader.item.duration / 1000) + " s" : "" } }
                    Label { id: placesHead; y: clipBox.height + (clipBar.visible ? 44 : 12); text: "WHERE THE LOGS POINT IN THE CODE"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                    ListView { id: bugPlaces; objectName: "bugPlaces"; y: placesHead.y + 20; width: parent.width; height: parent.height - y; clip: true; spacing: 2
                        model: bugView.r.places || []; boundsBehavior: Flickable.StopAtBounds
                        delegate: Pressable { required property var modelData; width: bugPlaces.width; height: bpWhat.height + 26; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                            name: modelData.where + ": " + modelData.what; onClicked: { var p = modelData; win.bug = null; Backend.openRel(p.rel, p.line0, 0) }
                            Label { x: 8; y: 4; text: modelData.where; font.family: win.mono; font.pixelSize: 12; color: Theme.t.accent }
                            Label { id: bpWhat; x: 8; y: 22; width: parent.width - 16; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight; text: modelData.what; font.pixelSize: 11; secondary: true } }
                        Label { visible: bugPlaces.count === 0; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                            text: "The logs don't point at this project's code. Open this report with the game's project in Forge to link its lines." } } }
                // the right: the logs (a place in this project's code is a link), the computer, and your note
                Item { x: bugLeft.x + bugLeft.width + 20; y: 64; width: parent.width - x - 20; height: parent.height - 84
                    Row { id: bugTabs; spacing: 2
                        Seg { objectName: "bugTabLogs"; text: "Logs" + ((bugView.r.logs || []).length ? " " + bugView.r.logs.length : ""); on: bugView.tab === "code"; onClicked: bugView.tab = "code" }
                        Seg { text: "Computer"; on: bugView.tab === "system"; onClicked: bugView.tab = "system" }
                        Seg { objectName: "bugTabNote"; text: "Note"; on: bugView.tab === "note"; onClicked: bugView.tab = "note" } }
                    Item { visible: bugView.tab === "code"; y: 40; width: parent.width; height: parent.height - 40
                        Flow { id: logPick; width: parent.width; spacing: 4
                            Repeater { model: bugView.r.logs || []
                                Seg { required property var modelData; required property int index; text: modelData.name; on: bugView.logAt === index; onClicked: bugView.logAt = index } } }
                        ListView { id: logRows; objectName: "logRows"; y: logPick.height + 8; width: parent.width; height: parent.height - y; clip: true; boundsBehavior: Flickable.StopAtBounds
                            model: bugView.r.logs && bugView.r.logs.length ? bugView.r.logs[Math.min(bugView.logAt, bugView.r.logs.length - 1)].rows : []
                            onModelChanged: Qt.callLater(function () { logRows.positionViewAtEnd() })
                            delegate: Text { required property var modelData; width: logRows.width; wrapMode: Text.WrapAnywhere; textFormat: Text.PlainText; font.family: win.mono; font.pixelSize: 11
                                text: modelData.text; font.underline: !!modelData.rel
                                color: modelData.rel ? Theme.t.accent : modelData.kind === "bad" ? win.delInk : modelData.kind === "warn" ? Theme.t.cautionText : Theme.t.text
                                MouseArea { anchors.fill: parent; enabled: !!parent.modelData.rel; cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                    onClicked: { var p = parent.modelData; win.bug = null; Backend.openRel(p.rel, p.line0, 0) } } }
                            Label { visible: logRows.count === 0; secondary: true; font.pixelSize: 11; text: "No logs in this report." } } }
                    Flickable { visible: bugView.tab === "system"; y: 40; width: parent.width; height: parent.height - 40; clip: true; contentHeight: sysText.height; boundsBehavior: Flickable.StopAtBounds
                        TextEdit { id: sysText; width: parent.width; readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap; textFormat: TextEdit.PlainText; text: bugView.r.system || ""
                            font.family: win.mono; font.pixelSize: 11; color: Theme.t.text } }
                    Column { visible: bugView.tab === "note"; y: 40; width: parent.width; spacing: 8
                        Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; text: "What happened, and how to make it happen again. It goes in the report and its .zip (Valhalla shows the same note)." }
                        TextBox { id: bugNote; objectName: "bugNote"; width: parent.width; lines: 6; name: "The bug report's note"; placeholder: "What you did, what you saw, what you expected" }
                        Btn { text: "Save the Note"; primary: true; onClicked: { Backend.bugs.setNote(bugView.r.folder, bugNote.many); win.bug = Backend.bugs.read(bugView.r.folder); toast.say("Note saved in the report.", false) } } } } }
            onVisibleChanged: if (visible) { tab = "code"; logAt = Math.max(0, (r.logs || []).findIndex(function (l) { return l.rows.some(function (x) { return x.rel }) })); bugNote.many = r.note || "" } },

        // the palette: files, commands (>), lines (:) and symbols (@)
        Item { anchors.fill: parent; z: 30; visible: win.palOpen
            MouseArea { anchors.fill: parent; onClicked: win.closeOverlays() }
            Rectangle { objectName: "palette"; x: (parent.width - width) / 2; y: 58; width: Math.min(640, parent.width - 80); height: 66 + Math.min(10, palList.count) * 40; radius: 16
                color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                MouseArea { anchors.fill: parent }
                TextInput { id: palBox; objectName: "palBox"; x: 18; y: 18; width: parent.width - 36; font.pixelSize: 16; color: Theme.t.text; clip: true; selectByMouse: true
                    onTextChanged: { palList.model = win.paletteRows(text); palList.currentIndex = 0 }
                    Keys.onPressed: function (e) {
                        if (e.key === Qt.Key_Down) { palList.currentIndex = Math.min(palList.count - 1, palList.currentIndex + 1); e.accepted = true }
                        else if (e.key === Qt.Key_Up) { palList.currentIndex = Math.max(0, palList.currentIndex - 1); e.accepted = true }
                        else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { win.choose(palList.model[palList.currentIndex]); e.accepted = true }
                        else if (e.key === Qt.Key_Escape) { win.closeOverlays(); e.accepted = true } }
                    Text { visible: !palBox.text; width: parent.width; elide: Text.ElideRight; text: "Type a file's name · > commands · : a line · @ a symbol here · # in the project"; font: palBox.font; color: Theme.t.text_secondary } }
                Connections { target: Backend; function onProjectSymbolsReady() { if (win.palOpen && palBox.text.charAt(0) === "#") { palList.model = win.paletteRows(palBox.text); palList.currentIndex = 0 } } }
                ListView { id: palList; x: 8; y: 54; width: parent.width - 16; height: parent.height - 62; clip: true; boundsBehavior: Flickable.StopAtBounds; highlightMoveDuration: 0
                    delegate: Pressable { required property var modelData; required property int index; width: palList.width; height: 40; radius: 10
                        color: index === palList.currentIndex ? Qt.alpha(Theme.t.accent, 0.22) : hovered ? Theme.t.hover : "transparent"
                        onClicked: win.choose(modelData)
                        Label { x: 12 + (modelData.depth || 0) * 12; width: parent.width * 0.6; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.label; font.weight: Font.DemiBold }
                        Label { anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } width: Math.min(implicitWidth, parent.width * 0.38); elide: Text.ElideLeft
                            text: modelData.detail || ""; secondary: true; font.pixelSize: 11; font.family: modelData.act === "cmd" ? win.mono : Theme.t.font } } } } },

        // a right-click menu in the files list
        Item { anchors.fill: parent; z: 28; visible: win.menuFor !== null
            onVisibleChanged: if (visible && win.menuFor && win.menuFor.keys) Qt.callLater(function () {   // opened from the keyboard: the first item has it
                for (var i = 0; i < menuCol.children.length; i++) if (menuCol.children[i].activeFocusOnTab) { menuCol.children[i].forceActiveFocus(); break } })
            MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onClicked: win.menuFor = null }
            Rectangle { x: win.menuFor ? Math.min(win.menuFor.x, win.width - width - 8) : 0; y: win.menuFor ? Math.min(win.menuFor.y, win.height - height - 8) : 0; width: 210; height: menuCol.height + 12; radius: 12
                color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                Column { id: menuCol; x: 6; y: 6; width: parent.width - 12
                    Repeater { model: !win.menuFor ? [] : win.menuFor.items ? win.menuFor.items.map(function (x) { return x.text }) : win.menuFor.root ? ["New File Here", "New Folder Here", "Open Terminal Here", "Copy Path", "Show in Files", "Add a Folder to the Workspace…"].concat(win.menuFor.space ? ["Remove from the Workspace"] : [])
                                   : win.menuFor.dir ? ["New File Here", "New Folder Here", "Open Terminal Here", "Copy Path", "Rename…", "Move To…", "Show in Files", "Move to Trash"]
                                   : ["Open", "Open Terminal Here", "Copy Path", "Rename…", "Move To…", "Show in Files", "Move to Trash"]
                        Pressable { required property string modelData; required property int index; width: menuCol.width; height: 32; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                            readonly property var item: win.menuFor && win.menuFor.items ? win.menuFor.items[index] || null : null
                            // what was picked is read first: clearing menuFor empties this Repeater, which ends this row (and
                            // with it modelData, win and Backend here), so every item used to do nothing
                            onClicked: { var f = win.menuFor, what = modelData
                                if (item) { var act = item.act; win.menuFor = null; act(); return }
                                if (what === "Add a Folder to the Workspace…") { win.menuFor = null; win.browseAt = f.path.replace(/\/[^\/]+\/?$/, "") || "/"; win.ask("open", { add: true }); return }
                                if (what === "Remove from the Workspace") { win.menuFor = null; var no = Backend.removeFolder(f.path); if (no) toast.say(no, true); return }
                                if (what === "Open") Backend.openFile(f.path)
                                else if (what === "New File Here") win.ask("new", { folder: f.path, dir: false })
                                else if (what === "New Folder Here") win.ask("new", { folder: f.path, dir: true })
                                else if (what === "Rename…") win.ask("rename", { path: f.path, name: f.name })
                                else if (what === "Move To…") win.ask("move", { path: f.path, name: f.name, targets: Backend.moveTargets().filter(function (t) { return t.path !== f.path && t.path.indexOf(f.path + "/") !== 0 && t.path !== f.path.substring(0, f.path.lastIndexOf("/")) }) })
                                else if (what === "Show in Files") Backend.reveal(f.path)
                                else if (what === "Open Terminal Here") { win.bottom = "terminal"; win.term = true; Backend.terminalAt(f.path); Qt.callLater(function () { termKeys.forceActiveFocus() }) }
                                else if (what === "Copy Path") Backend.copyPath(f.path)
                                else win.ask("trash", { path: f.path, name: f.name })
                                win.menuFor = null }
                            Label { x: 10; anchors.verticalCenter: parent.verticalCenter; text: modelData; font.pixelSize: 12; color: modelData === "Move to Trash" || (item && item.danger) ? Theme.t.danger : Theme.t.text } } } } } },

        // sheets: open a folder, unsaved changes, a clash on disk, names, the Run command, a diff
        Item { anchors.fill: parent; z: 32; visible: !!win.sheet
            Rectangle { anchors.fill: parent; radius: win.r; color: Theme.t.scrim; MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onClicked: if (win.sheet && win.sheet.kind === "sure") win.unsure(); else if (win.sheet && win.sheet.kind !== "dirty" && win.sheet.kind !== "clash") win.sheet = null } }
            Rectangle { id: card; anchors.centerIn: parent; radius: 18; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                readonly property string kind: win.sheet ? win.sheet.kind : ""
                width: kind === "settle" ? 640 : kind === "move" ? 470 : kind === "deck" ? 580 : kind === "lfs" || kind === "locks" || kind === "reconcile" || kind === "replaced" ? 540 : kind === "diff" ? win.width - 120 : kind === "settings" || kind === "keys" ? Math.min(win.width - 80, 760) : kind === "open" || kind === "langs" || kind === "branches" || kind === "history" || kind === "attach" || kind === "container" ? 560 : kind === "extensions" ? Math.min(win.width - 80, 720) : 470
                height: kind === "settle" ? Math.min(win.height - 80, 580) : kind === "deck" ? Math.min(win.height - 60, 640) : kind === "move" ? Math.min(win.height - 80, 520) : kind === "lfs" || kind === "locks" || kind === "reconcile" || kind === "replaced" ? Math.min(win.height - 80, 540) : kind === "diff" ? win.height - 100 : kind === "settings" || kind === "keys" || kind === "extensions" ? win.height - 90 : kind === "open" || kind === "langs" || kind === "branches" || kind === "history" || kind === "attach" ? Math.min(win.height - 80, 560) : kind === "container" ? Math.min(win.height - 80, 440) : kind === "dirty" || kind === "clash" || kind === "trash" || kind === "discard" ? 170 : kind === "sure" ? Math.min(win.height - 80, 116 + sureLine.implicitHeight) : kind === "remote" ? 290 : 200
                MouseArea { anchors.fill: parent }
                Label { x: 24; y: 20; width: parent.width - 48; elide: Text.ElideMiddle; font.pixelSize: 17; font.weight: Font.DemiBold
                    text: ({ "open": win.sheet && win.sheet.add ? "Add a folder to the workspace" : "Open a folder", "space": "Save the workspace as a file", "dirty": "Save changes to “" + (win.sheet ? win.sheet.name : "") + "”?", "clash": "This file changed on disk",
                             "new": win.sheet && win.sheet.dir ? "New folder" : "New file", "rename": "Rename “" + (win.sheet ? win.sheet.name : "") + "”",
                             "trash": "Move “" + (win.sheet ? win.sheet.name : "") + "” to the Trash?", "renamesym": "Rename “" + (win.sheet ? win.sheet.name : "") + "” everywhere", "debugprog": "Which program should be debugged?", "fnbreak": "Stop when which function starts?", "unreal": "Where is Unreal Engine?", "theme": "Which theme file?", "remote": "Open a folder on another computer", "attach": "Attach the debugger to a running program", "extensions": "Extensions", "container": "Open this project in its container", "aiask": win.sheet && win.sheet.mode === "write" ? "What should it write?" : "How should it change?", "run": "What Run does", "discard": "Throw away the changes to “" + (win.sheet ? win.sheet.rel : "") + "”?", "sure": win.sheet && win.sheet.title ? win.sheet.title : "", "replaced": win.sheet && win.sheet.report ? win.sheet.report.title : "",
                             "langs": win.sheet && win.sheet.mode === "new" ? "New file in…" : "Languages", "branches": "Branches", "lfs": "Large files (Git LFS)", "locks": "Locks", "reconcile": "Changed without Perforce", "settings": "Settings", "keys": "Keyboard Shortcuts", "history": "History of “" + (win.sheet ? win.sheet.name : "") + "”",
                             "diff": (win.sheet ? win.sheet.rel : "") + (win.sheet && win.sheet.staged ? "  ·  staged" : ""),
                             "settle": "Settle the scene “" + (win.sheet ? win.sheet.rel : "") + "”", "move": "Move “" + (win.sheet ? win.sheet.name : "") + "” to…", "deck": "Steam Deck" })[card.kind] || "" }
                // ---- Settings: Code's own, kept in its settings.json under VS Code's names; a project's .vscode/settings.json lies over them
                ListView { id: setList; objectName: "settingsList"; visible: card.kind === "settings"; x: 24; y: 58; width: parent.width - 48; height: parent.height - 58 - 66; clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: card.kind === "settings" ? Backend.settingsList : []
                    property real keepY: 0                                  // (the list is made again when a setting changes: stay where you were)
                    onModelChanged: contentY = keepY
                    function set(key, value) { keepY = contentY; Backend.setSetting(key, value) }
                    section.property: "group"
                    section.delegate: Label { required property string section; height: 34; verticalAlignment: Text.AlignBottom; bottomPadding: 6; text: section.toUpperCase(); font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                    delegate: Item { id: setRow; required property var modelData; width: setList.width - 8; height: Math.max(46, setCol.height + 16)
                        readonly property bool wide: modelData.kind === "globs"
                        Column { id: setCol; y: 8; width: parent.width - (setRow.wide ? 0 : 250); spacing: 2
                            Label { width: parent.width; elide: Text.ElideRight; text: setRow.modelData.title; font.pixelSize: 13; font.weight: setRow.modelData.changed ? Font.DemiBold : Font.Normal }
                            Label { visible: text !== ""; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; text: setRow.modelData.about }
                            Label { visible: setRow.modelData.where === "project"; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; color: win.modInk; text: "This project's .vscode/settings.json sets this." }
                            Label { width: parent.width; elide: Text.ElideRight; secondary: true; font.pixelSize: 10; font.family: win.mono; opacity: 0.7; text: setRow.modelData.key }
                            Rectangle { visible: setRow.wide; width: parent.width - 40; height: 64; radius: 10; color: Theme.t.capsule; border.width: 1; border.color: globBox.activeFocus ? Theme.t.accent : Theme.t.capsule_border
                                Flickable { anchors { fill: parent; margins: 8 } contentHeight: globBox.contentHeight; clip: true
                                    TextEdit { id: globBox; width: parent.width; text: setRow.modelData.kind === "globs" ? setRow.modelData.value : ""; color: Theme.t.text; font.family: win.mono; font.pixelSize: 12; selectByMouse: true
                                        onActiveFocusChanged: if (!activeFocus && setRow.modelData.kind === "globs" && text !== setRow.modelData.value) setList.set(setRow.modelData.key, text) } } } }
                        Row { visible: !setRow.wide; anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } spacing: 6; opacity: setRow.modelData.where === "project" ? 0.55 : 1
                            Seg { visible: setRow.modelData.changed; icon: "refresh"; tip: "Back to Forge's own"; onClicked: { setList.keepY = setList.contentY; Backend.resetSetting(setRow.modelData.key) } }
                            Toggle { visible: setRow.modelData.kind === "bool"; anchors.verticalCenter: parent.verticalCenter; on: setRow.modelData.kind === "bool" && setRow.modelData.value === true; onToggled: function (v) { setList.set(setRow.modelData.key, v) } }
                            Repeater { model: setRow.modelData.choices
                                Seg { required property string modelData; text: setRow.modelData.choiceLabels[modelData] || modelData
                                    on: setRow.modelData.value === modelData; onClicked: setList.set(setRow.modelData.key, modelData) } }
                            Rectangle { visible: ["int", "numbers", "text"].indexOf(setRow.modelData.kind) >= 0; width: setRow.modelData.kind === "int" ? 70 : 170; height: 30; radius: 10; anchors.verticalCenter: parent.verticalCenter
                                color: Theme.t.capsule; border.width: 1; border.color: setIn.activeFocus ? Theme.t.accent : Theme.t.capsule_border
                                TextInput { id: setIn; anchors { fill: parent; leftMargin: 10; rightMargin: 10 } verticalAlignment: TextInput.AlignVCenter; clip: true; color: Theme.t.text; font.pixelSize: 13; selectByMouse: true
                                    readOnly: setRow.modelData.kind === "text"; text: "" + setRow.modelData.value
                                    onEditingFinished: if (!readOnly && text !== "" + setRow.modelData.value) setList.set(setRow.modelData.key, setRow.modelData.kind === "int" ? (parseInt(text) || 0) : text) } } } } }
                Row { visible: card.kind === "settings"; anchors { left: parent.left; leftMargin: 20; bottom: parent.bottom; bottomMargin: 18 } spacing: 4
                    Seg { text: "Keyboard Shortcuts…"; onClicked: win.ask("keys") }
                    Seg { text: "settings.json"; tip: "Open Forge's settings file to edit by hand"; tipAbove: true; onClicked: { win.sheet = null; Backend.openSettingsFile() } }
                    Seg { text: "Import a Theme…"; onClicked: win.ask("theme", { now: "" }) }
                    Seg { text: "Extensions…"; onClicked: win.ask("extensions") }
                    Seg { visible: Backend.vscodeFolder !== ""; text: "Bring from VS Code"; tip: "Your snippets, settings and key bindings, from " + Backend.vscodeFolder; tipAbove: true; onClicked: win.saidImport(Backend.importFromVSCode()) } }
                // the computers you've opened before, and the ones ~/.ssh/config names
                Flow { visible: card.kind === "remote" && Backend.remoteHosts.length > 0; x: 24; y: 176; width: parent.width - 48; height: 50; clip: true; spacing: 6
                    Repeater { model: card.kind === "remote" ? Backend.remoteHosts.slice(0, 8) : []
                        Seg { required property string modelData; text: modelData; onClicked: nameBox.text = modelData } } }
                // ---- Extensions: what is installed, a .vsix to install, and the Open VSX registry to look in
                Item { id: extPage; objectName: "extPage"; visible: card.kind === "extensions"; x: 24; y: 56; width: parent.width - 48; height: parent.height - 56 - 66
                    property var found: []
                    property string why: ""
                    property bool looking: false
                    property bool store: false                       // looking in the registry, not at what is installed
                    onVisibleChanged: if (visible) { store = false; found = []; why = ""; extFind.text = "" }
                    Connections { target: Backend
                        function onExtensionsFound(rows, why) { extPage.found = rows; extPage.why = why; extPage.looking = false }
                        function onExtensionInstalled() { extFind.text = "" }
                    }
                    Row { id: extTop; width: parent.width; height: 30; spacing: 6
                        Seg { text: "Installed"; on: !extPage.store; onClicked: extPage.store = false }
                        Seg { text: "Open VSX"; on: extPage.store; tip: "The open registry of VS Code extensions (open-vsx.org)"; onClicked: { extPage.store = true; if (!extPage.found.length && !extPage.looking) { extPage.looking = true; Backend.searchExtensions("") } } }
                        Field { id: extFind; objectName: "extFind"; width: parent.width - 240; placeholder: extPage.store ? "Search Open VSX: a theme, a language, snippets…" : "A .vsix file to install: /home/you/Downloads/theme.vsix"
                            onAccepted: extPage.go() }
                        Seg { text: extPage.store ? "Search" : "Install"; onClicked: extPage.go() } }
                    function go() { if (store) { looking = true; why = ""; Backend.searchExtensions(extFind.text) }
                        else Backend.installExtensionInBackground(extFind.text) }
                    Label { id: extIntro; y: 38; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "Forge uses the parts of a VS Code extension that are data: colour themes, snippets, file types, key bindings. An extension's program runs only inside VS Code itself, so Code leaves that part out and says so." }
                    Label { id: extWarning; y: extIntro.y + extIntro.height + 6; width: parent.width; wrapMode: Text.WordWrap
                        visible: !extPage.store && text.length > 0; text: card.kind === "extensions" ? Backend.extensionProblem : "" }
                    ListView { id: extList; objectName: "extList"; visible: !extPage.store
                        y: extWarning.visible ? Math.max(78, extWarning.y + extWarning.height + 6) : 78
                        width: parent.width; height: parent.height - y; clip: true; boundsBehavior: Flickable.StopAtBounds; spacing: 4
                        model: card.kind === "extensions" ? Backend.extensions : []
                        delegate: Rectangle { id: extRow; required property var modelData; width: extList.width - 6; height: extCol.height + 16; radius: 10; color: Qt.alpha(Theme.t.text, 0.04)
                            readonly property var themes: Backend.extensionThemes.filter(function (t) { return t.ext === extRow.modelData.id })
                            Column { id: extCol; x: 12; y: 8; width: parent.width - 24; spacing: 3
                                Item { width: parent.width; height: 24
                                    Label { width: parent.width - 170; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; font.weight: Font.DemiBold; opacity: extRow.modelData.on ? 1 : 0.5
                                        text: extRow.modelData.name + (extRow.modelData.version ? "  " + extRow.modelData.version : "") }
                                    Row { anchors.right: parent.right; spacing: 4
                                        Seg { text: extRow.modelData.on ? "On" : "Off"; on: extRow.modelData.on; onClicked: Backend.setExtensionOn(extRow.modelData.id, !extRow.modelData.on) }
                                        Seg { text: "Remove"; onClicked: { var id = extRow.modelData.id, nm = extRow.modelData.name || id; win.sure({ title: "Remove “" + nm + "”?", text: "Its themes, snippets and commands go. You can add it again from Extensions.", button: "Remove", danger: true, act: function () { Backend.removeExtension(id); return "" } }) } } } }
                                Label { visible: text !== ""; width: parent.width; elide: Text.ElideRight; maximumLineCount: 2; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12; text: extRow.modelData.about }
                                Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                                    text: "In use: " + extRow.modelData.takes + (extRow.modelData.leaves ? "   ·   Left out: " + extRow.modelData.leaves : "") }
                                Flow { visible: extRow.themes.length > 0 && extRow.modelData.on; width: parent.width; spacing: 4
                                    Repeater { model: extRow.themes
                                        Seg { required property var modelData; text: modelData.label; on: Backend.theme.name === modelData.label && Backend.theme.ext === modelData.ext
                                            onClicked: { var no = Backend.useExtensionTheme(modelData.ext, modelData.label); if (no) toast.say(no, true) } } } } } } }
                    Label { visible: !extPage.store && extList.count === 0; anchors.centerIn: parent; width: parent.width - 80; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                        text: "No extensions yet. Look in Open VSX, or give a .vsix file above." }
                    ListView { id: vsxList; objectName: "vsxList"; visible: extPage.store; y: 78; width: parent.width; height: parent.height - 78; clip: true; boundsBehavior: Flickable.StopAtBounds; spacing: 2
                        model: extPage.found
                        delegate: Pressable { id: vsxRow; required property var modelData; width: vsxList.width - 6; height: 50; radius: 10; color: hovered ? Theme.t.hover : "transparent"
                            Label { x: 12; y: 7; width: parent.width - 130; elide: Text.ElideRight; font.weight: Font.DemiBold; text: vsxRow.modelData.title + "   " + vsxRow.modelData.namespace + "." + vsxRow.modelData.name }
                            Label { x: 12; y: 27; width: parent.width - 130; elide: Text.ElideRight; font.pixelSize: 11; secondary: true; text: vsxRow.modelData.about }
                            Seg { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } text: "Install"; onClicked: Backend.fetchExtension(vsxRow.modelData.namespace, vsxRow.modelData.name) } } }
                    Label { visible: extPage.store && vsxList.count === 0; anchors.centerIn: parent; width: parent.width - 80; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                        text: extPage.looking ? "Asking the registry…" : extPage.why ? extPage.why : "Nothing found." } }
                // ---- attach: your running programs; pick one and the debugger joins it (it keeps running when you detach)
                Field { id: attachFilter; objectName: "attachFilter"; visible: card.kind === "attach"; x: 24; y: 56; width: parent.width - 48; placeholder: "Find by name, command or number"
                    onVisibleChanged: if (visible) { text = ""; focusIn(); card.attachTick++ } }
                property int attachTick: 0
                Timer { interval: 2500; repeat: true; running: card.kind === "attach"; onTriggered: card.attachTick++ }
                property var attachRows: card.kind === "attach" && attachTick >= 0 ? Backend.runningPrograms(attachFilter.text) : []
                ListView { id: attachList; objectName: "attachList"; visible: card.kind === "attach"; x: 12; y: 98; width: parent.width - 24; height: parent.height - 98 - (Backend.attachNote ? 104 : 66); clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: card.attachRows
                    delegate: Pressable { id: attachRow; required property var modelData; width: attachList.width - 6; height: 44; radius: 10; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: { var c = win.sheet.config; win.sheet = null; win.bottom = "debug"; win.term = true; Backend.attachTo(modelData.pid, c) }
                        Label { x: 12; y: 5; width: parent.width - 150; elide: Text.ElideRight; font.weight: Font.DemiBold; text: attachRow.modelData.name }
                        Label { x: 12; y: 24; width: parent.width - 150; elide: Text.ElideMiddle; font.pixelSize: 11; font.family: win.mono; secondary: true; text: attachRow.modelData.command }
                        Label { anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } font.pixelSize: 11; secondary: true
                            text: (attachRow.modelData.kind === "python" ? "Python · " : "") + attachRow.modelData.pid } } }
                Label { visible: card.kind === "attach" && attachList.count === 0; anchors.centerIn: parent; secondary: true; text: attachFilter.text ? "None of your running programs match." : "None of your programs are running." }
                Label { visible: card.kind === "attach" && Backend.attachNote !== ""; x: 24; anchors { bottom: parent.bottom; bottomMargin: 62 } width: parent.width - 48; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight; font.pixelSize: 11; secondary: true; text: Backend.attachNote }
                // ---- a dev container: what the project's devcontainer.json will do here, before it does it
                Flickable { visible: card.kind === "container"; x: 24; y: 56; width: parent.width - 48; height: parent.height - 56 - 66; clip: true; contentHeight: boxCol.height; boundsBehavior: Flickable.StopAtBounds
                    Column { id: boxCol; width: parent.width - 8; spacing: 6
                        Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                            text: card.kind !== "container" ? "" : Backend.container.problem ? Backend.container.problem
                                : "“" + Backend.container.title + "”, with " + (Backend.container.engine === "podman" ? "Podman" : "Docker") + ". Your files stay in this folder and are edited here; Run, Build and the debugger happen inside the container. Its devcontainer.json is the project's own instructions, so read what it will do:" }
                        Repeater { model: card.kind === "container" && !Backend.container.problem ? Backend.container.asks : []
                            Row { required property string modelData; width: boxCol.width; spacing: 8
                                Label { text: "•"; secondary: true }
                                Label { width: parent.width - 20; wrapMode: Text.WrapAnywhere; font.pixelSize: 12; font.family: modelData.indexOf("Run inside") === 0 || modelData.indexOf("Extra options") === 0 ? win.mono : Theme.t.font
                                    color: modelData.indexOf("PRIVILEGED") >= 0 || modelData.indexOf("NOT done") === 0 ? win.delInk : Theme.t.text; text: modelData } } } } }
                // ---- a file's history: a copy kept at every save; pick one to see what changed since, and go back to it if you like
                ListView { id: fileHist; objectName: "historyList"; visible: card.kind === "history"; x: 16; y: 58; width: parent.width - 32; height: parent.height - 58 - 66; clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: card.kind === "history" ? win.sheet.rows : []
                    delegate: Pressable { id: fileHistRow; required property var modelData; required property int index; width: fileHist.width - 6; height: 36; radius: 9; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: { var s = win.sheet; win.ask("diff", { rel: s.name + "  ·  " + modelData.when + "  →  now", staged: false, rows: Backend.historyDiff(s.tab, modelData.id), restore: { tab: s.tab, id: modelData.id } }) }
                        Label { x: 12; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 13; text: fileHistRow.modelData.when }
                        Label { anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } secondary: true; font.pixelSize: 12
                            text: fileHistRow.modelData.lines + (fileHistRow.modelData.lines === 1 ? " line" : " lines") + (fileHistRow.index === 0 ? "  ·  the latest" : "") } } }
                Label { visible: card.kind === "history" && fileHist.count === 0; anchors.centerIn: parent; width: parent.width - 80; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                    text: Backend.options.history ? "Nothing kept yet. Forge keeps a copy each time this file is saved, for a month." : "Keeping a history is switched off in Settings." }
                // ---- Keyboard Shortcuts: click a command, press its new keys
                Item { id: keysPage; visible: card.kind === "keys"; x: 24; y: 56; width: parent.width - 48; height: parent.height - 56 - 66
                    property string taking: ""                            // the command whose new shortcut is being pressed
                    onVisibleChanged: { taking = ""; win.capturing = false; if (visible) keyFilter.focusIn() }
                    onTakingChanged: { win.capturing = taking !== ""; if (taking !== "") keyCatch.forceActiveFocus() }
                    readonly property var rows: { var q = keyFilter.text.toLowerCase(), o = win.keyOver, mine = Backend.ownKeys, out = []
                        for (var n = 0; n < win.commands.length; n++) { var c = win.commands[n], k = win.keyOf(c)
                            if (!q || c.name.toLowerCase().indexOf(q) >= 0 || (k || "").toLowerCase().indexOf(q) >= 0) out.push({ name: c.name, key: k || "", own: mine[c.name] !== undefined, other: o[c.name] !== undefined && o[c.name].toLowerCase() !== (c.key || "").toLowerCase() }) }
                        return out }
                    Field { id: keyFilter; width: 260; placeholder: "Find a command or a key" }
                    Row { anchors.right: parent.right; height: 30; spacing: 4
                        Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 12; text: "Keys like" }
                        Seg { text: "Forge"; on: Backend.options.keymap === "Huginn"; onClicked: Backend.setSetting("huginn.keymap", "Huginn") }
                        Seg { text: "VS Code"; on: Backend.options.keymap === "VS Code"; onClicked: Backend.setSetting("huginn.keymap", "VS Code") } }
                    Item { id: keyCatch; focus: keysPage.taking !== ""
                        Keys.onPressed: function (e) {
                            if (keysPage.taking === "") return
                            e.accepted = true
                            if (e.key === Qt.Key_Escape) { keysPage.taking = ""; return }
                            var seq = (e.key === Qt.Key_Backspace || e.key === Qt.Key_Delete) && e.modifiers === Qt.NoModifier ? "" : Backend.keyName(e.key, e.modifiers)
                            if (seq === "" && e.key !== Qt.Key_Backspace && e.key !== Qt.Key_Delete) return            // a modifier on its own: keep waiting
                            var was = seq ? win.commandWith(seq, keysPage.taking) : ""
                            Backend.setKey(keysPage.taking, seq)
                            if (was) { Backend.setKey(was, ""); toast.say(seq + " was “" + was + "”, which has no shortcut now.", false) }
                            keysPage.taking = "" } }
                    ListView { id: keyList; objectName: "keyList"; y: 40; width: parent.width; height: parent.height - 40; clip: true; boundsBehavior: Flickable.StopAtBounds; model: keysPage.rows; reuseItems: true
                        delegate: Pressable { id: keyRow; required property var modelData; width: keyList.width - 8; height: 32; radius: 8
                            readonly property bool taking: keysPage.taking === modelData.name
                            color: taking ? Qt.alpha(Theme.t.accent, 0.22) : hovered ? Theme.t.hover : "transparent"
                            onClicked: keysPage.taking = taking ? "" : modelData.name
                            Label { x: 10; width: parent.width - 300; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 13; text: keyRow.modelData.name }
                            Label { anchors { right: parent.right; rightMargin: 44; verticalCenter: parent.verticalCenter } font.pixelSize: 12; font.family: keyRow.taking ? Theme.t.font : win.mono
                                font.weight: keyRow.modelData.own ? Font.DemiBold : Font.Normal; color: keyRow.taking ? Theme.t.accent : keyRow.modelData.own || keyRow.modelData.other ? Theme.t.text : Theme.t.text_secondary
                                text: keyRow.taking ? "Press the keys  (Esc: leave it, Backspace: none)" : keyRow.modelData.key || "—" }
                            Seg { visible: keyRow.modelData.own && !keyRow.taking; anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } icon: "refresh"; tip: "Back to Forge's own"
                                onClicked: Backend.resetKey(keyRow.modelData.name) } } } }
                Row { visible: card.kind === "keys"; anchors { left: parent.left; leftMargin: 20; bottom: parent.bottom; bottomMargin: 18 } spacing: 4
                    Seg { text: "Settings…"; onClicked: win.ask("settings") }
                    Seg { text: "Put Them All Back"; onClicked: win.sure({ title: "Put every shortcut back as it came?", text: "Every key you changed goes back to Forge's own.", button: "Put Them Back", danger: true, act: function () { Backend.resetKeys(); return "" } }) }
                    Seg { visible: Backend.vscodeFolder !== ""; text: "Bring from VS Code"; tipAbove: true; tip: "Your key bindings (and snippets and settings), from " + Backend.vscodeFolder; onClicked: win.saidImport(Backend.importFromVSCode()) } }
                // Languages: pick one for a new file (it starts with a few lines of it), or add what one needs: its helper
                // for suggestions and problems, and its tools for Run (from Ubuntu, or npm into your own folder)
                Label { visible: card.kind === "langs"; x: 24; y: 48; width: parent.width - 48; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                    text: win.sheet && win.sheet.mode === "new" ? "The file starts with a few lines of the language, in " + (Backend.root ? Backend.rootName : "Documents") + "."
                                                                : "Every language is coloured. Adding one puts in its helper (suggestions, problems, go to definition) and the tools Run uses." }
                ListView { id: langList; visible: card.kind === "langs"; x: 12; y: 86; width: parent.width - 24; height: parent.height - 150; clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: card.kind === "langs" ? Backend.languages : []
                    delegate: Pressable { required property var modelData; width: langList.width; height: 46; radius: 10; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: if (win.sheet.mode === "new") { Backend.newFileIn(modelData.name); win.sheet = null }   // (closing the sheet ends this row)
                        Label { x: 12; y: 6; text: modelData.name; font.weight: Font.DemiBold }
                        Label { x: 12; y: 25; font.pixelSize: 11; secondary: true
                            text: modelData.adding ? "Adding…" : modelData.helper ? "Ready · " + modelData.helper + (modelData.tools ? "" : " · its tools aren't in yet")
                                  : modelData.hasHelper ? "Colours only until its helper is added" : "Colours" + (modelData.tools ? "" : " · its tools aren't in yet") }
                        Label { anchors { right: addLang.left; rightMargin: 12; verticalCenter: parent.verticalCenter } text: modelData.ext; font.family: win.mono; font.pixelSize: 11; secondary: true }
                        Btn { id: addLang; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                            visible: modelData.canAdd || modelData.adding; enabled: !modelData.adding; text: modelData.adding ? "Adding…" : "Add"
                            onClicked: { var lang = modelData.name; Backend.addLanguage(lang) } } } }
                // Branches: switch to one, start a new one from here, or delete one that's merged
                // ---- Git LFS: which kinds of file it keeps, the ones nobody can merge lockable
                Column { objectName: "lfsSheet"; visible: card.kind === "lfs"; x: 24; y: 52; width: parent.width - 48; spacing: 8
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                        text: "Big art, sound and level files are kept on the LFS server, with a small pointer in Git, so the repository stays quick to clone. " +
                              "Lockable ones (they can't be merged) stay read-only until you lock them, and a lock tells everyone who's changing it." } }
                ListView { id: lfsList; objectName: "lfsList"; visible: card.kind === "lfs"; x: 12; y: 118; width: parent.width - 24; height: parent.height - 118 - 70; clip: true
                    boundsBehavior: Flickable.StopAtBounds; model: card.kind === "lfs" && win.sheet ? win.sheet.rows : []
                    delegate: Pressable { id: lr; required property var modelData; required property int index; width: lfsList.width; height: 34; radius: 8
                        color: hovered ? Theme.t.hover : "transparent"; enabled: !modelData.tracked
                        onClicked: { var rows = win.sheet.rows.slice(); rows[index] = Object.assign({}, rows[index], { on: !rows[index].on }); win.sheet = Object.assign({}, win.sheet, { rows: rows }) }
                        Rectangle { x: 10; width: 16; height: 16; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: lr.modelData.on || lr.modelData.tracked ? Theme.t.accent : "transparent"
                            border.width: 1.5; border.color: lr.modelData.on || lr.modelData.tracked ? Theme.t.accent : Theme.t.line
                            Glyph { visible: lr.modelData.on || lr.modelData.tracked; anchors.centerIn: parent; name: "check"; size: 11; ink: Theme.t.onAccent } }
                        Label { x: 36; anchors.verticalCenter: parent.verticalCenter; text: lr.modelData.pattern; font.family: win.mono; font.pixelSize: 12; opacity: lr.modelData.tracked ? 0.6 : 1 }
                        Label { x: 150; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; secondary: true
                            text: lr.modelData.tracked ? "kept already" : lr.modelData.here ? lr.modelData.here + (lr.modelData.here === 1 ? " file here" : " files here") : "none yet" }
                        Pressable { visible: !lr.modelData.tracked; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } height: 24; width: lkL.width + 30; radius: 12
                            color: lr.modelData.lockable ? Qt.alpha(Theme.t.accent, 0.2) : Theme.t.hover
                            onClicked: { var rows = win.sheet.rows.slice(); rows[lr.index] = Object.assign({}, rows[lr.index], { lockable: !rows[lr.index].lockable }); win.sheet = Object.assign({}, win.sheet, { rows: rows }) }
                            Glyph { x: 8; anchors.verticalCenter: parent.verticalCenter; name: lr.modelData.lockable ? "lock" : "unlock"; size: 11 }
                            Label { id: lkL; x: 22; anchors.verticalCenter: parent.verticalCenter; text: lr.modelData.lockable ? "Lockable" : "Not lockable"; font.pixelSize: 11 } } } }
                // ---- Perforce: files changed, added or deleted without it being told (edited without checking out, say)
                Label { visible: card.kind === "reconcile"; x: 24; y: 52; width: parent.width - 48; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                    text: win.sheet && win.sheet.rows && win.sheet.rows.length ? "These differ from what Perforce has, and aren't checked out. Opening them puts them in your changelist." : "Everything matches what Perforce has." }
                ListView { objectName: "reconcileList"; visible: card.kind === "reconcile"; x: 12; y: 96; width: parent.width - 24; height: parent.height - 96 - 70; clip: true
                    model: card.kind === "reconcile" && win.sheet ? win.sheet.rows : []
                    delegate: Item { required property var modelData; width: ListView.view.width; height: 28
                        readonly property string act: modelData.action.indexOf("add") >= 0 ? "added" : modelData.action.indexOf("delete") >= 0 ? "deleted" : "changed"
                        Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: win.gitLetter(parent.act); color: win.gitInk(parent.act); font.weight: Font.Bold; font.pixelSize: 11 }
                        Label { x: 30; width: parent.width - 40; elide: Text.ElideLeft; anchors.verticalCenter: parent.verticalCenter; text: modelData.path; font.pixelSize: 12 } } }
                // ---- Replace All, afterwards: what became of each file
                Label { visible: card.kind === "replaced"; x: 24; y: 52; width: parent.width - 48; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                    text: card.kind === "replaced" ? win.sheet.report.text : "" }
                ListView { id: repList; objectName: "replacedList"; visible: card.kind === "replaced"; x: 24; y: 92; width: parent.width - 48; height: parent.height - 92 - 70; clip: true
                    boundsBehavior: Flickable.StopAtBounds; model: card.kind === "replaced" ? win.sheet.report.rows : []
                    section.property: "group"
                    section.delegate: Label { required property string section; height: 32; verticalAlignment: Text.AlignBottom; bottomPadding: 5; text: section; font.pixelSize: 12; font.weight: Font.DemiBold }
                    delegate: Column { required property var modelData; width: repList.width; bottomPadding: 6
                        Label { width: parent.width; elide: Text.ElideLeft; text: modelData.name; font.pixelSize: 12 }
                        Label { visible: text !== ""; width: parent.width; wrapMode: Text.WordWrap; text: modelData.note; font.pixelSize: 11; secondary: true } } }
                // ---- the locks on the LFS server: yours to let go of, others' to break if you must
                Label { visible: card.kind === "locks"; x: 24; y: 52; width: parent.width - 48; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                    text: Backend.vcs.lockWhy ? "The LFS server didn't answer: " + Backend.vcs.lockWhy : Backend.vcs.locks.length ? "Locked files can only be changed by whoever locked them." : "Nobody has a file locked." }
                ListView { id: lockList; objectName: "lockList"; visible: card.kind === "locks"; x: 12; y: 90; width: parent.width - 24; height: parent.height - 90 - 70; clip: true
                    boundsBehavior: Flickable.StopAtBounds; model: card.kind === "locks" ? Backend.vcs.locks : []
                    delegate: Item { id: lk; required property var modelData; width: lockList.width; height: 40
                        Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "lock"; size: 13; ink: lk.modelData.mine ? Theme.t.accent : win.delInk }
                        Column { x: 32; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 32 - lkBtn.width - 16
                            Label { width: parent.width; elide: Text.ElideLeft; text: lk.modelData.path; font.pixelSize: 12 }
                            Label { text: lk.modelData.mine ? "Yours" : lk.modelData.who; font.pixelSize: 10; secondary: true } }
                        Btn { id: lkBtn; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                            text: lk.modelData.mine ? "Unlock" : "Break Lock"; danger: !lk.modelData.mine
                            onClicked: { var path = lk.modelData.path, mine = lk.modelData.mine
                                if (mine) { var why = Backend.unlockFile(path, false); if (why) toast.say(why, true); return }
                                win.sure({ title: "Break " + (lk.modelData.who || "their") + "'s lock on “" + path.split("/").pop() + "”?",
                                           text: "They're told nothing, and work they haven't pushed on it may clash with yours. Only do this when they can't unlock it themselves.",
                                           button: "Break the Lock", danger: true, act: function () { return Backend.unlockFile(path, true) } }) } } } }
                property var branchRows: card.kind === "branches" ? Backend.branches() : []
                Row { visible: card.kind === "branches"; x: 24; y: 52; width: parent.width - 48; spacing: 8
                    TextBox { id: branchName; width: parent.width - newBranchBtn.width - 8; mono: true; placeholder: "a new branch, from here"; onAccepted: newBranchBtn.clicked() }
                    Btn { id: newBranchBtn; text: "Start Branch"; primary: branchName.text.trim() !== ""; anchors.verticalCenter: parent.verticalCenter
                        onClicked: { var why = Backend.newBranch(branchName.text); if (why) toast.say(why, true); else { branchName.text = ""; win.sheet = null } } } }
                ListView { id: branchList; visible: card.kind === "branches"; x: 12; y: 100; width: parent.width - 24; height: parent.height - 164; clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: card.branchRows
                    delegate: Pressable { required property var modelData; width: branchList.width; height: 46; radius: 10; color: modelData.current ? Qt.alpha(Theme.t.accent, 0.16) : hovered ? Theme.t.hover : "transparent"
                        onClicked: { if (modelData.current) return; var name = modelData.name, why = Backend.switchBranch(name); if (why) toast.say(why, true); else win.sheet = null }
                        Glyph { x: 12; anchors.verticalCenter: parent.verticalCenter; name: modelData.current ? "check" : "route"; size: 14; ink: modelData.current ? Theme.t.accent : Theme.t.icon }
                        Label { x: 36; y: 6; width: parent.width - 120; elide: Text.ElideRight; text: modelData.name; font.family: win.mono; font.weight: Font.DemiBold }
                        Label { x: 36; y: 25; width: parent.width - 120; elide: Text.ElideRight; font.pixelSize: 11; secondary: true
                            text: (modelData.current ? "You're on it" : "Switch to it") + (modelData.when ? " · " + modelData.when : "") + (modelData.subject ? " · " + modelData.subject : "") }
                        Seg { visible: !modelData.current; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } icon: "trash"; tip: "Delete it (only if it's merged)"
                            onClicked: { var name = modelData.name
                                win.sure({ title: "Delete the branch “" + name + "”?", text: "Only a branch whose work is in another one can go, so nothing is lost; its name is.", button: "Delete", danger: true,
                                           act: function () { return Backend.deleteBranch(name) } }) } } } }
                Label { id: sureLine; objectName: "sureLine"; visible: ["dirty", "clash", "trash", "discard", "sure"].indexOf(card.kind) >= 0; x: 24; y: 52; width: parent.width - 48; wrapMode: Text.WrapAtWordBoundaryOrAnywhere; secondary: true
                    maximumLineCount: 18; elide: Text.ElideRight
                    text: card.kind === "sure" ? (win.sheet.text || "") : card.kind === "dirty" ? "If you don't save, your changes are lost." : card.kind === "clash" ? "Something else changed it since you opened it. Keep yours (overwrite) or take what's on disk?"
                        : card.kind === "trash" ? "You can put it back from the Trash in Files." : "The file goes back to how it was at the last commit. What it held is kept in its earlier versions (File History)." }
                TextBox { id: nameBox; objectName: "nameBox"; visible: ["new", "rename", "run", "renamesym", "debugprog", "fnbreak", "aiask", "unreal", "theme", "remote", "space"].indexOf(card.kind) >= 0; x: 24; y: 58; width: parent.width - 48; mono: card.kind === "run" || card.kind === "renamesym" || card.kind === "debugprog" || card.kind === "fnbreak" || card.kind === "unreal" || card.kind === "remote"
                    placeholder: card.kind === "remote" ? "astrid@build-box:/srv/game" : card.kind === "theme" ? "for example: /home/you/Downloads/monokai-color-theme.json" : card.kind === "unreal" ? "for example: /home/you/UnrealEngine" : card.kind === "run" ? "for example: python3 -m aurora" : card.kind === "renamesym" ? "new name" : card.kind === "debugprog" ? "build/myprogram" : card.kind === "fnbreak" ? "for example: Player::take_damage, or _on_hit" : card.kind === "aiask" ? (win.sheet && win.sheet.mode === "write" ? "for example: a function that reads a CSV file into a list of dicts" : "for example: add error handling") : card.kind === "new" ? (win.sheet && win.sheet.dir ? "folder name" : "name.py, or folder/name.py") : ""
                    onAccepted: sheetOk.clicked() }
                Label { visible: card.kind === "aiask"; x: 24; y: 100; width: parent.width - 48; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                    text: (win.sheet && win.sheet.mode === "write" ? "Written in " + (win.tab && win.tab.lang ? win.tab.lang : "this file's language") + ", at the cursor"
                           : "On what's selected, or the whole file") + ". Sunna AI shows it first; nothing changes until you say so." }
                Label { visible: card.kind === "run" || card.kind === "debugprog" || card.kind === "fnbreak" || card.kind === "renamesym" || card.kind === "unreal" || card.kind === "theme" || card.kind === "remote" || card.kind === "space"; x: 24; y: 100; width: parent.width - 48; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                    text: card.kind === "space" ? "Where to write the .code-workspace file. It is VS Code's own format: opening it there, or here, opens these folders together."
                        : card.kind === "fnbreak" ? "The program stops as soon as a function by this name starts, wherever it's called from (where the debugger can: GDB, LLDB, debugpy, netcoredbg)."
                        : card.kind === "remote" ? "Who, which computer, and the folder there (over SSH; the other computer needs nothing installed). Its files open here as if they were on this one; Run and Build happen there. If ssh needs a password, it asks in the terminal: Forge never sees it." : card.kind === "theme" ? "A VS Code colour theme is a .json file (inside a theme extension, in its themes folder). Forge takes its editor and syntax colours; the rest of the window keeps the system's look." : card.kind === "unreal" ? "The folder that holds Engine/ and Setup.sh: the one Epic's download unpacks to, or your clone of its source after Setup.sh and make. Forge remembers it for every project." : card.kind === "run" ? "Kept in the project as .huginn-run, so it travels with it." : card.kind === "debugprog" ? "The program you built, with debugging information (gcc -g, cargo build). Kept in the project as .huginn-debug."
                        : "Every place it's used changes, in every file (the language helper finds them). Open files change but aren't saved." }
                // the folder picker
                Item { visible: card.kind === "open"; x: 16; y: 54; width: parent.width - 32; height: parent.height - 120
                    Row { id: crumbs; x: 8; spacing: 6; height: 30
                        Seg { icon: "up"; tip: "Up a folder"; onClicked: { var p = win.browseAt.replace(/\/[^\/]+\/?$/, ""); win.browseAt = p || "/" } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: win.browseAt.replace(Backend.home, "~"); width: card.width - 120; elide: Text.ElideLeft; font.family: win.mono; font.pixelSize: 12 } }
                    ListView { id: folders; y: 36; width: parent.width; height: parent.height - 36; clip: true; boundsBehavior: Flickable.StopAtBounds
                        model: card.kind === "open" ? (Backend.recent.length && win.browseAt === Backend.home ? Backend.recent.map(function (r) { return { name: r.name, path: r.path, git: false, recent: r.where } }).concat(Backend.browse(win.browseAt)) : Backend.browse(win.browseAt)) : []
                        delegate: Pressable { required property var modelData; width: folders.width; height: 38; radius: 9; color: hovered ? Theme.t.hover : "transparent"
                            onClicked: win.browseAt = modelData.path
                            onDoubleClicked: { var p = modelData.path; var be = Backend; win.sheet = null; be.openFolder(p) }
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: modelData.recent ? "history" : "folder"; size: 15; ink: modelData.recent ? Theme.t.accent : Theme.t.icon }
                            Label { x: 36; width: parent.width - 180; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.name }
                            Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } font.pixelSize: 11; secondary: true
                                text: modelData.recent ? "recent · " + modelData.recent : modelData.git ? "Git" : "" } } } }
                // a diff
                Row { objectName: "diffWords"; visible: card.kind === "diff" && !!win.sheet.scene && win.sheet.scene.length > 0; anchors { right: parent.right; rightMargin: 20; top: parent.top; topMargin: 16 } spacing: 2
                    Seg { objectName: "inWords"; text: "In words"; on: !!win.sheet && win.sheet.words !== false; onClicked: { var s = Object.assign({}, win.sheet); s.words = true; win.sheet = s } }
                    Seg { objectName: "asText"; text: "As text"; on: !!win.sheet && win.sheet.words === false; onClicked: { var s = Object.assign({}, win.sheet); s.words = false; win.sheet = s } } }
                // a scene's changes in words: Node › property: before → after, nodes and connections added and gone
                ListView { id: sceneList; objectName: "sceneList"; visible: card.kind === "diff" && !!win.sheet.scene && win.sheet.scene.length > 0 && win.sheet.words !== false
                    x: 16; y: 60; width: parent.width - 32; height: parent.height - 124; clip: true; boundsBehavior: Flickable.StopAtBounds; spacing: 2
                    model: visible ? win.sheet.scene : []
                    section.property: "where"
                    section.delegate: Label { required property string section; width: sceneList.width; topPadding: 10; text: section; font.pixelSize: 12; font.weight: Font.Bold; elide: Text.ElideRight }
                    delegate: Row { required property var modelData; width: sceneList.width; spacing: 8; height: Math.max(24, swText.height + 6)
                        Rectangle { width: 18; height: 18; radius: 9; anchors.verticalCenter: parent.verticalCenter
                            color: /\+$/.test(modelData.kind) ? Qt.rgba(0.25, 0.73, 0.31, 0.3) : /-$/.test(modelData.kind) ? Qt.rgba(0.97, 0.32, 0.29, 0.3) : modelData.kind === "file" ? "transparent" : Qt.alpha(Theme.t.accent, 0.25)
                            Label { anchors.centerIn: parent; font.pixelSize: 11; font.weight: Font.Bold; text: /\+$/.test(parent.parent.modelData.kind) ? "+" : /-$/.test(parent.parent.modelData.kind) ? "−" : parent.parent.modelData.kind === "move" ? "→" : parent.parent.modelData.kind === "file" ? "" : "~" } }
                        Text { id: swText; width: parent.width - 30; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.WordWrap; text: modelData.text; color: Theme.t.text
                            font.pixelSize: modelData.kind === "file" ? 13 : 12; font.family: modelData.kind === "prop" ? win.mono : Theme.t.font; font.weight: modelData.kind === "file" ? Font.Bold : Font.Normal; textFormat: Text.PlainText } } }
                ListView { id: diffList; visible: card.kind === "diff" && !sceneList.visible; x: 12; y: 56; width: parent.width - 24; height: parent.height - 120; clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: card.kind === "diff" ? win.sheet.rows : []
                    header: Column { visible: !!(win.sheet && win.sheet.commit && win.sheet.commit.sha); width: diffList.width; spacing: 2; bottomPadding: visible ? 10 : 0
                        height: visible ? implicitHeight : 0
                        Label { width: parent.width; wrapMode: Text.WordWrap; text: win.sheet && win.sheet.commit ? win.sheet.commit.message || "" : ""; font.pixelSize: 13; font.weight: Font.DemiBold }
                        Label { text: win.sheet && win.sheet.commit ? (win.sheet.commit.sha || "").substring(0, 10) + "  ·  " + win.sheet.commit.author + "  ·  " + win.sheet.commit.when + "  ·  " + ((win.sheet.commit.files || []).length === 1 ? "1 file" : (win.sheet.commit.files || []).length + " files") : ""
                            font.pixelSize: 11; secondary: true; font.family: win.mono } }
                    delegate: Rectangle { required property var modelData; width: diffList.width; height: modelData.kind === "hunk" ? 30 : modelData.kind === "file" ? 32 : 20
                        color: modelData.kind === "add" ? Qt.rgba(0.25, 0.73, 0.31, 0.16) : modelData.kind === "del" ? Qt.rgba(0.97, 0.32, 0.29, 0.16) : modelData.kind === "hunk" ? Theme.t.hover : modelData.kind === "file" ? Qt.alpha(Theme.t.accent, 0.14) : "transparent"
                        Text { x: 6; width: 34; horizontalAlignment: Text.AlignRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.old; color: win.gutterInk; font.family: win.mono; font.pixelSize: 11 }
                        Text { x: 44; width: 34; horizontalAlignment: Text.AlignRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.new; color: win.gutterInk; font.family: win.mono; font.pixelSize: 11 }
                        Text { x: modelData.kind === "file" ? 10 : 86; anchors.verticalCenter: parent.verticalCenter; text: (modelData.kind === "add" ? "+ " : modelData.kind === "del" ? "− " : modelData.kind === "hunk" || modelData.kind === "file" ? "" : "  ") + modelData.text
                            color: modelData.kind === "hunk" ? Theme.t.text_secondary : Theme.t.text; font.family: win.mono; font.pixelSize: 12; font.weight: modelData.kind === "file" ? Font.Bold : Font.Normal; textFormat: Text.PlainText } } }
                Label { visible: card.kind === "diff" && diffList.count === 0 && !sceneList.visible; anchors.centerIn: parent; secondary: true; text: "No differences" }
                // ---- a scene in a merge conflict: what came in by itself, and each real clash, ours or theirs
                Column { objectName: "settleSheet"; visible: card.kind === "settle"; x: 24; y: 58; width: parent.width - 48; spacing: 8
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12
                        text: !win.sheet || win.sheet.why ? (win.sheet ? win.sheet.why : "") : (win.sheet.auto + (win.sheet.auto === 1 ? " change" : " changes") + " from both sides came in by themselves. "
                              + ((win.sheet.conflicts || []).length ? (win.sheet.conflicts.length === 1 ? "One thing" : win.sheet.conflicts.length + " things") + " both sides changed differently: choose which to keep." : "Nothing clashes.")) } }
                ListView { id: settleList; objectName: "settleList"; visible: card.kind === "settle"; x: 24; y: 104; width: parent.width - 48; height: parent.height - 104 - 70; clip: true; spacing: 6; boundsBehavior: Flickable.StopAtBounds
                    model: card.kind === "settle" ? (win.sheet.conflicts || []) : []
                    delegate: Rectangle { id: cfRow; required property var modelData; required property int index; width: settleList.width; height: cfCol.height + 16; radius: 10; color: Theme.t.hover
                        Column { id: cfCol; x: 12; y: 8; width: parent.width - 24; spacing: 4
                            Label { width: parent.width; elide: Text.ElideRight; font.weight: Font.DemiBold; font.pixelSize: 12; text: cfRow.modelData.where + "  ·  " + cfRow.modelData.key }
                            Label { visible: cfRow.modelData.base !== ""; width: parent.width; elide: Text.ElideRight; font.pixelSize: 11; secondary: true; font.family: win.mono; text: "was " + cfRow.modelData.base }
                            SetChoice { name: cfRow.modelData.where + " " + cfRow.modelData.key; each: Math.floor((cfCol.width - 8) / 2); value: (win.sheet.picks || {})[cfRow.modelData.id] || "ours"
                                options: [["ours", "Ours: " + cfRow.modelData.ours], ["theirs", "Theirs: " + cfRow.modelData.theirs]]
                                onPicked: function (val) { var s = Object.assign({}, win.sheet), p = Object.assign({}, s.picks || {}); p[cfRow.modelData.id] = val; s.picks = p; win.sheet = s } } } } }
                // ---- Move To…: the project's folders
                ListView { id: moveList; objectName: "moveList"; visible: card.kind === "move"; x: 16; y: 58; width: parent.width - 32; height: parent.height - 58 - 70; clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: card.kind === "move" ? win.sheet.targets : []
                    delegate: Pressable { required property var modelData; width: moveList.width; height: 30; radius: 8; color: hovered ? Theme.t.hover : "transparent"; name: "Move into " + modelData.rel
                        onClicked: { var src = win.sheet.path; win.sheet = null; var why = Backend.moveTo(src, modelData.path); if (why) toast.say(why, true) }
                        Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "folder"; size: 13 }
                        Label { x: 32; width: parent.width - 40; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideLeft; text: modelData.rel; font.pixelSize: 12 } } }
                // ---- Steam Decks: the ones paired, and pairing one
                Flickable { id: deckSheet; objectName: "deckSheet"; visible: card.kind === "deck"; x: 24; y: 56; width: parent.width - 48; height: parent.height - 56 - 66
                    clip: true; contentHeight: deckCol.height; boundsBehavior: Flickable.StopAtBounds
                    readonly property var pairing: Backend.decks.pairing
                    Column { id: deckCol; width: parent.width; spacing: 10
                        Repeater { model: card.kind === "deck" ? Backend.decks.decks : []
                            Rectangle { id: dRow; required property var modelData; width: deckCol.width; height: dCol.height + 20; radius: 10; color: Theme.t.hover
                                Rectangle { x: 12; y: 15; width: 9; height: 9; radius: 4.5
                                    color: dRow.modelData.state === "ok" && dRow.modelData.mode === "desktop" ? Theme.t.success : dRow.modelData.state === "ok" || dRow.modelData.state === "checking" ? Theme.t.caution
                                           : dRow.modelData.state === "off" ? win.delInk : Theme.t.islandLine }
                                Column { id: dCol; x: 30; y: 10; width: parent.width - 30 - 120; spacing: 2
                                    Label { width: parent.width; elide: Text.ElideRight; font.weight: Font.DemiBold; text: dRow.modelData.name + (dRow.modelData.default ? "  ·  runs go to this one" : "") }
                                    Label { width: parent.width; elide: Text.ElideRight; font.pixelSize: 11; secondary: true
                                        text: (dRow.modelData.what ? dRow.modelData.what + "  ·  " : "") + dRow.modelData.user + "@" + dRow.modelData.host + (dRow.modelData.port !== 22 ? ":" + dRow.modelData.port : "")
                                              + (dRow.modelData.own ? "  ·  your SSH settings" : "") }
                                    Label { visible: dRow.modelData.text !== ""; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; text: dRow.modelData.text
                                        color: dRow.modelData.state === "off" ? win.delInk : Theme.t.text } }
                                Row { anchors { right: parent.right; rightMargin: 8; top: parent.top; topMargin: 8 } spacing: 2
                                    Seg { visible: !dRow.modelData.default; icon: "star"; tip: "Send runs to " + dRow.modelData.name; onClicked: Backend.decks.makeDefault(dRow.modelData.name) }
                                    Seg { icon: "refresh"; tip: "Check it again"; onClicked: Backend.decks.check(dRow.modelData.name) }
                                    Seg { icon: "trash"; tip: "Forget " + dRow.modelData.name; onClicked: { var nm = dRow.modelData.name; win.sure({ title: "Forget “" + nm + "”?", text: "Forge stops sending games to it. Its key stays let in on the Deck until you take it out there (~/.ssh/authorized_keys).", button: "Forget It", danger: true, act: function () { Backend.decks.forget(nm); return "" } }) } } } } }
                        Rectangle { objectName: "deckPairing"; visible: !!deckSheet.pairing.host; width: deckCol.width; height: pairText.height + 24; radius: 10
                            color: Qt.alpha(Theme.t.accent, 0.12)
                            Label { id: pairText; x: 14; y: 12; width: parent.width - 120; wrapMode: Text.WordWrap; font.pixelSize: 12
                                text: (deckSheet.pairing.text || "") + (deckSheet.pairing.seconds > 3 ? "  (" + deckSheet.pairing.seconds + " s)" : "") }
                            Btn { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: "Cancel"; onClicked: Backend.decks.cancelPairing() } }
                        Label { visible: !deckSheet.pairing.host; topPadding: 6; text: Backend.decks.decks.length ? "PAIR ANOTHER" : "PAIR A STEAM DECK"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                        Label { visible: !deckSheet.pairing.host; width: deckCol.width; wrapMode: Text.WordWrap; font.pixelSize: 12; lineHeight: 1.15
                            text: "Forge sends the game to a Steam Deck on your network and runs it on the Deck's screen. Its stutters, errors and crashes come back here, and saved scripts reach it as they do here.\n\n"
                                  + "1.  On the Deck: Steam button › Power › Switch to Desktop.\n2.  Open Konsole there and type the two commands below (the first gives the deck user a password, if it has none yet).\n"
                                  + "3.  Here: the Deck's address, then Pair. Type that same password in the terminal when it asks; Forge never sees it." }
                        Rectangle { visible: !deckSheet.pairing.host && !deckOwn.on; width: deckCol.width; height: 58; radius: 8; color: Theme.t.capsule
                            Text { x: 12; y: 10; color: Theme.t.text; font.family: win.mono; font.pixelSize: 12; text: "passwd\nsudo systemctl enable --now sshd"; textFormat: Text.PlainText }
                            Seg { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } icon: "copy"; tip: "Copy the commands"
                                onClicked: { Backend.copyText("passwd\nsudo systemctl enable --now sshd\n"); toast.say("Copied", false) } } }
                        Row { visible: !deckSheet.pairing.host; spacing: 8
                            Field { id: deckHost; objectName: "deckHost"; width: deckCol.width - 130 - 8; icon: "globe"; placeholder: "steamdeck.local, or its IP address"; text: "steamdeck.local"
                                onAccepted: deckPair.clicked() }
                            Field { id: deckUser; objectName: "deckUser"; width: 130; icon: "user"; placeholder: "user"; text: "deck"; onAccepted: deckPair.clicked() } }
                        Row { visible: !deckSheet.pairing.host; spacing: 12; width: deckCol.width
                            Toggle { id: deckOwn; objectName: "deckOwn"; name: "I already reach it over SSH (my own settings)"; on: false; onToggled: function (v) { on = v } }
                            Label { anchors.verticalCenter: parent.verticalCenter; width: parent.width - deckOwn.width - 140; elide: Text.ElideRight; font.pixelSize: 12; text: "I already reach it over SSH" }
                            Btn { id: deckPair; objectName: "deckPair"; primary: true; text: "Pair"; enabled: deckHost.text.trim() !== ""
                                onClicked: { var h = deckHost.text.trim(), port = 22, m = /^(.*):(\d+)$/.exec(h); if (m && h.indexOf("]") < 0 && h.split(":").length === 2) { h = m[1]; port = parseInt(m[2]) }
                                             Backend.decks.pair(h, deckUser.text.trim() || "deck", port, deckOwn.on) } } }
                        Label { visible: !deckSheet.pairing.host; width: deckCol.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                            text: "Any Linux computer with SSH can be paired the same way: a SteamOS test machine, or a second PC." } } }
                Row { anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 18 } spacing: 8
                    Btn { visible: card.kind === "dirty"; text: "Don't Save"; onClicked: { var t = win.sheet.tab; win.sheet = null; Backend.close(t, true) } }
                    Btn { visible: card.kind === "new" && !(win.sheet && win.sheet.dir); text: "In a Language…"; onClicked: win.ask("langs", { mode: "new" }) }
                    Btn { objectName: "settleBtn"; visible: card.kind === "settle" && !win.sheet.why; primary: true; text: "Write the Merged Scene"
                        onClicked: { var s = win.sheet; win.sheet = null; var said = Backend.scenes.settle(s.rel, s.picks || {}); toast.say(said, !/^Settled/.test(said)) } }
                    Btn { text: card.kind === "sure" && win.sheet.cancel ? win.sheet.cancel : card.kind === "deck" || card.kind === "locks" || card.kind === "replaced" || card.kind === "diff" || card.kind === "branches" || card.kind === "settings" || card.kind === "keys" || card.kind === "history" || card.kind === "extensions" || card.kind === "langs" && win.sheet.mode !== "new" ? "Done" : "Cancel"; onClicked: { if (card.kind === "sure") win.unsure(false, !!win.sheet.languageTrust); else win.sheet = null } }
                    Btn { objectName: "leaveItBtn"; visible: card.kind === "diff" && win.sheet.proposal !== undefined && (Backend.project.proposals[win.sheet.proposal] || {}).state === "waiting"
                        text: "Leave It"; onClicked: { var k = win.sheet.proposal; win.sheet = null; Backend.project.discard(k) } }
                    Btn { objectName: "putInBtn"; visible: card.kind === "diff" && win.sheet.proposal !== undefined && (Backend.project.proposals[win.sheet.proposal] || {}).state === "waiting"; primary: true
                        text: "Put In"; onClicked: { var k = win.sheet.proposal; win.sheet = null; var why = Backend.project.apply(k); if (why) toast.say(why, true); else toast.say("Put in as an unsaved change: Undo takes it back.", false) } }
                    Btn { visible: card.kind === "diff" && !!win.sheet.restore; text: "Go Back to This Version"; onClicked: { var r = win.sheet.restore; win.sheet = null; if (Backend.historyRestore(r.tab, r.id)) toast.say("That version is in the editor. Save to keep it; undo brings back what was here.", false) } }
                    Btn { visible: card.kind === "diff" && !win.sheet.staged && !!win.sheet.canStage; text: "Stage"; onClicked: { Backend.stage(win.sheet.rel); win.sheet = null } }
                    Btn { visible: card.kind === "clash"; text: "Take Theirs"; onClicked: { var t = win.sheet.tab; win.sheet = null; Backend.reload(t) } }
                    Btn { id: sheetOk; visible: card.kind !== "locks" && card.kind !== "replaced" && card.kind !== "diff" && card.kind !== "langs" && card.kind !== "branches" && card.kind !== "settings" && card.kind !== "keys" && card.kind !== "history" && card.kind !== "attach" && card.kind !== "extensions" && card.kind !== "settle" && card.kind !== "move" && card.kind !== "deck" && !(card.kind === "container" && Backend.container.problem); primary: card.kind !== "trash" && card.kind !== "discard" && !(card.kind === "sure" && win.sheet.danger); danger: card.kind === "trash" || card.kind === "discard" || (card.kind === "sure" && !!win.sheet.danger)
                        text: ({ "reconcile": "Open Them in Perforce", "lfs": win.sheet && win.sheet.on ? "Track These" : "Set Up Git LFS", "open": win.sheet && win.sheet.add ? "Add This Folder" : "Open This Folder", "space": "Write It", "dirty": "Save", "clash": "Keep Mine", "new": "Make", "rename": "Rename", "trash": "Move to Trash", "run": "Use It", "discard": "Throw Away", "sure": win.sheet && win.sheet.button ? win.sheet.button : "OK", "renamesym": "Rename", "debugprog": "Debug", "fnbreak": "Add It", "aiask": "Ask", "unreal": "Use This Folder", "theme": "Use This Theme", "remote": "Connect", "container": "Start It" })[card.kind] || "OK"
                        onClicked: {
                            var s = win.sheet, why = ""
                            if (s.kind === "sure") { win.unsure(true); var no = s.act ? s.act() : ""; if (no) toast.say(no, true); return }
                            if (s.kind === "open" && s.add) { var why = Backend.addFolder(win.browseAt); if (why) { toast.say(why, true); return } win.sheet = null; return }
                            if (s.kind === "space") { var bad = Backend.saveWorkspace(nameBox.text); if (bad) { toast.say(bad, true); return } win.sheet = null; toast.say("The workspace was written to " + Backend.workspaceFile + ".", false); return }
                            if (s.kind === "open") { win.sheet = null; Backend.openFolder(win.browseAt); return }
                            if (s.kind === "reconcile") { win.sheet = null; if (s.rows.length) Backend.p4Reconcile(true); return }
                            if (s.kind === "lfs") { var no = Backend.setUpLfs(s.rows.filter(function (r) { return r.on })); if (no) { toast.say(no, true); return } win.sheet = null; return }
                            if (s.kind === "dirty") { if (Backend.save(s.tab, false) === "") { win.sheet = null; Backend.close(s.tab, true) } return }
                            if (s.kind === "clash") { win.sheet = null; Backend.save(s.tab, true); return }
                            if (s.kind === "new") why = Backend.create(s.folder, nameBox.text, s.dir)
                            else if (s.kind === "rename") why = Backend.rename(s.path, nameBox.text)
                            else if (s.kind === "trash") why = Backend.remove(s.path)
                            else if (s.kind === "discard") why = s.p4 ? Backend.p4Do("revert", s.rel) : Backend.discard(s.rel)
                            else if (s.kind === "run") { Backend.setRun(nameBox.text); win.sheet = null; return }
                            else if (s.kind === "renamesym") { win.sheet = null; Backend.renameSymbol(s.tab, s.line, s.col, nameBox.text); return }
                            else if (s.kind === "remote") { var bad = Backend.remoteConnect(nameBox.text); if (bad) { toast.say(bad, true); return } win.sheet = null; win.bottom = "terminal"; win.term = true; return }
                            else if (s.kind === "theme") { var no = Backend.importTheme(nameBox.text); if (no) { toast.say(no, true); return } win.sheet = null; return }
                            else if (s.kind === "unreal") { var why = Backend.build.setUnreal(nameBox.text); if (why) { toast.say(why, true); return } win.sheet = null; win.showBuild(); return }
                            else if (s.kind === "container") { var no = Backend.containerOpen(); if (no) { toast.say(no, true); return } win.sheet = null; win.bottom = "terminal"; win.term = true; return }
                            else if (s.kind === "debugprog") { win.sheet = null; win.bottom = "debug"; win.term = true; Backend.startDebug(nameBox.text); return }
                            else if (s.kind === "fnbreak") { win.sheet = null; win.dbg.addFunction(nameBox.text); Backend.keepDebug(); win.bottom = "debug"; win.term = true; return }
                            else if (s.kind === "aiask") { var said = nameBox.text.trim(); if (!said) return; win.sheet = null; win.aiCode(s.mode, said); return }
                            if (why) toast.say(why, true); else win.sheet = null } } } } }
    ]
    onSheetChanged: if (sheet && ["new", "rename", "run", "renamesym", "debugprog", "fnbreak", "aiask", "unreal", "theme", "remote"].indexOf(sheet.kind) >= 0) {
        nameBox.text = sheet.kind === "rename" || sheet.kind === "renamesym" ? sheet.name : sheet.kind === "run" || sheet.kind === "debugprog" || sheet.kind === "unreal" || sheet.kind === "theme" || sheet.kind === "remote" || sheet.kind === "space" ? (sheet.now || "") : ""; nameBox.focusIn(); nameBox.input.selectAll() }

    // ================================================================ the rail, and the panel it opens
    // The rail stays when the panel is put away (Ctrl+B, or a click on the tool that's showing); zen hides both.
    Rectangle { id: railBox; objectName: "rail"; visible: !win.zen; z: 3; x: 12; y: 64; width: 48; height: parent.height - y - win.foot; radius: 16
        color: win.glass; border.width: 1; border.color: win.glassLine
        Grid { id: panes; columns: 1; x: 6; y: 6; spacing: 4
            Repeater { model: [["files", "folder", "Files (Ctrl+Shift+E)"], ["search", "search", "Search (Ctrl+Shift+F)"], ["git", "route", "Changes (Ctrl+Shift+G)"], ["problems", "info", "Problems (Ctrl+Shift+M)"], ["tests", "check", "Tests (Ctrl+Shift+T)"], ["outline", "list", "Outline"], ["game", "gauge", "The Running Game"], ["bugs", "bug", "Bug Reports"], ["ai", "sparkle", "Sunna AI: Ask About the Project (Ctrl+Alt+I)"]]
                Seg { required property var modelData; objectName: "rail-" + modelData[0]; width: 36; height: 36; radius: 12; tipRight: true; visible: modelData[0] === "ai" ? win.aiOn : modelData[0] === "game" ? !!Backend.game.state.on : modelData[0] === "bugs" ? (!!Backend.game.state.on || Backend.bugs.reports.length > 0) : true
                    icon: modelData[1]; tip: modelData[2]; on: win.side && win.panel === modelData[0]
                    onClicked: if (on) win.side = false; else win.showPanel(modelData[0])
                    Rectangle { visible: (modelData[0] === "git" && Backend.changes.length > 0) || (modelData[0] === "problems" && (Backend.problems.length > 0 || Backend.scenes.broken.length > 0))
                                         || (modelData[0] === "tests" && Backend.tests.some(function (t) { return t.status === "failed" })) || (modelData[0] === "game" && !!Backend.game.state.running)
                        anchors { right: parent.right; top: parent.top; margins: 2 } width: 8; height: 8; radius: 4; color: modelData[0] === "git" ? win.modInk : modelData[0] === "game" ? win.addInk : win.delInk } } } } }
    Rectangle { id: sideBox; objectName: "sidePanel"; visible: win.side; x: railBox.x + railBox.width + 8; y: 64; width: win.sideW; height: parent.height - y - win.foot; radius: 16
        color: win.glass; border.width: 1; border.color: win.glassLine; clip: true

        // ---- files
        Item { visible: win.panel === "files"; x: 0; y: 12; width: parent.width; height: parent.height - 12
            Row { x: 14; width: parent.width - 28; height: 28; spacing: 4
                Label { width: parent.width - 96; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: (Backend.folders.length ? "Workspace · " + Backend.folders.length + " folders" : Backend.rootName || "No folder").toUpperCase(); font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                Seg { visible: !!Backend.root; icon: "plus"; tip: "New file"; onClicked: win.ask("new", { folder: Backend.root, dir: false }) }
                Seg { visible: !!Backend.root; icon: "folder"; tip: "New folder"; onClicked: win.ask("new", { folder: Backend.root, dir: true }) } }
            // a right-click on the list's empty space, or on its heading, is the project folder's own menu
            function rootMenu(item, m) { if (!Backend.root) return; var p = item.mapToItem(win.contentItem, m.x, m.y)
                win.menuFor = { path: Backend.root, name: Backend.rootName, dir: true, root: true, x: p.x, y: p.y } }
            MouseArea { objectName: "explorerBack"; y: 0; width: parent.width; height: parent.height; acceptedButtons: Qt.RightButton; onClicked: function (m) { parent.rootMenu(this, m) } }
            ListView { id: explorer; objectName: "explorer"; y: 32; width: parent.width; height: parent.height - 32; clip: true; model: Backend.tree; boundsBehavior: Flickable.StopAtBounds; reuseItems: true
                delegate: Pressable { id: row; required property var modelData; width: explorer.width - 12; x: 6; height: 26; radius: 7
                    readonly property bool on: !!win.tab && win.tab.path === modelData.path
                    color: on ? Qt.alpha(Theme.t.accent, 0.2) : hovered ? Theme.t.hover : "transparent"
                    onClicked: modelData.dir ? Backend.toggle(modelData.path) : Backend.openFile(modelData.path)
                    objectName: "explorerRow"
                    onMenuAsked: { var p = row.mapToItem(win.contentItem, 24, row.height); win.menuFor = { path: row.modelData.path, name: row.modelData.name, dir: row.modelData.dir, root: row.isTop, space: row.isTop, x: p.x, y: p.y, keys: true } }
                    readonly property bool isTop: !!modelData.root                 // a workspace folder's heading
                    MouseArea { anchors.fill: parent; acceptedButtons: Qt.RightButton
                        onClicked: function (m) { var p = row.mapToItem(win.contentItem, m.x, m.y); win.menuFor = { path: row.modelData.path, name: row.modelData.name, dir: row.modelData.dir, root: row.isTop, space: row.isTop, x: p.x, y: p.y } } }
                    Rectangle { visible: row.isTop && !!row.modelData.active; anchors { right: parent.right; rightMargin: 9; verticalCenter: parent.verticalCenter } width: 7; height: 7; radius: 4; color: Theme.t.accent }
                    Text { x: 8 + row.modelData.depth * 14; width: 12; anchors.verticalCenter: parent.verticalCenter; text: row.modelData.dir ? (row.modelData.open ? "▾" : "▸") : ""; color: Theme.t.text_secondary; font.pixelSize: 11 }
                    Rectangle { visible: !row.modelData.dir; x: 11 + row.modelData.depth * 14; anchors.verticalCenter: parent.verticalCenter; width: 7; height: 7; radius: 2; color: win.langInk(row.modelData.lang) }
                    Label { x: 24 + row.modelData.depth * 14; width: parent.width - x - 24; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: row.isTop ? row.modelData.name.toUpperCase() : row.modelData.name
                        font.pixelSize: row.isTop ? 11 : 12; font.weight: row.isTop ? Font.Bold : Font.Normal; font.letterSpacing: row.isTop ? 0.8 : 0
                        opacity: row.modelData.dim ? 0.55 : 1; color: row.modelData.git && row.modelData.git !== "inside" ? win.gitInk(row.modelData.git) : Theme.t.text }
                    Label { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } text: win.gitLetter(row.modelData.git); font.pixelSize: 11; font.weight: Font.Bold; color: win.gitInk(row.modelData.git) } }
                Column { visible: !Backend.root; anchors.centerIn: parent; spacing: 10; width: parent.width - 40
                    Label { width: parent.width; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true; text: "Open a folder to see its files here." }
                    Btn { anchors.horizontalCenter: parent.horizontalCenter; primary: true; text: "Open Folder…"; onClicked: { win.browseAt = Backend.home; win.ask("open") } } } } }

        // ---- search
        Item { visible: win.panel === "search"; x: 12; y: 12; width: parent.width - 24; height: parent.height - 12
            Column { id: sCol; visible: !hierView.visible; width: parent.width; spacing: 8
                TextBox { id: searchBox; objectName: "searchBox"; width: parent.width; placeholder: "Search the project"; onAccepted: win.runSearch(); onEdited: searchTimer.restart() }
                Row { spacing: 4
                    Seg { id: sCase; text: "Aa"; tip: "Match case"; property bool on2: false; on: on2; onClicked: { on2 = !on2; win.runSearch() } }
                    Seg { id: sWord; text: "W"; tip: "Whole words"; property bool on2: false; on: on2; onClicked: { on2 = !on2; win.runSearch() } }
                    Seg { id: sRe; text: ".*"; tip: "Pattern (regular expression)"; property bool on2: false; on: on2; onClicked: { on2 = !on2; win.runSearch() } }
                    Seg { id: sOpen; objectName: "searchOpenOnly"; icon: "doc"; tip: "Only the open files (unsaved changes and all)"; property bool on2: false; on: on2; onClicked: { on2 = !on2; win.runSearch() } }
                    Seg { id: sMore; objectName: "searchMore"; text: "…"; tip: "Files to include and to exclude"; property bool on2: false; on: on2 || sInclude.text !== "" || sExclude.text !== ""; onClicked: on2 = !on2 } }
                TextBox { id: sInclude; objectName: "searchInclude"; visible: sMore.on2; width: parent.width; mono: true; placeholder: "files to include: levels, *.gd, ./src/**/*.cs"; onAccepted: win.runSearch(); onEdited: searchTimer.restart() }
                TextBox { id: sExclude; objectName: "searchExclude"; visible: sMore.on2; width: parent.width; mono: true; placeholder: "files to exclude: addons, *.import"; onAccepted: win.runSearch(); onEdited: searchTimer.restart() }
                Row { width: parent.width; spacing: 4
                    TextBox { id: sReplace; width: parent.width - sKeep.width - 4; placeholder: "Replace with (optional)" }
                    Seg { id: sKeep; objectName: "searchPreserve"; text: "AB"; tip: "Preserve case: Enemy → Boss, ENEMY → BOSS"; property bool on2: false; on: on2; anchors.verticalCenter: parent.verticalCenter
                          onClicked: on2 = !on2 } }
                Row { spacing: 8
                    Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; secondary: true
                        text: Backend.resultsTitle !== "" ? Backend.resultsTitle : Backend.searching ? "Searching…" : Backend.results.length === 1 ? "1 match" : Backend.results.length ? (Backend.results.length === 1 ? "1 match" : Backend.results.length + (Backend.results.length >= 2000 ? "+" : "") + " matches") : searchBox.text ? "No matches" : "" }
                    Btn { visible: Backend.results.length > 0 && sReplace.text !== "" && Backend.replacing.phase === "" && !Backend.searching; text: "Replace All"; objectName: "replaceAllBtn"
                        onClicked: {
                            Backend.setSearchScope(sInclude.text, sExclude.text, sOpen.on2, sKeep.on2)
                            win.replaceWith = sReplace.text
                            var no = Backend.replacePreview(searchBox.text, sReplace.text, sCase.on2, sRe.on2, sWord.on2)
                            if (no) toast.say(no, true) } } }
                Row { objectName: "replaceProgress"; visible: Backend.replacing.phase !== ""; width: parent.width; spacing: 8
                    Label { anchors.verticalCenter: parent.verticalCenter; width: parent.width - repStop.width - 8; elide: Text.ElideMiddle; font.pixelSize: 11
                        text: (Backend.replacing.phase === "looking" ? "Looking: " : "Replacing: ") + Backend.replacing.done + " of " + Backend.replacing.total + (Backend.replacing.name ? " · " + Backend.replacing.name : "") }
                    Btn { id: repStop; objectName: "replaceStopBtn"; text: "Cancel"; onClicked: Backend.replaceStop() } } }
            // call or type hierarchy: a tree, a level at a time (shown over the results; × goes back to them)
            Rectangle { id: hierView; objectName: "hierView"; visible: Backend.hierarchy.rows.length > 0; z: 4; anchors.fill: parent; color: "transparent"
                readonly property var h: Backend.hierarchy
                Column { id: hierHead; width: parent.width; spacing: 6
                    Row { width: parent.width; spacing: 6
                        Label { width: parent.width - 30; elide: Text.ElideRight; font.pixelSize: 12; font.weight: Font.DemiBold
                            text: ({ "in": "Calls to ", "out": "Calls from ", "super": "Types above ", "sub": "Types below " })[hierView.h.way] + "“" + hierView.h.title + "”" }
                        Text { text: "×"; font.pixelSize: 16; color: Theme.t.text_secondary; MouseArea { anchors.fill: parent; anchors.margins: -6; onClicked: Backend.closeHierarchy() } } }
                    Row { spacing: 2
                        Seg { objectName: "hierIn"; text: hierView.h.way === "in" || hierView.h.way === "out" ? "Callers" : "Subtypes"; on: hierView.h.way === "in" || hierView.h.way === "sub"
                            onClicked: if (!on) Backend.flipHierarchy() }
                        Seg { objectName: "hierOut"; text: hierView.h.way === "in" || hierView.h.way === "out" ? "Calls" : "Supertypes"; on: hierView.h.way === "out" || hierView.h.way === "super"
                            onClicked: if (!on) Backend.flipHierarchy() } } }
                ListView { id: hierList; objectName: "hierList"; y: hierHead.height + 8; width: parent.width; height: parent.height - y; clip: true; boundsBehavior: Flickable.StopAtBounds
                    model: hierView.h.rows
                    delegate: Pressable { id: hRow; required property var modelData; width: hierList.width; height: 34; radius: 6; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: Backend.openAt(modelData.path, modelData.line)
                        Text { x: hRow.modelData.depth * 14 + 2; width: 14; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.text_secondary; font.pixelSize: 11
                            text: hRow.modelData.none ? "" : hRow.modelData.open ? "▾" : "▸"
                            MouseArea { anchors.fill: parent; anchors.margins: -4; onClicked: Backend.expandHierarchy(hRow.modelData.key) } }
                        Column { x: hRow.modelData.depth * 14 + 18; width: parent.width - x - 4; anchors.verticalCenter: parent.verticalCenter
                            Text { width: parent.width; elide: Text.ElideRight; font.family: win.mono; font.pixelSize: 12; color: Theme.t.text; textFormat: Text.PlainText; text: hRow.modelData.name }
                            Text { width: parent.width; elide: Text.ElideLeft; font.pixelSize: 10; color: Theme.t.text_secondary; textFormat: Text.PlainText
                                text: hRow.modelData.rel + ":" + (hRow.modelData.line + 1) + (hRow.modelData.detail ? "   " + hRow.modelData.detail : "") } } }
                    footer: Label { visible: hierView.h.busy; width: hierList.width; secondary: true; font.pixelSize: 11; topPadding: 6; text: "Asking the language helper…" } } }
            ListView { id: hits; objectName: "hits"; visible: !hierView.visible; y: sCol.height + 10; width: parent.width; height: parent.height - y; clip: true; boundsBehavior: Flickable.StopAtBounds; reuseItems: true
                model: win.searchRows(Backend.results)
                delegate: Pressable { required property var modelData; width: hits.width; height: modelData.header ? 28 : 24; radius: 6; color: hovered && !modelData.header ? Theme.t.hover : "transparent"
                    onClicked: if (!modelData.header && modelData.line >= 0) Backend.openRel(modelData.path, modelData.line, modelData.col)
                    Label { visible: modelData.header; x: 2; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 30; elide: Text.ElideLeft; text: modelData.path; font.pixelSize: 11; font.weight: Font.Bold }
                    Label { visible: modelData.header; anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } text: modelData.count || ""; font.pixelSize: 10; secondary: true }
                    Text { visible: !modelData.header; x: 12; width: parent.width - 16; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; textFormat: Text.StyledText; font.family: win.mono; font.pixelSize: 11; color: Theme.t.text
                        text: { if (modelData.header) return ""; var t = modelData.text || "", c = modelData.col || 0, n = modelData.length || 0, s = Math.max(0, c - 24)
                            function esc(x) { return x.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;") }
                            return (s ? "…" : "") + esc(t.substring(s, c).replace(/^\s+/, "")) + "<b><font color='" + Theme.t.accent + "'>" + esc(t.substr(c, n)) + "</font></b>" + esc(t.substring(c + n, c + n + 80)) } } } } }

        // ---- changes (Git)
        Item { id: gitPanel; objectName: "gitPanel"; visible: win.panel === "git"; x: 12; y: 12; width: parent.width - 24; height: parent.height - 12
            // a workspace: every folder's Git at once (a click works in that folder: the rest of the panel is its)
            Column { id: repoList; objectName: "repoList"; visible: Backend.repos.length > 1; width: parent.width; spacing: 2
                Repeater { model: Backend.repos
                    Pressable { id: rp; objectName: "repoRow"; required property var modelData; width: repoList.width; height: 30; radius: 8
                        color: modelData.active ? Qt.alpha(Theme.t.accent, 0.16) : hovered ? Theme.t.hover : "transparent"
                        onClicked: if (!modelData.active) Backend.openFolder(modelData.path)
                        Glyph { x: 6; anchors.verticalCenter: parent.verticalCenter; name: rp.modelData.isGit ? "route" : "folder"; size: 13; ink: rp.modelData.active ? Theme.t.accent : Theme.t.icon }
                        Label { x: 26; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 26 - badge.width - 12; elide: Text.ElideRight; font.pixelSize: 12
                            font.weight: rp.modelData.active ? Font.DemiBold : Font.Normal
                            text: rp.modelData.name + (rp.modelData.isGit ? "  ·  " + (rp.modelData.branch || "no branch") : "  ·  not a repository") }
                        Rectangle { id: badge; visible: rp.modelData.count > 0; anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
                            width: Math.max(18, cnt.implicitWidth + 10); height: 18; radius: 9; color: Qt.alpha(win.modInk, 0.25)
                            Label { id: cnt; anchors.centerIn: parent; text: rp.modelData.count; font.pixelSize: 10 } } } }
                Rectangle { width: parent.width; height: 1; color: Theme.t.islandLine } }
            readonly property real repoTop: repoList.visible ? repoList.height + 8 : 0
            Column { visible: !Backend.isGit && Backend.vcs.kind !== "p4"; width: parent.width; spacing: 10; y: gitPanel.repoTop + 20
                Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; text: Backend.root ? "This folder isn't a Git repository yet." : "Open a folder first." }
                Label { objectName: "p4Hint"; visible: !!Backend.vcs.p4hint; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12
                    text: "It looks like a Perforce workspace. Install Perforce's p4 command (from perforce.com, “Helix Command-Line Client”) and Forge works with it here." }
                Btn { visible: !!Backend.root && !Backend.vcs.p4hint; text: "Make It a Repository"; onClicked: Backend.initRepo() } }
            // ---- Perforce: the workspace, what's checked out, submit, get latest, reconcile
            Column { id: p4Col; objectName: "p4Panel"; visible: Backend.vcs.kind === "p4"; y: gitPanel.repoTop; width: parent.width; spacing: 8
                Row { spacing: 6; height: 30
                    Glyph { name: "server"; size: 14; anchors.verticalCenter: parent.verticalCenter; ink: Theme.t.accent }
                    Label { anchors.verticalCenter: parent.verticalCenter; width: p4Col.width - 104; elide: Text.ElideRight; font.weight: Font.DemiBold
                        text: (Backend.vcs.p4.client || "") + (Backend.vcs.p4.stream ? "  ·  " + Backend.vcs.p4.stream : "") }
                    Seg { objectName: "p4Sync"; icon: "down"; tip: "Get Latest"; onClicked: Backend.p4Sync() }
                    Seg { objectName: "p4Reconcile"; icon: "refresh"; tip: "Find changes Perforce wasn't told about"; onClicked: win.ask("reconcile", { rows: Backend.p4Reconcile(false) }) } }
                Label { text: "Perforce · " + (Backend.vcs.p4.user || "") + " on " + (Backend.vcs.p4.server || ""); font.pixelSize: 10; secondary: true; width: parent.width; elide: Text.ElideRight }
                TextBox { id: p4Box; objectName: "p4Box"; width: parent.width; lines: 3; placeholder: "What changed? (the changelist's description)" }
                Row { spacing: 8
                    Btn { objectName: "p4Submit"; primary: true; text: "Submit"; enabled: Backend.vcs.p4files.length > 0
                        onClicked: { var why = Backend.p4Submit(p4Box.many, "default"); if (why) toast.say(why, true); else p4Box.many = "" } }
                    Label { visible: Backend.vcs.busy !== ""; anchors.verticalCenter: parent.verticalCenter; text: Backend.vcs.busy + "…"; secondary: true; font.pixelSize: 11 } }
                Label { text: Backend.vcs.p4why ? Backend.vcs.p4why : Backend.vcs.p4files.length ? Backend.vcs.p4files.length + " checked out" : "Nothing checked out. Changing a file checks it out."
                    font.pixelSize: 11; secondary: true; topPadding: 4; width: parent.width; wrapMode: Text.WordWrap } }
            ListView { id: p4List; objectName: "p4List"; visible: Backend.vcs.kind === "p4"; y: p4Col.y + p4Col.height + 8; width: parent.width; height: parent.height - y; clip: true
                model: Backend.vcs.p4files; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { id: pf; required property var modelData; width: p4List.width; height: 30; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                    onClicked: win.ask("diff", { rel: modelData.path, staged: false, rows: Backend.p4Diff(modelData.path), canStage: false })
                    onDoubleClicked: Backend.openRel(modelData.path, -1, 0)
                    readonly property string act: modelData.action.indexOf("add") >= 0 ? "added" : modelData.action.indexOf("delete") >= 0 ? "deleted" : modelData.action.indexOf("move") >= 0 ? "renamed" : "changed"
                    Text { x: 6; width: 14; anchors.verticalCenter: parent.verticalCenter; text: win.gitLetter(pf.act); color: win.gitInk(pf.act); font.weight: Font.Bold; font.pixelSize: 11 }
                    Label { x: 24; width: parent.width - 24 - (pf.hovered ? 84 : 26 + (pf.modelData.others.length ? 60 : 0)); elide: Text.ElideLeft; anchors.verticalCenter: parent.verticalCenter; text: pf.modelData.path; font.pixelSize: 12 }
                    Row { visible: !pf.hovered; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } spacing: 6
                        Label { visible: pf.modelData.others.length > 0; text: "also " + pf.modelData.others.map(function (o) { return o.split("@")[0] }).join(", "); font.pixelSize: 10; color: Theme.t.cautionText }
                        Label { visible: pf.modelData.change !== "default"; text: "#" + pf.modelData.change; font.pixelSize: 10; secondary: true }
                        Glyph { visible: pf.modelData.locked; name: "lock"; size: 11; ink: Theme.t.accent } }
                    Row { visible: pf.hovered; anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } spacing: 2
                        Seg { icon: pf.modelData.locked ? "unlock" : "lock"; tip: pf.modelData.locked ? "Unlock" : "Lock (nobody else can submit it)"
                            onClicked: { var why = Backend.p4Do(pf.modelData.locked ? "unlock" : "lock", pf.modelData.path); if (why) toast.say(why, true) } }
                        Seg { icon: "back"; tip: "Revert (throw away these changes)"; onClicked: win.ask("discard", { rel: pf.modelData.path, p4: true }) } } } }
            Row { id: gSwitch; visible: Backend.isGit; spacing: 2; height: 30; y: gitPanel.repoTop
                Seg { text: "Changes"; on: win.gitView === "changes"; onClicked: win.gitView = "changes" }
                Seg { objectName: "historyTab"; text: "History"; on: win.gitView === "history"; onClicked: { win.gitView = "history"; win.historyRows = Backend.history("") } } }
            // the history: commits with their graph; click one to see what it changed
            ListView { id: histList; objectName: "histList"; visible: Backend.isGit && win.gitView === "history"; y: gitPanel.repoTop + 38; width: parent.width; height: parent.height - y; clip: true
                model: win.historyRows; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { id: hc; required property var modelData; required property int index; width: histList.width; height: 44; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                    onClicked: win.showCommit(modelData.sha, modelData.subject)
                    readonly property real lw: 12
                    Canvas { id: graph; x: 4; width: Math.max(1, hc.modelData.width) * hc.lw + 6; height: parent.height
                        onPaint: { var c = getContext("2d"); c.reset(); var cols = ["#7C9CFF", "#3DDC84", "#F5B83D", "#FF6FAE", "#43D9B8", "#B57BFF"]
                            var m = hc.modelData, mid = height / 2
                            for (var k = 0; k < (m.down || []).length; k++) { var a = m.down[k][0], b = m.down[k][1]; c.strokeStyle = cols[a % cols.length]; c.lineWidth = 2; c.beginPath()
                                c.moveTo(6 + a * hc.lw, a === m.lane ? mid : 0); c.bezierCurveTo(6 + a * hc.lw, height * 0.85, 6 + b * hc.lw, height * 0.85, 6 + b * hc.lw, height); c.stroke() }
                            for (var j = 0; j < m.width; j++) if (j !== m.lane && (m.down || []).some(function (d) { return d[0] === j })) { c.strokeStyle = cols[j % cols.length]; c.beginPath(); c.moveTo(6 + j * hc.lw, 0); c.lineTo(6 + j * hc.lw, mid); c.stroke() }
                            if (hc.index !== 0) { c.strokeStyle = cols[m.lane % cols.length]; c.beginPath(); c.moveTo(6 + m.lane * hc.lw, 0); c.lineTo(6 + m.lane * hc.lw, mid); c.stroke() }
                            c.fillStyle = cols[m.lane % cols.length]; c.beginPath(); c.arc(6 + m.lane * hc.lw, mid, 4.5, 0, Math.PI * 2); c.fill() } }
                    Column { x: graph.width + 10; anchors.verticalCenter: parent.verticalCenter; width: parent.width - x - 8
                        Row { spacing: 6; width: parent.width
                            Rectangle { visible: !!hc.modelData.refs; height: 15; width: refL.width + 10; radius: 7; color: Qt.alpha(Theme.t.accent, 0.25); anchors.verticalCenter: parent.verticalCenter
                                Label { id: refL; anchors.centerIn: parent; text: (hc.modelData.refs || "").replace("HEAD -> ", "").split(",")[0]; font.pixelSize: 9 } }
                            Label { width: parent.width - (hc.modelData.refs ? refL.width + 16 : 0); elide: Text.ElideRight; text: hc.modelData.subject; font.pixelSize: 12 } }
                        Label { text: hc.modelData.short + "  ·  " + hc.modelData.author + "  ·  " + hc.modelData.when; font.pixelSize: 10; secondary: true; font.family: win.mono } } }
                Label { visible: histList.count === 0; anchors.centerIn: parent; secondary: true; text: "No commits yet" } }
            Column { id: gCol; visible: Backend.isGit && win.gitView === "changes"; y: gitPanel.repoTop + 38; width: parent.width; spacing: 8
                Row { spacing: 6; height: 30
                    Glyph { name: "route"; size: 14; anchors.verticalCenter: parent.verticalCenter; ink: Theme.t.accent }
                    Label { anchors.verticalCenter: parent.verticalCenter; text: Backend.branch || "no branch"; font.weight: Font.DemiBold; width: gCol.width - 154; elide: Text.ElideRight
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: win.ask("branches") } }
                    Seg { icon: "split"; tip: "Branches"; onClicked: win.ask("branches") }
                    Seg { icon: "down"; tip: "Pull"; onClicked: Backend.sync("pull") }
                    Seg { icon: "up"; tip: "Push"; onClicked: Backend.sync("push") } }
                TextBox { id: commitBox; objectName: "commitBox"; width: parent.width; lines: 3; placeholder: "What changed? (the commit message)" }
                Row { spacing: 8
                    Btn { primary: true; text: "Commit"; objectName: "commitBtn"
                        onClicked: {
                            var msg = commitBox.many
                            if (msg.trim() !== "" && Backend.stagedCount === 0 && Backend.changes.length > 0) {
                                var ch = Backend.changes, names = ch.slice(0, 5).map(function (c) { return c.path }).join(", ") + (ch.length > 5 ? " and " + (ch.length - 5) + " more" : "")
                                win.sure({ title: "Nothing is staged. Commit all " + ch.length + (ch.length === 1 ? " change?" : " changes?"),
                                           text: "That stages everything that changed, new files included (" + names + "), and commits it. To commit only some, stage them with + first.",
                                           button: "Commit All", act: function () { var no = Backend.commitAll(msg); if (!no) commitBox.many = ""; return no } })
                                return
                            }
                            var why = Backend.commit(msg); if (why) toast.say(why, true); else commitBox.many = "" } }
                    Btn { text: "Stage All"; onClicked: Backend.stageAll() }
                    Label { visible: Backend.busy !== ""; anchors.verticalCenter: parent.verticalCenter; text: Backend.busy + "…"; secondary: true; font.pixelSize: 11 } }
                Rectangle { objectName: "lfsStrip"; visible: Backend.vcs.kind === "git"; width: parent.width; height: 44; radius: 10; color: Theme.t.hover
                    Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "layers"; size: 14; ink: Backend.vcs.lfs.on ? Theme.t.accent : Theme.t.icon }
                    Column { x: 32; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 32 - lfsBtns.width - 10; spacing: 1
                        Label { width: parent.width; elide: Text.ElideRight; font.pixelSize: 12; font.weight: Font.DemiBold
                            text: !Backend.vcs.lfs.installed ? "Git LFS isn't installed" : Backend.vcs.lfs.on ? "Git LFS" : "Big art or sound files?" }
                        Label { width: parent.width; elide: Text.ElideRight; font.pixelSize: 10; secondary: true
                            text: Backend.vcs.busy ? Backend.vcs.busy + "…" : !Backend.vcs.lfs.installed ? "Install the git-lfs package" : !Backend.vcs.lfs.on ? "Keep them in Git LFS" :
                                  [Backend.vcs.lfs.files + (Backend.vcs.lfs.files === 1 ? " file" : " files"), Backend.vcs.lfs.missing ? Backend.vcs.lfs.missing + " not here" : "",
                                   Backend.vcs.lfs.lockable ? Backend.vcs.locks.length + (Backend.vcs.locks.length === 1 ? " lock" : " locks") : ""].filter(function (x) { return x !== "" }).join(" · ") } }
                    Row { id: lfsBtns; anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } spacing: 2
                        Seg { objectName: "lfsDownload"; visible: Backend.vcs.lfs.missing > 0 && !Backend.vcs.busy; icon: "download"; tip: "Download them"; onClicked: Backend.lfsDownload("") }
                        Seg { objectName: "lfsLocks"; visible: Backend.vcs.lfs.lockable; icon: "lock"; tip: "Locks"; onClicked: { Backend.refreshLocks(); win.ask("locks") } }
                        Seg { objectName: "lfsSetUp"; visible: Backend.vcs.lfs.installed; icon: Backend.vcs.lfs.on ? "plus" : "gear"; tip: Backend.vcs.lfs.on ? "Keep more kinds of file" : "Set Up Git LFS…"
                            onClicked: win.ask("lfs", { rows: Backend.lfsSuggest(), on: Backend.vcs.lfs.on }) } } }
                Label { text: Backend.changes.length ? Backend.changes.length + " changed" : "Nothing changed since the last commit"; font.pixelSize: 11; secondary: true; topPadding: 4 } }
            ListView { id: changeList; visible: Backend.isGit && win.gitView === "changes"; y: gCol.y + gCol.height + 8; width: parent.width; height: parent.height - y; clip: true; model: Backend.changes; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { id: ch; required property var modelData; width: changeList.width; height: 30; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                    onClicked: { var st = modelData.staged && !modelData.unstaged
                        win.ask("diff", { rel: modelData.path, staged: st, rows: Backend.diff(modelData.path, st), canStage: modelData.unstaged,
                                          scene: modelData.kind !== "conflict" && Backend.scenes.isScene(modelData.path) ? Backend.scenes.changes(modelData.path, st) : [] }) }
                    onDoubleClicked: Backend.openRel(modelData.path, -1, 0)
                    Text { x: 6; width: 14; anchors.verticalCenter: parent.verticalCenter; text: win.gitLetter(ch.modelData.kind); color: win.gitInk(ch.modelData.kind); font.weight: Font.Bold; font.pixelSize: 11 }
                    readonly property var lock: Backend.vcs.lockMap[modelData.path] || null
                    Label { x: 24; width: parent.width - 24 - (ch.hovered ? 112 : ch.lock ? 44 : 26); elide: Text.ElideLeft; anchors.verticalCenter: parent.verticalCenter; text: ch.modelData.path; font.pixelSize: 12 }
                    Glyph { objectName: "changeLock"; visible: !!ch.lock && !ch.hovered; anchors { right: parent.right; rightMargin: 22; verticalCenter: parent.verticalCenter } name: "lock"; size: 11
                        ink: ch.lock && ch.lock.mine ? Theme.t.accent : win.delInk }
                    Rectangle { visible: ch.modelData.staged && !ch.hovered; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } width: 8; height: 8; radius: 4; color: win.addInk }
                    Row { visible: ch.hovered; anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } spacing: 2
                        Seg { objectName: "settleScene"; visible: ch.modelData.kind === "conflict" && Backend.scenes.isScene(ch.modelData.path); icon: "route"; tip: "Settle the scene, object by object…"
                            onClicked: { var c = Backend.scenes.conflict(ch.modelData.path); win.ask("settle", { rel: ch.modelData.path, conflicts: c.conflicts || [], auto: c.auto || 0, why: c.why || "", picks: {} }) } }
                        Seg { visible: ch.modelData.kind === "conflict"; icon: "check"; tip: "Settled: mark it resolved"; onClicked: { var why = Backend.markResolved(ch.modelData.path); if (why) toast.say(why, !/resolved/.test(why)) } }
                        Seg { visible: Backend.vcs.lfs.lockable && (!!ch.lock ? ch.lock.mine : Backend.isLockable(ch.modelData.path)); icon: ch.lock ? "unlock" : "lock"
                            tip: ch.lock ? "Unlock (others can change it again)" : "Lock (only you can change it)"
                            onClicked: { var why = ch.lock ? Backend.unlockFile(ch.modelData.path, false) : Backend.lockFile(ch.modelData.path); if (why) toast.say(why, true) } }
                        Seg { icon: "back"; tip: "Throw away these changes"; onClicked: win.ask("discard", { rel: ch.modelData.path }) }
                        Seg { icon: ch.modelData.staged && !ch.modelData.unstaged ? "x" : "plus"; tip: ch.modelData.staged && !ch.modelData.unstaged ? "Unstage" : "Stage"
                            onClicked: ch.modelData.staged && !ch.modelData.unstaged ? Backend.unstage(ch.modelData.path) : Backend.stage(ch.modelData.path) } } } } }

        // ---- outline: the file's functions, classes and headings
        ListView { id: outlineList; objectName: "outlineList"; visible: win.panel === "outline"; x: 10; y: 14; width: parent.width - 20; height: parent.height - 24; clip: true
            model: win.outlineRows; boundsBehavior: Flickable.StopAtBounds
            Timer { id: outlineTick; interval: 600; onTriggered: if (win.panel === "outline") win.refreshOutline() }
            Connections { target: Backend; function onChanged() { if (win.panel === "outline") outlineTick.restart() } }
            delegate: Pressable { required property var modelData; width: outlineList.width; height: 26; radius: 7
                readonly property bool here: win.curLine - 1 >= modelData.line && win.curLine - 1 <= modelData.end
                color: here ? Qt.alpha(Theme.t.accent, 0.14) : hovered ? Theme.t.hover : "transparent"
                onClicked: { var v = win.view(); if (v) v.goTo(modelData.line, 0) }
                Text { x: 8 + Math.min(6, modelData.depth) * 14; width: 16; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; font.bold: true
                    color: modelData.kind === "class" || modelData.kind === "struct" || modelData.kind === "interface" ? "#F0B72F" : modelData.kind === "heading" ? Theme.t.text_secondary : "#B392F0"
                    text: modelData.kind === "heading" ? "#" : modelData.kind === "class" || modelData.kind === "struct" || modelData.kind === "interface" || modelData.kind === "enum" ? "C" : "ƒ" }
                Label { x: 26 + Math.min(6, modelData.depth) * 14; width: parent.width - x - 40; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 12 }
                Label { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } text: modelData.line + 1; font.pixelSize: 10; secondary: true } }
            Label { visible: outlineList.count === 0; anchors.centerIn: parent; width: parent.width - 40; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                text: "No functions, classes or headings found in this file" } }

        // ---- problems
        ListView { id: probList; objectName: "probList"; visible: win.panel === "problems"; x: 10; y: 14; width: parent.width - 20; height: parent.height - 24; clip: true; model: Backend.problems
            boundsBehavior: Flickable.StopAtBounds
            delegate: Pressable { required property var modelData; width: probList.width; height: probText.height + 26; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                onClicked: { Backend.select(modelData.tab); Qt.callLater(function () { var v = docs.itemAt(modelData.tab); if (v) v.goTo(modelData.line, modelData.col) }) }
                Rectangle { x: 8; y: 9; width: 8; height: 8; radius: 4; color: modelData.severity === 1 ? win.delInk : modelData.severity === 2 ? Theme.t.caution : win.modInk }
                Label { id: probText; x: 24; y: 5; width: parent.width - 30; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight; text: modelData.message; font.pixelSize: 12 }
                Label { x: 24; y: probText.height + 7; text: modelData.name + "  " + (modelData.line + 1) + ":" + (modelData.col + 1) + (modelData.source ? "  ·  " + modelData.source : ""); font.pixelSize: 10; secondary: true } }
            Label { visible: probList.count === 0 && Backend.scenes.broken.length === 0; anchors.centerIn: parent; secondary: true; text: "No problems in your open files" }
            // res:// paths in the project (scenes, scripts, resources) that point at nothing
            footer: Column { visible: Backend.scenes.broken.length > 0; width: probList.width; topPadding: 12; spacing: 2
                Label { objectName: "brokenHead"; text: "PATHS THAT POINT AT NOTHING  ·  " + Backend.scenes.broken.length; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true; bottomPadding: 4 }
                Repeater { model: Backend.scenes.broken
                    Pressable { required property var modelData; width: probList.width; height: bpText.height + 24; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                        name: modelData.message + " in " + modelData.rel; onClicked: Backend.openRel(modelData.rel, modelData.line, modelData.col)
                        Rectangle { x: 8; y: 9; width: 8; height: 8; radius: 4; color: Theme.t.caution }
                        Label { id: bpText; x: 24; y: 4; width: parent.width - 30; wrapMode: Text.WrapAnywhere; maximumLineCount: 2; elide: Text.ElideRight; text: modelData.res; font.family: win.mono; font.pixelSize: 11 }
                        Label { x: 24; y: bpText.height + 6; text: modelData.rel + "  " + (modelData.line + 1); font.pixelSize: 10; secondary: true } } } } }

        // ---- tests
        Item { id: testPanel; objectName: "testPanel"; visible: win.panel === "tests"; x: 12; y: 12; width: parent.width - 24; height: parent.height - 12
            readonly property int failed: Backend.tests.filter(function (t) { return t.status === "failed" }).length
            readonly property int passed: Backend.tests.filter(function (t) { return t.status === "passed" }).length
            Row { id: tRow; spacing: 4; height: 30
                Btn { objectName: "runAll"; primary: true; text: Backend.testBusy === "Running tests…" ? "Running…" : "Run All"; enabled: Backend.tests.length > 0 && Backend.testBusy === ""; onClicked: Backend.runTests([]) }
                Seg { visible: Backend.testBusy === "Running tests…"; icon: "stop"; tip: "Stop"; onClicked: Backend.stopTests() }
                Seg { icon: "refresh"; tip: "Find the tests again"; onClicked: Backend.discoverTests() }
                Seg { visible: Backend.testOutput !== ""; icon: "list"; tip: "What the last run printed"; onClicked: win.ask("diff", { rel: "", staged: false, rows: Backend.testOutput.split("\n").map(function (l) { return { text: l, kind: "same", old: "", new: "" } }) }) } }
            Label { id: testSays; objectName: "testSays"; y: 36; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                text: Backend.testBusy !== "" ? Backend.testBusy
                      : !Backend.testKind ? (Backend.testNotes.length ? Backend.testNotes.join("\n") : "No tests found. Forge runs GUT and gdUnit4 (Godot), dotnet test, CTest, pytest, cargo test and go test, and frame budgets for Godot scenes (budgets.toml: Frame Budget: Add One for This Scene, with a scene open).")
                      : (Backend.tests.length + (Backend.tests.length === 1 ? " test (" : " tests (") + Backend.testKinds + ")" + (testPanel.passed + testPanel.failed ? "  ·  " + testPanel.passed + " passed" + (testPanel.failed ? ", " + testPanel.failed + " failed" : "") : "")
                         + (Backend.testNotes.length ? "\n" + Backend.testNotes.join("\n") : "")) }
            ListView { id: testList; objectName: "testList"; y: testSays.y + testSays.height + 8; width: parent.width; height: parent.height - y; clip: true; model: Backend.tests; boundsBehavior: Flickable.StopAtBounds
                section.property: "group"
                section.delegate: Label { required property string section; width: testList.width; elide: Text.ElideLeft; text: section; font.pixelSize: 10; font.weight: Font.Bold; secondary: true; topPadding: 8; leftPadding: 4 }
                delegate: Pressable { id: tc; required property var modelData; width: testList.width; height: tcCol.height + 12; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                    name: tc.modelData.name + (tc.modelData.status ? ", " + tc.modelData.status : "")
                    onClicked: Backend.openTest(modelData.id)
                    Rectangle { x: 8; y: 10; width: 9; height: 9; radius: 4.5
                        color: tc.modelData.status === "passed" ? Theme.t.success : tc.modelData.status === "failed" ? win.delInk : tc.modelData.status === "running" ? Theme.t.caution : tc.modelData.status === "skipped" ? "#9CA3AF" : Theme.t.islandLine }
                    Column { id: tcCol; x: 24; y: 6; width: parent.width - 30; spacing: 4
                        Label { width: parent.width - 30; elide: Text.ElideRight; text: tc.modelData.name; font.pixelSize: 12; font.family: win.mono }
                        Text { id: msg; visible: (tc.modelData.status === "failed" || tc.modelData.status === "skipped") && tc.modelData.message !== ""; width: parent.width; wrapMode: Text.WrapAnywhere
                            maximumLineCount: 6; elide: Text.ElideRight; text: tc.modelData.message; color: tc.modelData.status === "failed" ? win.delInk : Theme.t.text_secondary
                            font.family: win.mono; font.pixelSize: 10; textFormat: Text.PlainText }
                        // a frame budget's numbers and its frames, the budget drawn across them
                        Label { visible: !!tc.modelData.detail && tc.modelData.status !== "running"; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                            text: tc.modelData.detail || "" }
                        Canvas { id: tcGraph; objectName: "budgetGraph"; visible: !!tc.modelData.graph && tc.modelData.graph.length > 1 && tc.modelData.status !== "running"
                            width: parent.width; height: 34
                            readonly property var pts: tc.modelData.graph || []
                            onPtsChanged: requestPaint()
                            onWidthChanged: requestPaint()
                            onPaint: {
                                var g = getContext("2d"), n = pts.length, budget = tc.modelData.budgetMs || 0
                                g.reset()
                                if (n < 2) return
                                var top = Math.max(budget * 1.6, Math.max.apply(null, pts)), bw = width / n
                                for (var k = 0; k < n; k++) {
                                    var h = Math.max(1, pts[k] / top * height)
                                    g.fillStyle = budget && pts[k] > budget ? Theme.t.danger : Qt.alpha(Theme.t.success, 0.75)
                                    g.fillRect(k * bw, height - h, Math.max(1, bw - 0.5), h) }
                                if (budget) { var y = height - budget / top * height; g.strokeStyle = Theme.t.text_secondary; g.lineWidth = 1; g.setLineDash([3, 3])
                                    g.beginPath(); g.moveTo(0, y); g.lineTo(width, y); g.stroke() } } }
                        Repeater { model: tc.modelData.status === "failed" ? (tc.modelData.culprits || []).filter(function (c) { return c.rel }) : []
                            Pressable { required property var modelData; width: tcCol.width; height: 20; radius: 6; color: hovered ? Theme.t.hover : "transparent"
                                name: "Go to " + modelData.name; onClicked: Backend.openRel(modelData.rel, Math.max(0, modelData.line - 1), 0)
                                Glyph { x: 2; anchors.verticalCenter: parent.verticalCenter; name: "code"; size: 11 }
                                Label { x: 18; width: parent.width - 20; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; font.pixelSize: 10; font.family: win.mono
                                    text: modelData.name.split(".").pop() + "  " + modelData.rel + ":" + modelData.line + "  ·  " + modelData.ms.toFixed(1) + " ms a frame" } } } }
                    Seg { visible: tc.hovered; anchors { right: parent.right; rightMargin: 2 } y: 1; icon: "play"; tip: "Run this test"; onClicked: Backend.runTests([tc.modelData.id]) } } } }
        // ---- the running game (a Godot 4 game Forge started): stutters traced to the code, the slowest functions, its errors
        Item { id: gamePanel; objectName: "gamePanel"; visible: win.panel === "game"; x: 12; y: 12; width: parent.width - 24; height: parent.height - 12
            readonly property var gs: Backend.game.state
            property string tab: "stutters"
            Column { id: gameHead; width: parent.width; spacing: 8
                Row { spacing: 8; width: parent.width
                    Rectangle { width: 9; height: 9; radius: 4.5; anchors.verticalCenter: parent.verticalCenter; color: gamePanel.gs.running ? win.addInk : Theme.t.islandLine }
                    Label { objectName: "gameSays"; width: parent.width - 20; elide: Text.ElideRight; font.weight: Font.DemiBold
                        text: gamePanel.gs.running ? (gamePanel.gs.name || "The game") + (gamePanel.gs.where ? " on " + gamePanel.gs.where : "") + (gamePanel.gs.watching && gamePanel.gs.fps ? "  ·  " + gamePanel.gs.fps + " fps" : "")
                              : "The game isn't running" } }
                Label { visible: !gamePanel.gs.running; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                    text: "Run it from Forge (Run, Build › Run the Game, or Build › Run on the Steam Deck) and Forge watches it: each stutter with the code that ran long, the slowest functions, and its errors. Saved scripts reach it while it runs, on a Deck too." }
                Row { spacing: 8; width: parent.width
                    Toggle { id: watchT; name: "Watch for stutters"; on: gamePanel.gs.watching; onToggled: function (v) { Backend.game.watch(v) } }
                    Label { anchors.verticalCenter: parent.verticalCenter; text: "Watch for stutters"; font.pixelSize: 12 } }
                Row { spacing: 8; width: parent.width
                    Toggle { name: "Send saved changes to the game"; on: gamePanel.gs.sendSaves; onToggled: function (v) { Backend.game.setSendSaves(v) } }
                    Label { anchors.verticalCenter: parent.verticalCenter; text: "Send saved changes to the game"; font.pixelSize: 12; width: parent.width - 60; elide: Text.ElideRight } }
                Row { spacing: 6
                    Label { anchors.verticalCenter: parent.verticalCenter; text: "Aim for"; font.pixelSize: 11; secondary: true }
                    SetChoice { objectName: "budgetChoice"; name: "Frames a second to aim for"; each: 40; value: gamePanel.gs.budget
                        options: [["30", "30"], ["60", "60"], ["90", "90"], ["120", "120"], ["144", "144"]]; onPicked: function (v) { Backend.game.setBudget(v) } }
                    Label { anchors.verticalCenter: parent.verticalCenter; text: "fps"; font.pixelSize: 11; secondary: true } }
                // the last four seconds or so: a bar a frame, the budget a line, the stutters red
                Canvas { id: frameGraph; objectName: "frameGraph"; width: parent.width; height: 64
                    property var g: Backend.game.graph
                    onGChanged: requestPaint()
                    Accessible.role: Accessible.Graphic; Accessible.name: "Frame times: " + (gamePanel.gs.typicalMs || 0) + " ms usually, " + Backend.game.hitches.length + " stutters"
                    onPaint: {
                        var c = getContext("2d"), w = width, h = height, n = g.length, budget = gamePanel.gs.budgetMs || 16.7
                        c.reset()
                        c.fillStyle = Theme.t.dark ? Qt.rgba(0, 0, 0, 0.22) : Qt.rgba(0, 0, 0, 0.05); c.fillRect(0, 0, w, h)
                        if (!n) return
                        var top = budget * 2
                        for (var i = 0; i < n; i++) top = Math.max(top, g[i].ms)
                        var bw = w / 240
                        for (i = 0; i < n; i++) {
                            var bh = Math.max(1, h * g[i].ms / top)
                            c.fillStyle = g[i].hitch ? win.delInk : g[i].ms > budget ? Theme.t.caution : Qt.alpha(Theme.t.accent, 0.75)
                            c.fillRect(w - (n - i) * bw, h - bh, Math.max(1, bw - 0.5), bh)
                        }
                        var by = h - h * budget / top
                        c.strokeStyle = Theme.t.text_secondary; c.setLineDash([3, 3]); c.beginPath(); c.moveTo(0, by); c.lineTo(w, by); c.stroke()
                    } }
                Row { spacing: 2
                    Seg { objectName: "gameTabStutters"; text: "Stutters" + (Backend.game.hitches.length ? " " + Backend.game.hitches.length : ""); on: gamePanel.tab === "stutters"; onClicked: gamePanel.tab = "stutters" }
                    Seg { objectName: "gameTabSlowest"; text: "Slowest"; on: gamePanel.tab === "slowest"; onClicked: gamePanel.tab = "slowest" }
                    Seg { objectName: "gameTabErrors"; text: "Errors" + (Backend.game.errors.length ? " " + Backend.game.errors.length : ""); on: gamePanel.tab === "errors"; onClicked: gamePanel.tab = "errors" }
                    Seg { icon: "trash"; tip: "Clear"; onClicked: Backend.game.clear() } } }
            // a stutter: how long, against the usual, and the functions that took the time (click one to go to it)
            ListView { id: hitchList; objectName: "hitchList"; visible: gamePanel.tab === "stutters"; y: gameHead.height + 8; width: parent.width; height: parent.height - y; clip: true; spacing: 6
                model: Backend.game.hitches; boundsBehavior: Flickable.StopAtBounds
                delegate: Rectangle { id: hc; required property var modelData; width: hitchList.width; height: hcCol.height + 14; radius: 10; color: Theme.t.hover
                    Column { id: hcCol; x: 10; y: 7; width: parent.width - 20; spacing: 3
                        Row { spacing: 6
                            Label { text: Math.round(hc.modelData.ms) + " ms"; font.weight: Font.Bold; color: win.delInk }
                            Label { text: "usually " + hc.modelData.usualMs.toFixed(1) + " ms  ·  at " + Math.floor(hc.modelData.at / 60) + ":" + ("0" + Math.floor(hc.modelData.at % 60)).slice(-2); font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter } }
                        Label { width: parent.width; wrapMode: Text.WordWrap; text: hc.modelData.blame; font.pixelSize: 11 }
                        Repeater { model: hc.modelData.functions.slice(0, 5)
                            Pressable { required property var modelData; width: hcCol.width; height: 24; radius: 6; name: modelData.short + " in " + modelData.where + ", " + modelData.selfMs.toFixed(1) + " milliseconds"
                                color: hovered ? win.glassHover : "transparent"; onClicked: Backend.game.open(modelData.rel, modelData.line0)
                                Label { x: 6; width: parent.width - 70; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; font.family: win.mono; font.pixelSize: 11
                                    text: modelData.short + (modelData.where ? "  " + modelData.where : "") }
                                Label { anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } text: modelData.selfMs.toFixed(1) + " ms"; font.pixelSize: 11; secondary: true } } } } }
                Label { visible: hitchList.count === 0; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                    text: gamePanel.gs.running ? (gamePanel.gs.watching ? "No stutters yet: a frame that misses the budget and takes twice the usual shows up here." : "Watching is off.") : "" } }
            // the functions that took the most time since the game started (or since Clear)
            ListView { id: slowList; objectName: "slowList"; visible: gamePanel.tab === "slowest"; y: gameHead.height + 8; width: parent.width; height: parent.height - y; clip: true
                model: Backend.game.slowest; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { required property var modelData; width: slowList.width; height: 40; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                    name: modelData.short + " in " + modelData.where + ": " + modelData.selfMs.toFixed(0) + " milliseconds in all"
                    onClicked: Backend.game.open(modelData.rel, modelData.line0)
                    Label { x: 8; y: 4; width: parent.width - 80; elide: Text.ElideRight; text: modelData.short; font.family: win.mono; font.pixelSize: 12 }
                    Label { x: 8; y: 21; width: parent.width - 80; elide: Text.ElideLeft; text: modelData.where + "  ·  " + modelData.calls + " calls"; font.pixelSize: 10; secondary: true }
                    Label { anchors { right: parent.right; rightMargin: 8 } y: 4; text: modelData.selfMs >= 1000 ? (modelData.selfMs / 1000).toFixed(1) + " s" : modelData.selfMs.toFixed(0) + " ms"; font.pixelSize: 12 }
                    Label { anchors { right: parent.right; rightMargin: 8 } y: 21; text: "worst " + modelData.worstMs.toFixed(1); font.pixelSize: 10; secondary: true } }
                Label { visible: slowList.count === 0; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; text: gamePanel.gs.running ? "Nothing measured yet." : "" } }
            // what the game said went wrong, with where, and the calls that led there
            ListView { id: gameErrList; objectName: "gameErrList"; visible: gamePanel.tab === "errors"; y: gameHead.height + 8; width: parent.width; height: parent.height - y; clip: true; spacing: 4
                model: Backend.game.errors; boundsBehavior: Flickable.StopAtBounds
                delegate: Column { id: ge; required property var modelData; width: gameErrList.width; spacing: 1
                    Pressable { width: parent.width; height: geText.height + 22; radius: 8; color: hovered ? Theme.t.hover : "transparent"; name: (ge.modelData.warning ? "Warning: " : "Error: ") + ge.modelData.message
                        onClicked: Backend.game.open(ge.modelData.rel, ge.modelData.line0)
                        Rectangle { x: 6; y: 8; width: 7; height: 7; radius: 3.5; color: ge.modelData.warning ? Theme.t.caution : win.delInk }
                        Label { id: geText; x: 20; y: 3; width: parent.width - 26; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight; text: ge.modelData.message; font.pixelSize: 12 }
                        Label { x: 20; y: geText.height + 4; text: ge.modelData.where + (ge.modelData.func ? "  ·  " + ge.modelData.func : ""); font.pixelSize: 10; secondary: true } }
                    Repeater { model: ge.modelData.stack.slice(0, 4)
                        Pressable { required property var modelData; visible: !!modelData.rel; x: 20; width: ge.width - 20; height: 20; radius: 5; color: hovered ? Theme.t.hover : "transparent"
                            name: "Called from " + modelData.func + " at line " + modelData.line; onClicked: Backend.game.open(modelData.rel, modelData.line0)
                            Label { x: 4; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 8; elide: Text.ElideMiddle; font.family: win.mono; font.pixelSize: 10; secondary: true
                                text: "↳ " + modelData.func + "  " + modelData.rel.split("/").pop() + ":" + modelData.line } } } }
                Label { visible: gameErrList.count === 0; width: parent.width; secondary: true; font.pixelSize: 11; text: gamePanel.gs.running ? "No errors." : "" } } }
        // ---- bug reports (the game bar's Capture a Bug, Super+Alt+B): this game's first, each opens beside the code
        Item { id: bugPanel; objectName: "bugPanel"; visible: win.panel === "bugs"; x: 12; y: 12; width: parent.width - 24; height: parent.height - 12
            property bool mineOnly: true
            readonly property var all: Backend.bugs.reports
            readonly property var shown: mineOnly && all.some(function (r) { return r.mine }) ? all.filter(function (r) { return r.mine }) : all
            Row { id: bugHead; spacing: 4; height: 30; width: parent.width
                Label { anchors.verticalCenter: parent.verticalCenter; width: parent.width - 70; elide: Text.ElideRight; text: "BUG REPORTS"; font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                Seg { icon: "refresh"; tip: "Look again"; onClicked: Backend.bugs.refresh() }
                Seg { icon: "folder"; tip: "Show them in Files"; onClicked: Backend.bugs.showInFiles(Backend.bugs.reports.length ? Backend.bugs.reports[0].folder.replace(/\/[^\/]*$/, "") : "") } }
            // the crash just opened: what happened, and its stack, the project's own places first and each a link
            Rectangle { id: crashCard; objectName: "crashCard"; visible: !!win.crash && !!win.crash.crash; y: 36; width: parent.width; height: visible ? ccCol.height + 20 : 0; radius: 10
                color: Qt.alpha(win.delInk, 0.10); border.width: 1; border.color: Qt.alpha(win.delInk, 0.35)
                readonly property var c: win.crash && win.crash.crash ? win.crash.crash : ({})
                property bool engineToo: false
                Column { id: ccCol; x: 12; y: 10; width: parent.width - 24; spacing: 4
                    Row { width: parent.width; spacing: 6
                        Glyph { name: "error"; size: 15; ink: win.delInk }
                        Label { objectName: "crashHeadline"; width: parent.width - 50; wrapMode: Text.WordWrap; font.weight: Font.DemiBold; font.pixelSize: 12; text: crashCard.c.headline || "The game crashed" } }
                    Label { width: parent.width; elide: Text.ElideRight; font.pixelSize: 10; secondary: true
                        text: (win.crash ? win.crash.app + "  ·  " + win.crash.date : "") + (crashCard.c.engine ? "  ·  " + crashCard.c.engine.split(" (")[0] : "") }
                    Text { visible: !!crashCard.c.message && (crashCard.c.headline || "").indexOf(crashCard.c.message.split("\n")[0]) < 0; width: parent.width; wrapMode: Text.WrapAnywhere
                        maximumLineCount: 4; elide: Text.ElideRight; text: crashCard.c.message || ""; color: Theme.t.text; font.family: win.mono; font.pixelSize: 10; textFormat: Text.PlainText }
                    Repeater { model: (crashCard.c.frames || []).filter(function (f) { return f.mine || crashCard.engineToo }).slice(0, 30)
                        Pressable { required property var modelData; required property int index; width: ccCol.width; height: 22; radius: 6
                            color: hovered && modelData.mine ? Theme.t.hover : "transparent"; enabled: modelData.mine
                            name: (modelData.func || modelData.module) + (modelData.mine ? ", " + modelData.where : "")
                            onClicked: Backend.openRel(modelData.rel, modelData.line0, 0)
                            Label { x: 2; width: parent.width - 4; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideMiddle; font.pixelSize: 11; font.family: win.mono
                                font.weight: index === 0 && modelData.mine ? Font.DemiBold : Font.Normal; opacity: modelData.mine ? 1 : 0.55
                                text: (modelData.func || modelData.module || "?").split("(")[0] + (modelData.where ? "  " + modelData.where : "") } } }
                    Flow { width: parent.width; spacing: 6
                        Btn { visible: (crashCard.c.otherCount || 0) > 0; text: crashCard.engineToo ? "Only the Game's Code" : "Engine and System Too (" + (crashCard.c.otherCount || 0) + ")"
                            onClicked: crashCard.engineToo = !crashCard.engineToo }
                        Btn { text: "Report…"; onClicked: win.bug = win.crash }
                        Btn { text: "Close"; onClicked: { win.crash = null; crashCard.engineToo = false } } } } }
            Row { id: bugMine; y: crashCard.visible ? crashCard.y + crashCard.height + 8 : 34; spacing: 8; visible: bugPanel.all.some(function (r) { return r.mine }) && bugPanel.all.some(function (r) { return !r.mine })
                Toggle { name: "Only this game's"; on: bugPanel.mineOnly; onToggled: function (v) { bugPanel.mineOnly = v } }
                Label { anchors.verticalCenter: parent.verticalCenter; text: "Only this game's"; font.pixelSize: 12 } }
            ListView { id: bugList; objectName: "bugList"; y: bugMine.visible ? bugMine.y + 34 : (crashCard.visible ? crashCard.y + crashCard.height + 8 : 36); width: parent.width; height: parent.height - y
                clip: true; spacing: 2; model: bugPanel.shown; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { required property var modelData; width: bugList.width; height: modelData.note || modelData.headline ? 56 : 40; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                    name: (modelData.kind === "crash" ? "Crash report: " : "Bug report: ") + modelData.app + ", " + modelData.date; onClicked: win.openBug(modelData.folder)
                    Glyph { x: 8; y: 12; name: modelData.kind === "crash" ? "error" : modelData.clip ? "video" : "bug"; size: 14; ink: modelData.kind === "crash" ? win.delInk : Theme.t.text }
                    Label { x: 30; y: 4; width: parent.width - 36; elide: Text.ElideRight; text: modelData.app + (modelData.kind === "crash" ? " crashed" : ""); font.weight: Font.DemiBold; font.pixelSize: 12 }
                    Label { x: 30; y: 21; text: modelData.date; font.pixelSize: 10; secondary: true }
                    Label { visible: !!modelData.note || !!modelData.headline; x: 30; y: 36; width: parent.width - 36; elide: Text.ElideRight; font.pixelSize: 11
                        text: modelData.note || modelData.short || modelData.headline } }
                Label { visible: bugList.count === 0; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                    text: "No bug reports yet. In a game, Super+Alt+B (or Capture a Bug in the game bar) keeps the last 30 seconds, the logs and the computer's details; they open here, beside the code. A game that crashes gets a crash report here by itself, opened at the line that crashed." } } }
        // ---- Huginn AI across the project: a conversation; the changes it offers, put in a file at a time
        Item { id: askPanel; objectName: "askPanel"; visible: win.panel === "ai"; x: 12; y: 12; width: parent.width - 24; height: parent.height - 12
            readonly property var pa: Backend.project
            readonly property int lastChanges: { var e = pa.entries; for (var k = e.length - 1; k >= 0; k--) if (e[k].kind === "changes") return k; return -1 }
            Row { id: askHead; spacing: 7; height: 28; width: parent.width - 34
                Glyph { name: "sparkle"; size: 15; ink: Theme.t.accent; anchors.verticalCenter: parent.verticalCenter }
                Label { text: "Sunna AI"; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                Label { text: askPanel.pa.where; secondary: true; font.pixelSize: 11; elide: Text.ElideRight; width: Math.max(0, parent.width - x); anchors.verticalCenter: parent.verticalCenter } }
            Seg { anchors { right: parent.right; top: parent.top; verticalCenter: undefined } icon: "newfile"; tip: "A new conversation"; visible: askPanel.pa.entries.length > 0; onClicked: askPanel.pa.clear() }
            Row { id: cloudInline; y: 34; spacing: 8; visible: win.aiOn && !demo && !AI.state.onThisComputer
                Toggle { name: "Send code as you type"; on: !!AI.state.inlineCloud; onToggled: function (v) { AI.setInlineCloud(v) } }
                Label { anchors.verticalCenter: parent.verticalCenter; text: "Send code to cloud AI as you type"; font.pixelSize: 11 } }
            ListView { id: talk; objectName: "askTalk"; y: cloudInline.visible ? cloudInline.y + cloudInline.height + 6 : 34
                width: parent.width; height: parent.height - y - composer.height - 12; clip: true; spacing: 8
                boundsBehavior: Flickable.StopAtBounds; model: askPanel.pa.entries
                onCountChanged: Qt.callLater(function () { talk.positionViewAtEnd() })
                Connections { target: askPanel.pa; function onChanged() { if (askPanel.pa.busy) talk.positionViewAtEnd() } }
                header: Column { width: talk.width; visible: talk.count === 0 && !askPanel.pa.busy; height: visible ? implicitHeight + 6 : 0; spacing: 8
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                        text: "Ask about the whole project: how something works, where something is done, or for a change that touches several files. Sunna AI looks at the files it needs first; changes come here, a file at a time, for you to look over and put in." } }
                delegate: Item { id: entry; required property var modelData; required property int index; width: talk.width; height: body.height
                    readonly property string kind: modelData.kind
                    Rectangle { visible: entry.kind === "you"; anchors.right: parent.right; width: Math.min(parent.width - 30, youText.implicitWidth + 20); height: youText.height + 14; radius: 12
                        color: Qt.alpha(Theme.t.accent, 0.18)
                        Text { id: youText; x: 10; y: 7; width: Math.min(talk.width - 50, implicitWidth); wrapMode: Text.Wrap; text: entry.kind === "you" ? entry.modelData.text : ""; color: Theme.t.text; font.pixelSize: 13; textFormat: Text.PlainText } }
                    Column { id: body; width: parent.width; spacing: 6
                        Item { visible: entry.kind === "you"; width: 1; height: youText.height + 14 }
                        Row { visible: entry.kind === "look"; spacing: 6
                            Glyph { name: "search"; size: 12; ink: Theme.t.text_secondary; anchors.verticalCenter: parent.verticalCenter }
                            Label { text: entry.kind === "look" ? entry.modelData.text : ""; secondary: true; font.pixelSize: 11; font.family: win.mono; elide: Text.ElideMiddle; width: Math.min(implicitWidth, talk.width - 20) } }
                        TextEdit { visible: entry.kind === "answer" || entry.kind === "trouble"; width: parent.width; readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                            textFormat: entry.kind === "answer" ? TextEdit.MarkdownText : TextEdit.PlainText; text: visible ? entry.modelData.text : ""
                            color: entry.kind === "trouble" ? Theme.t.danger : Theme.t.text; font.pixelSize: 13; selectionColor: Theme.t.accent; selectedTextColor: Theme.t.onAccent }
                        Label { visible: entry.kind === "sent"; width: parent.width; wrapMode: Text.WordWrap; text: visible ? entry.modelData.text : ""; secondary: true; font.pixelSize: 10; font.italic: true }
                        // the changes offered: one row per file (the latest answer's; an earlier one's are only counted)
                        Label { visible: entry.kind === "changes" && entry.index !== askPanel.lastChanges; secondary: true; font.pixelSize: 11
                            text: visible ? "Changes to " + entry.modelData.count + (entry.modelData.count === 1 ? " file" : " files") + " (an earlier answer)" : "" }
                        Rectangle { visible: entry.kind === "changes" && entry.index === askPanel.lastChanges; width: parent.width; height: visible ? changeCol.height + 16 : 0; radius: 12
                            color: Qt.alpha(Theme.t.text, 0.05); border.width: 1; border.color: Theme.t.islandLine
                            Column { id: changeCol; x: 8; y: 8; width: parent.width - 16; spacing: 2
                                Item { width: parent.width; height: 28
                                    Label { anchors.verticalCenter: parent.verticalCenter; text: askPanel.pa.proposals.length === 1 ? "1 file to change" : askPanel.pa.proposals.length + " files to change"; font.weight: Font.DemiBold; font.pixelSize: 12 }
                                    Btn { objectName: "applyAllBtn"; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; primary: true; text: "Put All In"
                                        visible: askPanel.pa.proposals.filter(function (p) { return p.state === "waiting" }).length > 0
                                        onClicked: toast.say(askPanel.pa.applyAll(), false) } }
                                Repeater { model: entry.kind === "changes" && entry.index === askPanel.lastChanges ? askPanel.pa.proposals : []
                                    Pressable { id: prow; objectName: "proposalRow"; required property var modelData; required property int index; width: changeCol.width; height: 34; radius: 8
                                        color: hovered ? Theme.t.hover : "transparent"; enabled: modelData.state !== "failed" || modelData.placed === 0
                                        onClicked: win.reviewProposal(index)
                                        Glyph { x: 6; anchors.verticalCenter: parent.verticalCenter; size: 14; name: prow.modelData.isNew ? "newfile" : "file"
                                            ink: prow.modelData.state === "failed" ? win.delInk : prow.modelData.state === "applied" ? Theme.t.success : Theme.t.icon }
                                        Column { x: 28; width: parent.width - 28 - acts.width - 6; anchors.verticalCenter: parent.verticalCenter
                                            Label { width: parent.width; elide: Text.ElideLeft; text: prow.modelData.rel; font.pixelSize: 12; font.family: win.mono
                                                font.strikeout: prow.modelData.state === "left"; opacity: prow.modelData.state === "left" ? 0.55 : 1 }
                                            Label { width: parent.width; elide: Text.ElideRight; font.pixelSize: 10; secondary: prow.modelData.state !== "failed"; color: prow.modelData.state === "failed" ? win.delInk : Theme.t.text_secondary
                                                text: prow.modelData.state === "failed" ? prow.modelData.why : prow.modelData.state === "applied" ? "Put in (unsaved)" : prow.modelData.state === "left" ? "Left as it is"
                                                      : (prow.modelData.isNew ? "A new file, " + prow.modelData.added + " lines" : "+" + prow.modelData.added + "  −" + prow.modelData.removed) + (prow.modelData.missed ? " · " + prow.modelData.missed + " not placed" : "") } }
                                        Row { id: acts; anchors { right: parent.right; verticalCenter: parent.verticalCenter } spacing: 2; visible: prow.modelData.state === "waiting"
                                            Seg { icon: "check"; tip: "Put it in"; onClicked: { var why = askPanel.pa.apply(prow.index); if (why) toast.say(why, true) } }
                                            Seg { icon: "x"; tip: "Leave it"; onClicked: askPanel.pa.discard(prow.index) } } } } } } } }
                footer: Column { width: talk.width; visible: askPanel.pa.busy; height: visible ? implicitHeight + 8 : 0; topPadding: 8; spacing: 4
                    Text { visible: askPanel.pa.live !== ""; width: parent.width; wrapMode: Text.Wrap; text: askPanel.pa.live; textFormat: Text.MarkdownText; color: Theme.t.text; font.pixelSize: 13 }
                    Label { visible: askPanel.pa.live === ""; secondary: true; font.pixelSize: 12; text: "Thinking…" } } }
            Rectangle { id: composer; y: parent.height - height - 4; width: parent.width; height: Math.min(140, Math.max(40, askBox.contentHeight + 18)); radius: 12
                color: Theme.t.capsule; border.width: 1; border.color: askBox.activeFocus ? Theme.t.accent : Theme.t.capsule_border
                Flickable { x: 10; y: 9; width: parent.width - 54; height: parent.height - 18; contentHeight: askBox.contentHeight; clip: true; boundsBehavior: Flickable.StopAtBounds
                    TextEdit { id: askBox; objectName: "askBox"; width: parent.width; wrapMode: TextEdit.Wrap; color: Theme.t.text; font.pixelSize: 13; selectByMouse: true
                        selectionColor: Theme.t.accent; selectedTextColor: Theme.t.onAccent
                        Keys.onPressed: function (e) { if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && !(e.modifiers & Qt.ShiftModifier)) { e.accepted = true; if (!askPanel.pa.busy) { win.askProject(text); text = "" } } }
                        Text { visible: !askBox.text && !askBox.activeFocus; text: askPanel.pa.entries.length ? "Ask more, or for a change…" : "Ask about the project…"; color: Theme.t.text_secondary; font: askBox.font } } }
                Seg { objectName: "askSend"; anchors { right: parent.right; rightMargin: 6; bottom: parent.bottom; bottomMargin: 6 } icon: askPanel.pa.busy ? "stop" : "send"; tip: askPanel.pa.busy ? "Stop" : "Ask (Enter)"
                    onClicked: { if (askPanel.pa.busy) askPanel.pa.stop(); else { win.askProject(askBox.text); askBox.text = "" } } } } }
    }
    Timer { id: searchTimer; interval: 350; onTriggered: win.runSearch() }
    function runSearch() { Backend.setSearchScope(sInclude.text, sExclude.text, sOpen.on2, sKeep.on2); Backend.search(searchBox.text, sCase.on2, sRe.on2, sWord.on2) }

    // ================================================================ the slab: the code
    Rectangle { id: slab; objectName: "slab"; x: win.zen ? 12 : win.side ? sideBox.x + sideBox.width + 12 : railBox.x + railBox.width + 12; y: win.zen ? 56 : 64
        width: parent.width - x - 12; height: parent.height - y - win.foot - (termBox.visible ? termBox.height + 10 : 0)
        radius: 16; color: win.slabFill; border.width: 1; border.color: win.glassLine; clip: true
        Repeater { id: docs; model: docModel
            delegate: Item { id: v; required property string path; required property int index
                readonly property int side: !win.split ? (index === Backend.current ? 0 : -1) : (index === Backend.current ? win.pane : index === win.otherTab ? 1 - win.pane : -1)
                visible: side >= 0; y: 0; height: parent.height
                x: win.split && side === 1 ? parent.width / 2 + 1 : 0; width: win.split ? parent.width / 2 - 1 : parent.width
                property var bps: []
                property int rev: 0                          // goes up each time the text is changed in the editor (what's placed on it is placed again)
                property var blameRows: []
                readonly property var blameNow: blameRows.length ? blameRows[Math.max(0, Math.min(blameRows.length - 1, win.curLine - 1))] || null : null
                function loadBlame() { blameRows = win.blameOn ? Backend.blame(index) : [] }
                Connections { target: win; function onBlameOnChanged() { v.loadBlame() } }
                Connections { target: Backend; function onTextLoaded(i) { if (i === v.index && win.blameOn) v.loadBlame() } }
                function renameHere() { var lc = lineCol(); var w = Backend.wordAt(index, lc[0], lc[1]); if (w) win.ask("renamesym", { tab: index, line: lc[0], col: lc[1], name: w }) }
                function referencesHere() { var lc = lineCol(); Backend.references(index, lc[0], lc[1]); win.showPanel("search") }
                property bool loading: false
                // Huginn AI's suggestion as you type (grey, after the cursor; Tab takes it, Escape or typing drops it)
                property string ghost: ""
                property string ghostBuf: ""
                property int ghostAt: -1
                property int ghostJob: -1
                property int ghostRev: -1
                property string ghostLine: ""
                function dropGhost() { if (ghostJob >= 0) AI.stop(ghostJob); ghostJob = -1; ghost = ""; ghostBuf = "" }
                function askGhost() {
                    if (!win.aiInline || !v.visible || !edit.activeFocus || edit.selectedText !== "" || win.comp.length || v.extra.length || v.info.readOnly) return
                    var at = edit.cursorPosition, span = Backend.lineSpan(index, at)
                    if (/\S/.test(edit.getText(at, span[1]).replace(/[)\]}"';,]+$/, ""))) return   // (mid-line: only at its end)
                    var before = edit.getText(Math.max(0, at - 4000), at), after = edit.getText(at, Math.min(edit.length, at + 800))
                    if ((before + after).trim() === "") return
                    var excerpt = before + "<CURSOR>" + after
                    if (!demo && !AI.state.onThisComputer && Backend.project.codeExcerpt(v.path, v.allText(), excerpt) !== excerpt) return
                    dropGhost()
                    ghostAt = at; ghostRev = v.rev; ghostLine = edit.getText(span[0], at)
                    ghostJob = AI.ask("complete-code", excerpt, { lang: v.info.lang || "", limit: 160 })
                }
                function ghostReady() {
                    if (edit.cursorPosition !== ghostAt || v.rev !== ghostRev) { ghost = ""; return }
                    var g = AI.clean(ghostBuf).replace(/\s+$/, ""), typed = ghostLine
                    if (typed.trim() !== "" && g.indexOf(typed.trim()) === 0) g = g.substring(typed.trim().length)       // (it said the line again)
                    else if (typed !== "" && g.indexOf(typed) === 0) g = g.substring(typed.length)
                    ghost = g.replace(/^\n+/, typed.trim() === "" ? "" : "\n")
                }
                function acceptGhost() {
                    var g = ghost, at = ghostAt
                    dropGhost()
                    var why = Backend.project.checkRedactionEdit("", g)
                    if (why) { toast.say(why, true); return }
                    edit.insert(at, g); edit.cursorPosition = at + g.length
                }
                Timer { id: ghostTick; interval: 750; onTriggered: v.askGhost() }
                Connections { target: win.aiInline ? AI : null
                    function onChunk(id, piece) { if (id === v.ghostJob) v.ghostBuf += piece }
                    function onDone(id, why) { if (id !== v.ghostJob) return; v.ghostJob = -1; if (!why) v.ghostReady() } }
                property var marks: ({})
                property var probs: []
                // ---- folding: lines folded away take no room, so a line's row on screen is no longer its number
                property var hid: []                         // [[first, last]…] the runs of hidden lines, in order
                property var foldable: []                    // [[start, end]…] what could be folded
                readonly property int hidCount: { var n = 0; for (var k = 0; k < hid.length; k++) n += hid[k][1] - hid[k][0] + 1; return n }
                function row(line) { var r = line; for (var k = 0; k < hid.length && hid[k][0] <= line; k++) r -= Math.min(line, hid[k][1]) - hid[k][0] + 1; return r }
                function lineAt(row) { var l = row; for (var k = 0; k < hid.length && hid[k][0] <= l; k++) l += hid[k][1] - hid[k][0] + 1; return l }
                function isHidden(line) { for (var k = 0; k < hid.length; k++) if (line >= hid[k][0] && line <= hid[k][1]) return true; return false }
                function relayout() { edit.font.pixelSize = Backend.size + 1; edit.font.pixelSize = Qt.binding(function () { return Backend.size }) }     // (the text is laid out again: nothing lighter does it)
                function refold() {
                    hid = Backend.hiddenOf(index); relayout()
                    var lc = lineCol()
                    if (isHidden(lc[0])) { var k = lc[0]; while (k > 0 && isHidden(k)) k--; edit.cursorPosition = posOf(k + 1, 0) - 1 }     // the cursor never stays in what's folded
                }
                function foldHere(way) { var lc = lineCol(); if (way > 0) Backend.foldAt(index, lc[0]); else if (way < 0) Backend.unfoldAt(index, lc[0]); else Backend.toggleFold(index, lc[0]) }
                Timer { id: foldTick; interval: 350; onTriggered: { v.foldable = Backend.options.folding ? Backend.foldRanges(v.index) : []; if (v.hid.length) Backend.checkFolds(v.index) } }
                // the text was changed here (Code follows the document itself: nothing whole is copied for a key; colouring isn't a change)
                Connections { target: Backend; function onTyped(i) { if (i === v.index && !v.loading && !v.nbOn) v.typed() } }
                function farReady() { foldTick.restart(); stickyTick.restart(); if (visible) pairTick.restart() }
                function typed() {
                    if (snip && !multiBusy) snipShift(edit.length - snip.len)
                    if (!multiBusy && extra.length) extra = []
                    conflictTick.restart(); stickyTick.restart(); decoTick.restart(); foldTick.restart(); hintTick.restart(); semTick.restart(); lensTick.restart()
                    if (peekAt) peekAt = null
                    rev++
                    mmTick.restart(); if (mdShown) mdTick.restart(); if (shaderShown) shaderTick.restart()
                    if (win.finding) findTick.restart()
                    if (win.comp.length) filterOffer()
                    dropGhost(); if (win.aiInline) ghostTick.restart()
                    var c = edit.getText(Math.max(0, edit.cursorPosition - 1), edit.cursorPosition)
                    if (/[A-Za-z_.]/.test(c) || Backend.isTrigger(index, c)) suggestTimer.restart(); else if (!win.comp.length) suggestTimer.stop()
                }
                Timer { id: findTick; interval: 120; onTriggered: if (win.finding && v.index === Backend.current) win.refind() }
                // Markdown as it reads: its text is taken a moment after typing stops, and only while it's shown
                readonly property bool mdShown: win.mdPreview && info.lang === "Markdown" && visible
                readonly property bool shaderShown: win.shaderPreview && info.lang === "Godot Shader" && visible && !info.binary
                onShaderShownChanged: if (shaderShown) Backend.shader.compile(index)
                Timer { id: shaderTick; interval: 350; onTriggered: if (v.shaderShown) Backend.shader.compile(v.index) }
                property string mdCopy: ""                // (its own copy, taken while shown)
                onMdShownChanged: if (mdShown) mdCopy = edit.text
                Timer { id: mdTick; interval: 250; onTriggered: if (v.mdShown) v.mdCopy = edit.text }
                Connections { target: Backend
                    function onFolded(i) { if (i === v.index) v.refold() }
                    function onHinted(i, rows) { if (i === v.index) v.hints = rows }
                    function onPeeked(i, what) { if (i === v.index && v.visible) v.peekAt = what } }
                // ---- inlay hints (from the language's helper), gathered at the end of their lines
                property var hints: []
                property var peekAt: null                    // {path, name, line, first, text}: a definition shown here
                Timer { id: semTick; interval: 450; onTriggered: if (Backend.options.semantic && v.visible) Backend.semantic(v.index) }
                Connections { target: Backend; function onChanged() { if (v.visible && Backend.options.semantic) semTick.restart() } }
                Timer { id: hintTick; interval: 500; onTriggered: if (Backend.options.inlay && v.visible) Backend.inlayHints(v.index, v.topLine, v.lineAt(v.row(v.topLine) + Math.ceil(scroll.height / v.lh) + 2)) }
                readonly property var info: (index >= 0 && index < Backend.tabs.length && Backend.tabs[index]) || ({})
                // ---- a notebook (.ipynb) is shown as cells over its text; "As JSON" shows the text itself
                property bool rawNb: false
                readonly property bool nbOn: !!info.notebook && !rawNb
                onNbOnChanged: if (!nbOn && info.notebook) { Backend.nbFlush(index); reload() }      // (the text was changed through the cells: take it again)
                Loader { id: nbLoader; active: v.nbOn; anchors.fill: parent; z: 30
                    sourceComponent: NotebookView { tab: v.index; host: win; readOnly: !!v.info.readOnly; onWantsRaw: v.rawNb = true } }
                Seg { visible: !!v.info.notebook && v.rawNb; z: 31; anchors { right: parent.right; rightMargin: 120; top: parent.top; topMargin: 8 } text: "As a Notebook"; on: true; onClicked: v.rawNb = false }
                // (coloured as it arrives: the colouring is put on first, so the text is laid out once, not again after)
                function reload() { loading = true; var at = edit.cursorPosition; restyle(); if (!Backend.inStep(index)) edit.text = Backend.textOf(index); edit.cursorPosition = Math.min(at, edit.length); loading = false; hid = []; rev++; foldTick.restart(); hintTick.restart(); mmTick.restart(); refresh(); if (mdShown) mdCopy = edit.text }
                function restyle() { Backend.style(index, { doc: edit.textDocument, colours: win.colours() }) }
                readonly property string look: (win.themed ? win.vsTheme.name : "") + (win.codeDark ? "/dark" : "/light") + "/" + Backend.options.grammars       // another theme, or light to dark: colour the text again
                onLookChanged: if (!loading) restyle()
                function refresh() { marks = Backend.marksOf(index); probs = Backend.problemsOf(index); bps = Backend.breakpointsOf(index); bpm = Backend.breakpointMarks(index) }
                property var bpm: []                         // the breakpoints as drawn: [{line, kind, verified, condition, hit, log}]
                property var inl: []                         // while paused: the values beside the code ([{line, text}])
                property var lenses: []                      // CodeLens: [{line, title, key}] (▶ Run Test, the helper's)
                Connections { target: Backend; function onLensed(i, rows) { if (i === v.index) v.lenses = rows } }
                Connections { target: Backend; function onTestsChanged() { if (v.visible) lensTick.restart() } }
                Timer { id: lensTick; interval: 700; onTriggered: if (v.visible && Backend.options.lens) Backend.codeLenses(v.index); else v.lenses = [] }
                property var bpEdit: null                    // the breakpoint being edited in place: {line, mode ("condition", "hit", "log"), condition, hit, log}
                property var tipAnchor: null                 // a tip shown for where the pointer rests: {x, y, h} (else it's by the cursor)
                property string excHidden: ""                // the exception whose box was closed
                function inlineLine(line) { for (var k = 0; k < inl.length; k++) if (inl[k].line === line) return true; return false }
                function markAt(line) { for (var k = 0; k < bpm.length; k++) if (bpm[k].line === line) return bpm[k]; return null }
                function editBreakpoint(line, mode) { var m = markAt(line); bpEdit = { line: line, mode: mode || (m && m.log ? "log" : m && m.hit && !m.condition ? "hit" : "condition"),
                                                                                       condition: m ? m.condition : "", hit: m ? m.hit : "", log: m ? m.log : "" } }
                function breakpointMenu(line, p) {
                    var m = markAt(line), items = [], path = v.path
                    if (!m) items = [{ text: "Add Breakpoint", act: function () { Backend.toggleBreakpoint(v.index, line) } },
                                     { text: "Add Conditional Breakpoint…", act: function () { v.editBreakpoint(line, "condition") } },
                                     { text: "Add Logpoint…", act: function () { v.editBreakpoint(line, "log") } }]
                    else items = [{ text: "Edit Breakpoint…", act: function () { v.editBreakpoint(line) } },
                                  { text: m.kind === "off" ? "Enable Breakpoint" : "Disable Breakpoint", act: function () { Backend.enableBreakpoint(path, line, m.kind === "off") } },
                                  { text: "Remove Breakpoint", danger: true, act: function () { Backend.removeBreakpoint(path, line) } }]
                    if (win.dbg.state === "stopped") items.push({ text: "Run to Here", act: function () { Backend.runToCursor(v.index, line) } })
                    win.menuFor = { items: items, x: p.x, y: p.y } }
                function refreshInline() { inl = visible && win.dbg.state === "stopped" && Backend.options.inlineValues !== false ? Backend.inlineValuesOf(index) : [] }
                Connections { target: win.dbg; function onChanged() { v.refreshInline() } }
                // where things are: asked of the document (a long file's lines aren't listed again for each key)
                function posOf(line, col) { return Backend.posOf(index, line, col) }
                function charAt(p) { return p < 0 || p >= edit.length ? "" : edit.getText(p, p + 1) }
                function lineStartOf(p) { return Backend.lineSpan(index, p)[0] }
                function lineBefore(p) { return edit.getText(lineStartOf(p), p) }
                function focusEditor() { edit.forceActiveFocus() }
                function allText() { return edit.text }
                function cursor() { return edit.cursorPosition }
                function lines() { return edit.lineCount }
                function selected() { return edit.selectedText }
                function selRange() { return [edit.selectionStart, edit.selectionEnd] }
                function selectRange(a, b) { edit.select(a, b); scroll.follow(edit.positionToRectangle(a)) }
                function replaceRange(a, b, text) { edit.remove(a, b); edit.insert(a, text) }
                function lineCol() { return Backend.lineColOf(index, edit.cursorPosition) }
                function cursorTo(p) { edit.cursorPosition = p; edit.forceActiveFocus(); scroll.follow(edit.positionToRectangle(p)) }
                function goTo(line, col) { if (hid.length && isHidden(line)) Backend.unfoldAt(index, line); var p = posOf(line, col); edit.cursorPosition = p; edit.forceActiveFocus(); scroll.centreOn(edit.positionToRectangle(p)) }
                function suggest() { var lc = lineCol(); Backend.complete(index, lc[0], lc[1]) }
                function definition() { var lc = lineCol(); Backend.definition(index, lc[0], lc[1]) }
                function peek() { var lc = lineCol(); Backend.peek(index, lc[0], lc[1]) }
                function emmet() { var at = edit.cursorPosition, em = Backend.emmetAt(index, lineBefore(at))
                    if (em.body) startSnippet(at - em.back, at, em.body); else toast.say("There's no Emmet abbreviation before the cursor (it works in HTML and CSS).", true) }
                function hover() { var lc = lineCol(); Backend.hover(index, lc[0], lc[1]) }
                // ---- a number tweaked live (the game Forge runs): the number under the cursor in a script or shader
                property var tweakAt: null                     // {a, b, text, line} while there's one to tweak
                onTweakableChanged: tweakTick.restart()
                readonly property bool tweakable: !!Backend.game.state.running && (info.lang === "GDScript" || info.lang === "Godot Shader") && !info.readOnly
                function findTweak() {
                    if (!tweakable || edit.selectedText !== "") { tweakAt = null; return }
                    var at = edit.cursorPosition, ls = lineStartOf(at), rest = edit.getText(ls, Math.min(edit.length, ls + 500)), nl = rest.indexOf("\n")
                    var line = nl >= 0 ? rest.slice(0, nl) : rest, col = at - ls, rx = /\d[\d_]*(\.\d+)?([eE][+-]?\d+)?/g, m
                    var cut = line.indexOf(info.lang === "GDScript" ? "#" : "//")
                    while ((m = rx.exec(line)) !== null) {
                        var a = m.index, b = a + m[0].length
                        if (col < a || col > b) continue
                        if (a > 0 && /[A-Za-z_.]/.test(line.charAt(a - 1)) && !(line.charAt(a - 1) === "." && a > 1 && /\d/.test(line.charAt(a - 2)))) break
                        if (/[A-Za-z_]/.test(line.charAt(b))) break
                        if (cut >= 0 && cut < a) break
                        if ((line.slice(0, a).split('"').length - 1) % 2 === 1) break
                        var k = a - 1; while (k >= 0 && line.charAt(k) === " ") k--
                        if (k >= 0 && line.charAt(k) === "-") { var j = k - 1; while (j >= 0 && line.charAt(j) === " ") j--; if (j < 0 || "=(,[{:+-*/<>".indexOf(line.charAt(j)) >= 0 || /\breturn$/.test(line.slice(0, j + 1))) a = k }
                        tweakAt = { a: ls + a, b: ls + b, text: line.slice(a, b), line: lineCol()[0] }
                        return
                    }
                    tweakAt = null
                }
                Timer { id: tweakTick; interval: 120; onTriggered: v.findTweak() }
                Timer { id: tweakSend; interval: 220; onTriggered: v.sendTweak() }
                property string tweakSaid: ""
                function setTweak(text) { if (!tweakAt) return; edit.remove(tweakAt.a, tweakAt.b); edit.insert(tweakAt.a, text); tweakAt = { a: tweakAt.a, b: tweakAt.a + text.length, text: text, line: tweakAt.line }; if (!tweakSend.running) tweakSend.start() }
                function sendTweak() { if (tweakAt) { var got = Backend.game.tweak(index, tweakAt.line); tweakSaid = got } }
                function wordBefore() { var t = edit.getText(Math.max(0, edit.cursorPosition - 80), edit.cursorPosition); var m = /[A-Za-z_][A-Za-z0-9_]*$/.exec(t); return m ? m[0] : "" }
                function offer(items) { win.compAll = items; filterOffer() }
                // How well a suggestion matches what's typed: the same letters at its start, then in any case, then
                // its capitals or the parts of its name (gV, get_v: getValue, get_value), then the letters in order.
                function matchScore(label, p) {
                    if (!p) return 1
                    if (label.indexOf(p) === 0) return 4
                    var l = label.toLowerCase(), q = p.toLowerCase()
                    if (l.indexOf(q) === 0) return 3
                    if (l[0] !== q[0]) return 0
                    var heads = label.replace(/([a-z0-9])([A-Z])/g, "$1 $2").split(/[\s_]+/).map(function (w) { return w[0] ? w[0].toLowerCase() : "" }).join("")
                    if (heads.indexOf(q) === 0) return 2
                    var at = 0
                    for (var n = 0; n < q.length; n++) { at = l.indexOf(q[n], at); if (at < 0) return 0; at++ }
                    return 1
                }
                function filterOffer() {
                    var p = wordBefore(), scored = []
                    for (var k = 0; k < win.compAll.length; k++) {
                        var it = win.compAll[k], m = matchScore(it.label, p)
                        if (m <= 0) continue
                        // likeliest first: how well it matches, then picked lately, used near here and often in this file,
                        // the language server's own order, and shorter before longer when all else is even
                        var s = m * 10 + (it.recent || 0) * 6 + (it.near !== undefined && it.near < 1e6 ? 3 / (1 + it.near / 25) : 0)
                                + Math.min(3, Math.log(1 + (it.freq || 0))) - (it.rank || 0) * 0.01 - it.label.length * 0.02 + (it.snippet ? 0.5 : 0)
                        scored.push([s, k, it])
                    }
                    scored.sort(function (a, b) { return b[0] - a[0] || a[1] - b[1] })
                    var out = scored.slice(0, 50).map(function (x) { return x[2] })
                    if (out.length === 1 && out[0].label === p) out = []
                    win.compPrefix = p; win.comp = out; win.compAt = 0
                }
                function accept(item) {
                    var p = win.compPrefix, at = edit.cursorPosition
                    Backend.picked(item.label)
                    win.comp = []; win.compAll = []
                    if (item.snippet) startSnippet(at - p.length, at, item.snippet)
                    else { edit.remove(at - p.length, at); edit.insert(at - p.length, item.insert) }
                    if (item.key !== undefined) Backend.completionPicked(index, item.key)    // (what it brings: an import, an #include)
                }
                // ---- snippets: places to type, Tab to the next
                property var snip: null                    // {stops: [[a, b]…], same: [[[a, b]…]…], k, len}
                function startSnippet(from, to, body) {
                    var ind = /^[ \t]*/.exec(lineBefore(from))[0]
                    var x = Backend.expandSnippet(index, body, ind)
                    v.multiBusy = true
                    edit.remove(from, to); edit.insert(from, x.text)
                    v.multiBusy = false
                    var stops = x.stops.map(function (r) { return [r[0] + from, r[1] + from] })
                    var same = x.same.map(function (l) { return l.map(function (r) { return [r[0] + from, r[1] + from] }) })
                    snip = stops.length > 1 ? { stops: stops, same: same, k: 0, len: edit.length } : null
                    edit.select(stops[0][0], stops[0][1])
                }
                function checkSnip() { if (!snip) return; var r = snip.stops[snip.k]; if (edit.cursorPosition < r[0] || edit.cursorPosition > r[1]) snip = null }
                function snipShift(delta) {                // the text changed by delta at the current stop
                    if (!snip) return
                    var cur = snip.stops[snip.k], at = cur[0], out = { stops: [], same: [], k: snip.k, len: edit.length }
                    function mv(r) { return r[0] > at || (r[0] === at && r !== cur && r[1] > cur[1]) ? [r[0] + delta, r[1] + delta] : r }
                    for (var n = 0; n < snip.stops.length; n++) {
                        var r = snip.stops[n]
                        out.stops.push(n === snip.k ? [r[0], Math.max(r[0], r[1] + delta)] : (r[0] > at ? [r[0] + delta, r[1] + delta] : r))
                        out.same.push(snip.same[n].map(function (q) { return q[0] > at ? [q[0] + delta, q[1] + delta] : q }))
                    }
                    snip = out
                }
                function nextStop() {
                    var cur = snip.stops[snip.k], typed = edit.getText(cur[0], cur[1]), mirrors = snip.same[snip.k]
                    if (mirrors.length) {                  // the same name again: write what was typed there too
                        var edits = mirrors.map(function (r) { return [r[0], r[1], typed] }), was = snip
                        v.multiBusy = true; Backend.multiEdit(index, edits, false); v.multiBusy = false
                        var out = { stops: [], same: [], k: was.k, len: edit.length }
                        function moved(r) { var d = 0; for (var e = 0; e < mirrors.length; e++) if (mirrors[e][0] < r[0]) d += typed.length - (mirrors[e][1] - mirrors[e][0]); return [r[0] + d, r[1] + d] }
                        for (var n = 0; n < was.stops.length; n++) { out.stops.push(moved(was.stops[n])); out.same.push(n === was.k ? [] : was.same[n].map(moved)) }
                        snip = out
                    }
                    snip.k++
                    var r = snip.stops[snip.k]
                    if (snip.k >= snip.stops.length - 1) { snip = null; if (r[1] > r[0]) edit.select(r[0], r[1]); else edit.cursorPosition = r[0]; return }
                    snip = { stops: snip.stops, same: snip.same, k: snip.k, len: edit.length }
                    edit.select(r[0], r[1])
                }
                // ---- the selection grown (Shift+Alt+Right) and shrunk back (Shift+Alt+Left), as VS Code's smart select:
                // the helper's own ranges where it has them (the expression, the statement, the block…), else word → name
                // with its dots → a string's inside → the string → a bracket's inside → with the brackets → the line →
                // the block (and the line that opens it) → everything
                property var growStack: []
                property var grownTo: null
                property var growAsk: null                 // [from, to] while the helper is asked
                function growTo(r, a, b) { growStack = growStack.concat([[a, b]]); grownTo = [r[0], r[1]]; edit.select(r[0], r[1]) }
                function growSel(more) {
                    var a = edit.selectionStart, b = edit.selectionEnd
                    if (!grownTo || grownTo[0] !== a || grownTo[1] !== b) growStack = []
                    if (!more) { if (!growStack.length) return; var back = growStack[growStack.length - 1]; growStack = growStack.slice(0, -1)
                                 grownTo = [back[0], back[1]]; edit.select(back[0], back[1]); return }
                    if (Backend.helperCan(index, "selection")) { growAsk = [a, b]; var lc = Backend.lineColOf(index, a); Backend.askSelectionRanges(index, lc[0], lc[1]); return }
                    growLocal(a, b) }
                Connections { target: Backend
                    function onSelectionRanges(i, ranges) {
                        if (i !== v.index || !v.growAsk) return
                        var a = v.growAsk[0], b = v.growAsk[1]; v.growAsk = null
                        for (var k = 0; k < ranges.length; k++) { var s = v.posOf(ranges[k][0], ranges[k][1]), e = v.posOf(ranges[k][2], ranges[k][3])
                            if (s <= a && e >= b && (s < a || e > b)) { v.growTo([s, e], a, b); return } }
                        v.growLocal(a, b) } }
                function growLocal(a, b) {
                    var lo = Math.max(0, a - 20000), hi = Math.min(edit.length, b + 20000), t = edit.getText(lo, hi), A = a - lo, B = b - lo, best = null
                    function add(s, e) { if (s <= A && e >= B && (s < A || e > B) && (!best || e - s < best[1] - best[0])) best = [s, e] }
                    var s = A, e = B
                    while (s > 0 && /\w/.test(t.charAt(s - 1))) s--; while (e < t.length && /\w/.test(t.charAt(e))) e++; add(s, e)
                    while (s > 0 && /[\w.]/.test(t.charAt(s - 1))) s--; while (e < t.length && /[\w.]/.test(t.charAt(e))) e++; add(s, e)
                    var ls = t.lastIndexOf("\n", A - 1) + 1, le = t.indexOf("\n", B); if (le < 0) le = t.length
                    var quotes = "\"'`"
                    for (var qi = 0; qi < 3; qi++) {                      // a string on this line around the selection
                        var q = quotes.charAt(qi), open = -1
                        for (var k = ls; k < le; k++) if (t.charAt(k) === q && t.charAt(k - 1) !== "\\") {
                            if (open < 0) open = k; else { if (open < A && k >= B) { add(open + 1, k); add(open, k + 1) } open = -1 } } }
                    var depth = 0, opener = -1                            // the brackets around it
                    for (k = A - 1; k >= 0; k--) { var c = t.charAt(k); if (")]}".indexOf(c) >= 0) depth++; else if ("([{".indexOf(c) >= 0) { if (!depth) { opener = k; break } depth-- } }
                    if (opener >= 0) {
                        depth = 0; var closer = -1
                        for (k = B; k < t.length; k++) { c = t.charAt(k); if ("([{".indexOf(c) >= 0) depth++; else if (")]}".indexOf(c) >= 0) { if (!depth) { closer = k; break } depth-- } }
                        if (closer >= 0) { var is = opener + 1, ie = closer; while (is < ie && /\s/.test(t.charAt(is))) is++; while (ie > is && /\s/.test(t.charAt(ie - 1))) ie--
                            add(is, ie); add(opener + 1, closer); add(opener, closer + 1) } }
                    var ts = ls; while (ts < le && /[ \t]/.test(t.charAt(ts))) ts++
                    var lastEnd = t.indexOf("\n", Math.max(B - 1, A)); if (lastEnd < 0) lastEnd = t.length
                    add(ts, Math.max(le, lastEnd))
                    function ind(st) { var n = 0; while (st + n < t.length && (t.charAt(st + n) === " " || t.charAt(st + n) === "\t")) n++; return n }
                    function blank(st) { var en = t.indexOf("\n", st); return t.substring(st, en < 0 ? t.length : en).trim() === "" }
                    var deep = ind(ls), bs = ls, be = Math.max(le, lastEnd)           // the block: the lines around at least as deep
                    while (bs > 0) { var ps = t.lastIndexOf("\n", bs - 2) + 1; if (!blank(ps) && ind(ps) < deep) break; bs = ps }
                    while (be < t.length) { var ns = be + 1, ne = t.indexOf("\n", ns); if (ne < 0) ne = t.length; if (!blank(ns) && ind(ns) < deep) break; be = ne }
                    while (bs < ls && blank(bs)) bs = t.indexOf("\n", bs) + 1
                    add(bs + ind(bs), be)
                    if (bs > 0) { var hs = t.lastIndexOf("\n", bs - 2) + 1; add(hs + ind(hs), be) }     // with the line that opens it
                    if (lo === 0 && hi === edit.length) add(0, t.length)
                    if (best) growTo([lo + best[0], lo + best[1]], a, b) }
                // ---- a box of text: Shift+Alt+drag (or the middle button) puts a selection on each line, between the same
                // two places across (each line's own characters under the pointer: tabs line up as shown)
                function boxTo(x1, y1, x2, y2) {
                    var l1 = lineAt(Math.max(0, Math.floor(y1 / lh))), l2 = lineAt(Math.max(0, Math.floor(y2 / lh))), out = [], last = Backend.lineColOf(index, edit.length)[0]
                    l1 = Math.min(l1, last); l2 = Math.min(l2, last)
                    var step = l2 >= l1 ? 1 : -1
                    for (var L = l1; L !== l2 + step; L += step) {
                        if (hid.length && isHidden(L)) continue
                        var y = row(L) * lh + lh / 2, a = edit.positionAt(x1, y), p = edit.positionAt(x2, y)
                        if (L === l2) { multiBusy = true; edit.select(a, p); multiBusy = false } else out.push({ a: a, p: p }) }
                    extra = out }
                // ---- more than one cursor
                property var extra: []                     // [{a, p}]: where each extra selection starts, and its caret
                property bool multiBusy: false
                function anchorOf() { return edit.cursorPosition === edit.selectionStart ? edit.selectionEnd : edit.selectionStart }
                function allCursors() { return [{ a: anchorOf(), p: edit.cursorPosition, main: true }].concat(extra.map(function (c) { return { a: c.a, p: c.p, main: false } })) }
                function wordBounds(at) { var lo = Math.max(0, at - 256), t = edit.getText(lo, Math.min(edit.length, at + 256)), s = at - lo, e = at - lo
                    while (s > 0 && /\w/.test(t.charAt(s - 1))) s--; while (e < t.length && /\w/.test(t.charAt(e))) e++; return [s + lo, e + lo] }
                function taken(a, b) { return allCursors().some(function (c) { return Math.min(c.a, c.p) === a && Math.max(c.a, c.p) === b }) }
                function addNext() {
                    if (edit.selectionStart === edit.selectionEnd && !extra.length) { var w = wordBounds(edit.cursorPosition); if (w[1] > w[0]) edit.select(w[0], w[1]); return }
                    var word = edit.getText(edit.selectionStart, edit.selectionEnd); if (!word) return
                    var last = extra.length ? extra[extra.length - 1] : { a: edit.selectionStart, p: edit.selectionEnd }, t = edit.text
                    var from = Math.max(last.a, last.p), k = t.indexOf(word, from)
                    if (k < 0) k = t.indexOf(word)
                    while (k >= 0 && taken(k, k + word.length)) { k = t.indexOf(word, k + 1); if (k < 0) break }
                    if (k < 0) { toast.say("No more of “" + word + "”", false); return }
                    extra = extra.concat([{ a: k, p: k + word.length }]); scroll.follow(edit.positionToRectangle(k))
                }
                function selectEvery() {
                    if (edit.selectionStart === edit.selectionEnd) { var w = wordBounds(edit.cursorPosition); if (w[1] <= w[0]) return; edit.select(w[0], w[1]) }
                    var word = edit.getText(edit.selectionStart, edit.selectionEnd), t = edit.text, out = []
                    for (var k = t.indexOf(word); k >= 0; k = t.indexOf(word, k + word.length)) if (k !== edit.selectionStart) out.push({ a: k, p: k + word.length })
                    extra = out
                    toast.say((out.length + 1) + " cursors", false)
                }
                function addVertical(dir) {
                    var cs = allCursors(), ref = cs.reduce(function (b, c) { return dir > 0 ? (c.p > b.p ? c : b) : (c.p < b.p ? c : b) })
                    var lc = Backend.lineColOf(index, ref.p), to = lc[0] + dir
                    if (to < 0 || to > Backend.lineColOf(index, edit.length)[0]) return
                    var s = posOf(to, 0), p = Math.min(s + lc[1], Backend.lineSpan(index, s)[1])
                    extra = extra.concat([{ a: p, p: p }])
                }
                property bool typing: false                // the last multi-cursor change was letters: the next joins its undo step
                function typeAll(fn, letters) {   // fn(cursor) -> [from, to, text, caret offset from `from` after]
                    var cs = allCursors().slice().sort(function (x, y) { return Math.min(x.a, x.p) - Math.min(y.a, y.p) }), edits = [], shift = 0, next = [], main = 0
                    for (var n = 0; n < cs.length; n++) {
                        var r = fn(cs[n]); if (!r) { next.push({ a: cs[n].p + shift, p: cs[n].p + shift, main: cs[n].main }); continue }
                        edits.push([r[0], r[1], r[2]])
                        var at = r[0] + shift + r[3]
                        next.push({ a: at, p: at, main: cs[n].main })
                        shift += r[2].length - (r[1] - r[0])
                    }
                    multiBusy = true
                    if (edits.length) Backend.multiEdit(index, edits, !!letters && typing)
                    typing = !!letters
                    var others = []
                    for (var m = 0; m < next.length; m++) if (next[m].main) main = next[m].p; else others.push({ a: next[m].a, p: next[m].p })
                    edit.cursorPosition = main
                    extra = others
                    multiBusy = false
                }
                function moveAll(fn, keep) {   // fn(position) -> new position; keep: extend the selections
                    var cs = allCursors(), others = []
                    typing = false
                    for (var n = 0; n < cs.length; n++) {
                        var to = fn(cs[n].p, cs[n])
                        if (cs[n].main) { multiBusy = true; if (keep) edit.select(cs[n].a, to); else edit.cursorPosition = to; if (keep && to < cs[n].a) edit.select(cs[n].a, to); multiBusy = false }
                        else others.push({ a: keep ? cs[n].a : to, p: to })
                    }
                    extra = others
                }
                function multiKey(e) {   // a key with more than one cursor: true when dealt with
                    var shift = (e.modifiers & Qt.ShiftModifier), len = edit.length
                    function sel(c) { return [Math.min(c.a, c.p), Math.max(c.a, c.p)] }
                    function lineOf(p) { return Backend.lineSpan(index, p) }
                    if (e.key === Qt.Key_Escape) { extra = []; return true }
                    if (e.key === Qt.Key_Backspace) { typeAll(function (c) { var r = sel(c); if (r[1] > r[0]) return [r[0], r[1], "", 0]; return c.p > 0 ? [c.p - 1, c.p, "", 0] : null }); return true }
                    if (e.key === Qt.Key_Delete) { typeAll(function (c) { var r = sel(c); if (r[1] > r[0]) return [r[0], r[1], "", 0]; return c.p < len ? [c.p, c.p + 1, "", 0] : null }); return true }
                    if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { typeAll(function (c) { var r = sel(c), ind = /^[ \t]*/.exec(edit.getText(lineOf(r[0])[0], r[0]))[0]; return [r[0], r[1], "\n" + ind, 1 + ind.length] }); return true }
                    if (e.key === Qt.Key_Tab) { typeAll(function (c) { var r = sel(c); return [r[0], r[1], win.unit, win.unit.length] }); return true }
                    if (e.key === Qt.Key_Left) { moveAll(function (p, c) { var r = sel(c); return !shift && r[1] > r[0] ? r[0] : Math.max(0, p - 1) }, shift); return true }
                    if (e.key === Qt.Key_Right) { moveAll(function (p, c) { var r = sel(c); return !shift && r[1] > r[0] ? r[1] : Math.min(len, p + 1) }, shift); return true }
                    if (e.key === Qt.Key_Home) { moveAll(function (p) { var l = lineOf(p), ind = /^[ \t]*/.exec(edit.getText(l[0], l[1]))[0].length; return p === l[0] + ind ? l[0] : l[0] + ind }, shift); return true }
                    if (e.key === Qt.Key_End) { moveAll(function (p) { return lineOf(p)[1] }, shift); return true }
                    if (e.key === Qt.Key_Up || e.key === Qt.Key_Down || e.key === Qt.Key_PageUp || e.key === Qt.Key_PageDown) { extra = []; return false }
                    if (e.text.length === 1 && !(e.modifiers & Qt.ControlModifier) && e.text >= " ") {
                        var ch = e.text; typeAll(function (c) { var r = sel(c); return [r[0], r[1], ch, ch.length] }, /\w/.test(ch)); return true }
                    return false
                }
                // ---- what the call wants; what can be fixed
                function fixHere() { var lc = lineCol(); win.fixMenu = null; Backend.quickFixes(index, lc[0], lc[1]) }
                function askSignature() { var lc = lineCol(); Backend.signatureAt(index, lc[0], lc[1]) }
                // the bracket by the cursor and the one that closes (or opens) it
                property var pair: []
                function findPair() {
                    var at = edit.cursorPosition, lo = Math.max(0, at - 20002), t = edit.getText(lo, Math.min(edit.length, at + 20002)), opens = "([{", shuts = ")]}", k = -1
                    at -= lo                                         // (only as far as is looked: 20,000 characters either way)
                    if (at > 0 && (opens + shuts).indexOf(t[at - 1]) >= 0) k = at - 1
                    else if (at < t.length && (opens + shuts).indexOf(t[at]) >= 0) k = at
                    if (k < 0 || edit.selectedText !== "") { if (pair.length) pair = []; return }
                    var c = t[k], o = opens.indexOf(c), fwd = o >= 0, mine = fwd ? c : opens[shuts.indexOf(c)], other = fwd ? shuts[o] : shuts[opens.indexOf(mine)], depth = 0
                    for (var j = k + (fwd ? 1 : -1), n = 0; j >= 0 && j < t.length && n < 20000; j += fwd ? 1 : -1, n++) {
                        if (t[j] === c) depth++
                        else if (t[j] === (fwd ? other : mine)) { if (depth === 0) { pair = [k + lo, j + lo]; return } depth-- }
                    }
                    k += lo
                    pair = [k]                                       // (nothing closes it: just the one, in red)
                }
                Timer { id: pairTick; interval: 40; onTriggered: { v.findPair(); if (v.visible) win.crumbs = Backend.crumbsAt(v.index, win.curLine - 1) } }
                // is the cursor inside a call's brackets? (a rough look back, enough to know when the signature tip should go)
                function inCall() {
                    var lo = Math.max(0, edit.cursorPosition - 3001), t = edit.getText(lo, edit.cursorPosition), depth = 0
                    for (var k = t.length - 1, stop = Math.max(0, k - 3000); k >= stop; k--) {
                        var c = t[k]
                        if (c === ")" || c === "]" || c === "}") depth++
                        else if (c === "(" || c === "[" || c === "{") { if (depth === 0) return c === "("; depth-- }
                    }
                    return false
                }
                // ---- merge conflicts
                property var conflicts: []
                Timer { id: conflictTick; interval: 300; onTriggered: v.conflicts = Backend.conflictsOf(v.index) }
                // ---- sticky scroll: the lines that open the scopes at the top of the view
                property var sticky: []
                readonly property real lh: Math.max(1, edit.cursorRectangle.height)          // (a line's height: bindings use this, so moving the cursor doesn't stir them)
                readonly property int firstRow: Math.max(0, Math.floor((scroll.contentY - edit.y) / lh) - 2)
                readonly property int rowsShown: Math.ceil(scroll.height / lh) + 5
                readonly property var shownLines: {          // the lines on the rows in view (folded ones left out), first to last
                    var out = [], h = hid, at = 0, line = lineAt(firstRow), last = Math.min(edit.lineCount, firstRow + rowsShown)
                    while (at < h.length && h[at][1] < line) at++
                    for (var r = firstRow; r < last; r++) { while (at < h.length && line >= h[at][0]) { line = h[at][1] + 1; at++ } out.push(line); line++ }
                    return out }
                readonly property var foldsShown: {          // the folds that start on a line in view (the list is in order: found by halving)
                    var f = foldable, a = lineAt(firstRow), b = lineAt(firstRow + rowsShown), lo = 0, hi = f.length
                    while (lo < hi) { var mid = (lo + hi) >> 1; if (f[mid][0] < a) lo = mid + 1; else hi = mid }
                    var out = []
                    for (var k = lo; k < f.length && f[k][0] <= b; k++) if (!isHidden(f[k][0])) out.push(f[k])
                    return out }
                readonly property var markKeys: Object.keys(marks)
                readonly property var marksShown: {          // Git's marks: all of a few, or those in view of many
                    if (markKeys.length < 400) return markKeys
                    var out = [], m = marks, a = lineAt(firstRow), b = lineAt(firstRow + rowsShown) + 1
                    for (var n = a; n <= b; n++) if (m[n] !== undefined) out.push(String(n))
                    return out }
                readonly property int topLine: lineAt(Math.max(0, Math.floor((scroll.contentY - edit.y + 2) / v.lh)))
                onContentYChanged: { stickyTick.restart(); decoTick.restart(); hintTick.restart() }
                readonly property real contentY: scroll.contentY
                onTopLineChanged: stickyTick.restart()
                Timer { id: stickyTick; interval: 60
                    onTriggered: {
                        v.sticky = v.topLine > 0 && !Backend.wrap && Backend.options.sticky ? Backend.stickyAt(v.index, v.topLine) : [] } }
                function lineRange() {   // the first and last line of the selection (or the cursor's line)
                    var a = edit.selectionStart, b = edit.selectionEnd
                    return [lineStartOf(a), Backend.lineSpan(index, b > a && charAt(b - 1) === "\n" ? b - 1 : b)[1]]
                }
                function rewriteLines(fn) {
                    var r = lineRange(), old = edit.getText(r[0], r[1]), parts = old.split("\n"), now = fn(parts).join("\n")
                    if (now === old) return
                    edit.remove(r[0], r[1]); edit.insert(r[0], now); edit.select(r[0], r[0] + now.length)
                }
                function indent(out) {
                    rewriteLines(function (ls) { return ls.map(function (l) {
                        if (!out) return l.length ? win.unit + l : l
                        if (l.indexOf(win.unit) === 0) return l.substring(win.unit.length)
                        return l.replace(/^(\t| {1,4})/, "") }) })
                }
                // whole lines at a time (worked out by the backend, made here so Undo takes them back)
                function lineCmd(how) {
                    var r = Backend.lineEdit(v.index, edit.selectionStart, edit.selectionEnd, how)
                    if (r.at === undefined) return
                    if (r.end > r.at) edit.remove(r.at, r.end)
                    if (r.text !== "") edit.insert(r.at, r.text)
                    if (r.a === r.b) edit.cursorPosition = r.a; else edit.select(r.a, r.b)
                }
                function goChange(way) {
                    var n = Backend.changeNear(v.index, v.lineCol()[0], way)
                    if (n < 0) toast.say("Nothing in this file has changed since the last commit.", false); else v.goTo(n, 0)
                }
                function putBack() {
                    var r = Backend.putBack(v.index, v.lineCol()[0])
                    if (r.at === undefined) { toast.say("This line is as it was at the last commit.", false); return }
                    if (r.end > r.at) edit.remove(r.at, r.end)
                    if (r.text !== "") edit.insert(r.at, r.text)
                    v.goTo(r.line, 0)
                }
                function toggleComment() {
                    var c = Backend.status.comment
                    if (!c) { var b = Backend.status.block; if (b && b.length === 2 && edit.selectedText) { var a = edit.selectionStart, t = edit.selectedText; edit.remove(a, edit.selectionEnd); edit.insert(a, b[0] + " " + t + " " + b[1]) } return }
                    rewriteLines(function (ls) {
                        var filled = ls.filter(function (l) { return l.trim().length > 0 })
                        var all = filled.length > 0 && filled.every(function (l) { return l.trim().indexOf(c) === 0 })
                        var ind = Math.min.apply(null, filled.map(function (l) { return /^[ \t]*/.exec(l)[0].length }).concat([9999]))
                        return ls.map(function (l) {
                            if (!l.trim().length) return l
                            if (all) return l.replace(new RegExp("^([ \\t]*)" + c.replace(/[.*+?^${}()|[\]\\\/]/g, "\\$&") + " ?"), "$1")
                            return l.substring(0, ind) + c + " " + l.substring(ind) }) })
                }
                Component.onCompleted: { reload(); conflictTick.start()
                    var at = Backend.placeOf(index)                   // back to where the cursor was the last time this file was open
                    if (at > 0 && at <= edit.length) { edit.cursorPosition = at; Qt.callLater(function () { scroll.centreOn(edit.cursorRectangle) }) }
                    decoTick.restart() }
                // ---- the word under the cursor wherever else it is in view, and a faint line down each level of indentation
                property var occ: ({ len: 0, at: [] })
                property int hlTicket: 0                       // each asking of the helper for the name's uses; only the latest answer counts
                Connections { target: Backend; function onHighlighted(i, t, ranges) {
                    if (i !== v.index || t !== v.hlTicket || !Backend.options.occurrences || ranges.length < 2) return
                    for (var k = 1; k < ranges.length; k++) if (ranges[k][1] !== ranges[0][1]) return
                    v.occ = { len: ranges[0][1], at: ranges.map(function (r) { return r[0] }) } } }
                property var guides: []
                Timer { id: placeTick; interval: 900; onTriggered: Backend.setPlace(v.index, edit.cursorPosition) }
                Timer { id: decoTick; interval: 90; onTriggered: v.decorate() }
                onVisibleChanged: { if (visible) { decoTick.restart(); lensTick.restart() } refreshInline() }
                onHeightChanged: decoTick.restart()
                Connections { target: Backend; function onChanged() { if (v.visible && (!Backend.options.guides && v.guides.length || !Backend.options.occurrences && v.occ.at.length || Backend.options.guides && !v.guides.length)) decoTick.restart() } }
                function decorate() {
                    if (!visible || info.binary) return
                    var lh = v.lh, top = Math.max(0, scroll.contentY - edit.y)
                    var a = edit.positionAt(0, top), b = edit.positionAt(100000, top + scroll.height + lh)
                    if (b - a > 60000) b = a + 60000                   // (a screenful of very long lines: enough is enough)
                    var t = edit.getText(a, b), found = [], word = ""
                    if (Backend.options.occurrences && !extra.length) {
                        var sel = edit.selectedText
                        if (sel.length) { if (/^\w{2,64}$/.test(sel)) word = sel }
                        else { var c = edit.cursorPosition, near = edit.getText(Math.max(0, c - 64), Math.min(edit.length, c + 64)), k = Math.min(64, c)
                            var l = /\w*$/.exec(near.slice(0, k))[0], r = /^\w*/.exec(near.slice(k))[0]
                            if (l.length + r.length >= 2 && l.length + r.length <= 64) word = l + r }
                        if (word && !/^\d+$/.test(word)) { var re = new RegExp("\\b" + word + "\\b", "g"), m
                            while ((m = re.exec(t)) !== null && found.length < 300) found.push(a + m.index) }
                        if (found.length < 2) found = [] }
                    occ = { len: word.length, at: found }
                    if (word && !edit.selectedText.length && Backend.helperCan(index, "highlight")) {     // the helper's own: the same name, not the same spelling
                        var hc = lineCol(); Backend.highlights(index, hc[0], hc[1], ++hlTicket) }
                    var out = []
                    if (Backend.options.guides && !Backend.wrap) {
                        var lines = t.split("\n"), first = Math.round(edit.positionToRectangle(a).y / lh), tw = win.tabW
                        var unit = win.unit === "\t" ? tw : Math.max(1, win.unit.length), ind = [], i, j
                        for (i = 0; i < lines.length; i++) { var s = lines[i], col = 0, blank = true
                            for (j = 0; j < s.length; j++) { var ch = s.charAt(j); if (ch === " ") col++; else if (ch === "\t") col += tw - col % tw; else { blank = false; break } }
                            ind.push(blank ? -1 : col) }
                        for (i = 0; i < ind.length; i++) if (ind[i] < 0) {      // an empty line carries on the lines either side of it
                            var p = i - 1, n = i + 1; while (n < ind.length && ind[n] < 0) n++
                            var before = p >= 0 ? ind[p] : 0, after = n < ind.length ? ind[n] : 0, both = Math.min(before, after)
                            for (j = i; j < n; j++) ind[j] = both; i = n - 1 }
                        var open = {}
                        for (i = 0; i <= ind.length; i++) { var depth = i < ind.length ? Math.ceil(ind[i] / unit) : 0
                            for (var key in open) if (Number(key) >= depth) { out.push({ col: Number(key) * unit, from: first + open[key], to: first + i - 1 }); delete open[key] }
                            for (j = 0; j < depth && j < 24; j++) if (open[j] === undefined) open[j] = i } }
                    guides = out }
                Connections { target: Backend; function onChanged() { if (!v.loading) { v.marks = Backend.marksOf(v.index); v.probs = Backend.problemsOf(v.index); v.bps = Backend.breakpointsOf(v.index); v.bpm = Backend.breakpointMarks(v.index) } } }
                Connections { target: win.dbg; function onChanged() { v.bps = Backend.breakpointsOf(v.index); v.bpm = Backend.breakpointMarks(v.index) } }

                Text { visible: !!v.info.binary; anchors.centerIn: parent; width: 360; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; color: Theme.t.text_secondary; text: v.info.why || "" }
                // the minimap: the whole file small, with the part on screen marked; click or drag to go there
                Item { id: mm; visible: Backend.minimap && !v.info.binary && edit.lineCount > 40 && v.width > 520
                    anchors { right: parent.right; top: parent.top; bottom: parent.bottom; rightMargin: 8; topMargin: 10; bottomMargin: 10 } width: 92
                    property int ver: 0
                    Timer { id: mmTick; interval: 700; onTriggered: mm.ver++ }
                    readonly property real full: edit.lineCount * 2
                    readonly property real k: Math.min(1, height / Math.max(1, full))
                    Image { id: mmImg; width: parent.width; height: mm.full * mm.k; fillMode: Image.Stretch; smooth: true; cache: false; asynchronous: true
                        source: mm.visible ? "image://minimap/" + v.index + "/" + mm.ver : "" }
                    Rectangle { width: parent.width; radius: 3; color: Qt.alpha(Theme.t.accent, 0.14); border.width: 1; border.color: Qt.alpha(Theme.t.accent, 0.4)
                        y: scroll.contentHeight > 0 ? scroll.contentY / scroll.contentHeight * mmImg.height : 0
                        height: Math.max(12, scroll.contentHeight > 0 ? Math.min(1, scroll.height / scroll.contentHeight) * mmImg.height : 0) }
                    MouseArea { width: parent.width; height: mmImg.height; cursorShape: Qt.PointingHandCursor
                        function go(y) { scroll.contentY = Math.max(0, Math.min(scroll.contentHeight - scroll.height, y / Math.max(1, mmImg.height) * scroll.contentHeight - scroll.height / 2)) }
                        onPressed: function (m) { go(m.y) } onPositionChanged: function (m) { go(m.y) } } }
                Rectangle { id: cutBar; objectName: "cutBar"; visible: !!v.info.cut && !v.info.binary; z: 5
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 2 } height: cutRow.height + 16; radius: 8
                    color: win.glass; border.width: 1; border.color: win.glassLine
                    Row { id: cutRow; x: 12; anchors.verticalCenter: parent.verticalCenter; spacing: 10; width: parent.width - 24
                        Text { width: parent.width - cutFmt.width - cutWhole.width - 20; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.WordWrap
                            color: Theme.t.text_secondary; font.pixelSize: 12; textFormat: Text.PlainText
                            text: "A line here is " + Number(v.info.longest || 0).toLocaleString(Qt.locale(), "f", 0) + " characters long, so long lines are cut short and the file "
                                  + "is read-only. Editing it whole is slow: each key can take a second or more." }
                        Btn { id: cutFmt; objectName: "cutFormat"; visible: v.info.lang === "JSON"; primary: true; text: "Format It"
                            onClicked: { var why = Backend.formatLong(v.index); toast.say(why || "Laid out a value to a line: save to keep it.", !!why) } }
                        Btn { id: cutWhole; objectName: "cutWhole"; text: "Open It Whole"; onClicked: Backend.showWhole(v.index) } } }
                Flickable { id: scroll; objectName: "codeScroll"; visible: !v.info.binary; anchors { fill: parent; margins: 2; topMargin: cutBar.visible ? cutBar.height + 6 : 2; bottomMargin: findBar.visible && v.visible ? 0 : 2; rightMargin: (win.mdPreview && v.info.lang === "Markdown") || v.shaderShown ? v.width / 2 + 4 : mm.visible ? 104 : 2 } clip: true; boundsBehavior: Flickable.StopAtBounds
                    contentWidth: Backend.wrap ? width : Math.max(width, edit.x + edit.contentWidth + 60); contentHeight: edit.height + height * 0.5
                    function follow(r) {
                        if (r.y + edit.y - 10 < contentY) contentY = Math.max(0, r.y + edit.y - 10); else if (r.y + edit.y + r.height + 40 > contentY + height) contentY = r.y + edit.y + r.height + 40 - height
                        if (Backend.wrap) return
                        var x = edit.x + r.x; if (x - 60 < contentX) contentX = Math.max(0, x - 60); else if (x + 40 > contentX + width) contentX = x + 40 - width }
                    function centreOn(r) { contentY = Math.max(0, Math.min(contentHeight - height, r.y + edit.y - height / 3)); follow(r) }
                    // blame: who changed each line (Ctrl+Alt+B); click one to see that commit
                    Rectangle { id: blameCol; objectName: "blameCol"; visible: win.blameOn && v.blameRows.length > 0 && !Backend.wrap; z: 4; x: scroll.contentX + scroll.width - width - 6; y: edit.y; width: 230
                        height: edit.height; color: Theme.t.dark ? "#E6111317" : "#EEF6F7F9"; radius: 6
                        Text { x: 8; y: v.firstRow * v.lh; width: parent.width - 8; font.family: win.mono; font.pixelSize: Math.max(9, Backend.size - 2); color: Theme.t.text_secondary; elide: Text.ElideRight
                            lineHeight: v.lh; lineHeightMode: Text.FixedHeight; textFormat: Text.PlainText
                            text: v.shownLines.map(function (k) { var b = v.blameRows[k]; return b && b.first ? (b.author.split(" ")[0] + ", " + b.when).substring(0, 30) : "" }).join("\n") }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: function (m) { var k = v.lineAt(Math.floor(m.y / v.lh)), b = v.blameRows[k]; if (b && b.sha) win.showCommit(b.sha, b.summary) } } }
                    Text { visible: win.blameOn && !Backend.wrap && v.blameRows.length > 0 && v.blameNow !== null; z: 3; x: edit.x + edit.contentWidth + 40; y: edit.y + edit.cursorRectangle.y
                        height: v.lh; verticalAlignment: Text.AlignVCenter; font.family: win.mono; font.pixelSize: Math.max(9, Backend.size - 2); color: win.gutterInk; opacity: 0.8
                        text: v.blameNow ? v.blameNow.author + ", " + v.blameNow.when + (v.blameNow.summary ? " · " + v.blameNow.summary : "") : "" }
                    // the line the cursor is on
                    Rectangle { x: 0; y: edit.y + edit.cursorRectangle.y - 1; width: scroll.contentWidth; height: v.lh + 2; color: win.lineGlow; visible: edit.activeFocus || (v.index === Backend.current && !win.split) }
                    // merge conflicts: ours green, theirs blue, with what to keep above each
                    Repeater { model: Backend.wrap ? [] : v.conflicts
                        Item { required property var modelData; required property int index
                            readonly property real lh: v.lh
                            Rectangle { x: 0; y: edit.y + v.row(modelData.start) * parent.lh; width: scroll.contentWidth; height: parent.lh; color: Qt.rgba(0.25, 0.73, 0.31, 0.32) }
                            Rectangle { x: 0; y: edit.y + (v.row(modelData.start) + 1) * parent.lh; width: scroll.contentWidth; height: (v.row(modelData.base > 0 ? modelData.base : modelData.mid) - v.row(modelData.start) - 1) * parent.lh; color: Qt.rgba(0.25, 0.73, 0.31, 0.13) }
                            Rectangle { x: 0; y: edit.y + v.row(modelData.mid) * parent.lh; width: scroll.contentWidth; height: parent.lh; color: Qt.rgba(0.5, 0.5, 0.5, 0.2) }
                            Rectangle { x: 0; y: edit.y + (v.row(modelData.mid) + 1) * parent.lh; width: scroll.contentWidth; height: (v.row(modelData.end) - v.row(modelData.mid) - 1) * parent.lh; color: Qt.rgba(0.3, 0.55, 1, 0.13) }
                            Rectangle { x: 0; y: edit.y + v.row(modelData.end) * parent.lh; width: scroll.contentWidth; height: parent.lh; color: Qt.rgba(0.3, 0.55, 1, 0.32) } } }
                    Repeater { model: Backend.wrap ? [] : v.conflicts      // …and what to keep, over the text so it can be clicked
                        Row { required property var modelData; required property int index; objectName: "conflictBar"; z: 8
                            readonly property int which: index
                            x: scroll.contentX + edit.x + 260; y: edit.y + v.row(modelData.start) * v.lh; height: v.lh; spacing: 10
                            Repeater { model: [["ours", "Keep ours (" + parent.modelData.oursName + ")"], ["theirs", "Keep theirs (" + parent.modelData.theirsName + ")"], ["both", "Keep both"]]
                                Text { required property var modelData; anchors.verticalCenter: parent.verticalCenter; text: modelData[1]; font.pixelSize: Math.max(10, Backend.size - 3); color: Theme.t.accent; font.underline: ma.containsMouse
                                    MouseArea { id: ma; anchors.fill: parent; anchors.margins: -3; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onClicked: Backend.resolveConflict(v.index, parent.parent.which, parent.modelData[0]) } } } } }

                    // a faint line down each level of indentation
                    Repeater { model: v.guides
                        Rectangle { required property var modelData; visible: !v.hid.length || !v.isHidden(modelData.from); x: edit.x + modelData.col * widest.advanceWidth; y: edit.y + v.row(modelData.from) * v.lh
                            width: 1; height: (v.row(modelData.to) - v.row(modelData.from) + 1) * v.lh; color: Qt.alpha(win.codeInk, 0.09) } }
                    // the word under the cursor, wherever else it is in view
                    Repeater { model: v.occ.at
                        Rectangle { required property var modelData; readonly property rect r: edit.positionToRectangle(modelData)
                            x: edit.x + r.x - 1; y: edit.y + r.y; width: v.occ.len * widest.advanceWidth + 2; height: r.height; radius: 3; color: Qt.alpha(Theme.t.text, 0.10) } }
                    // the matching bracket pair
                    Repeater { model: v.index === Backend.current && edit.activeFocus ? v.pair : []
                        Rectangle { required property var modelData; readonly property rect r: edit.positionToRectangle(modelData); readonly property rect r2: edit.positionToRectangle(modelData + 1)
                            x: edit.x + r.x - 1; y: edit.y + r.y; width: Math.max(6, r2.y === r.y ? r2.x - r.x + 2 : widest.advanceWidth + 2); height: r.height; radius: 3
                            color: v.pair.length === 1 ? Qt.alpha(win.delInk, 0.22) : Qt.alpha(Theme.t.accent, 0.14); border.width: 1
                            border.color: v.pair.length === 1 ? win.delInk : Qt.alpha(Theme.t.accent, 0.7) } }
                    // the other cursors and what they've selected
                    Repeater { model: v.extra
                        Item { required property var modelData
                            readonly property rect ra: edit.positionToRectangle(Math.min(modelData.a, modelData.p))
                            readonly property rect rb: edit.positionToRectangle(Math.max(modelData.a, modelData.p))
                            readonly property rect rc: edit.positionToRectangle(modelData.p)
                            Rectangle { visible: parent.ra.y === parent.rb.y && parent.rb.x > parent.ra.x; x: edit.x + parent.ra.x; y: edit.y + parent.ra.y; width: parent.rb.x - parent.ra.x; height: parent.ra.height
                                color: Qt.alpha(Theme.t.accent, 0.35) }
                            Rectangle { x: edit.x + parent.rc.x; y: edit.y + parent.rc.y; width: 2; height: parent.rc.height; color: Theme.t.text } } }
                    // a snippet's places still to fill
                    Repeater { model: v.snip ? v.snip.stops.slice(v.snip.k + 1, v.snip.stops.length - 1) : []
                        Rectangle { required property var modelData; readonly property rect ra: edit.positionToRectangle(modelData[0]); readonly property rect rb: edit.positionToRectangle(modelData[1])
                            x: edit.x + ra.x - 1; y: edit.y + ra.y; width: Math.max(4, rb.x - ra.x + 2); height: ra.height; radius: 3; color: "transparent"; border.width: 1
                            border.color: Qt.alpha(Theme.t.accent, 0.6) } }
                    // a light when the cursor's line has a problem: click it (or Ctrl+.) for fixes
                    Text { objectName: "fixBulb"; visible: !Backend.wrap && v.probs.some(function (p) { return p.line <= win.curLine - 1 && win.curLine - 1 <= p.endLine }) && v.index === Backend.current
                        z: 6; x: 1; y: edit.y + edit.cursorRectangle.y; height: v.lh; verticalAlignment: Text.AlignVCenter; text: "💡"; font.pixelSize: Math.max(10, Backend.size - 3)
                        MouseArea { anchors.fill: parent; anchors.margins: -3; cursorShape: Qt.PointingHandCursor; onClicked: v.fixHere() } }
                    // line numbers
                    Text { id: gutter; objectName: "gutter"; x: 0; width: gutterW; horizontalAlignment: Text.AlignRight; rightPadding: 14; color: win.gutterInk; renderType: Text.NativeRendering
                        readonly property int gutterW: (win.zen && Backend.options.zenNoNumbers ? 0 : 34 + String(edit.lineCount).length * Math.ceil(Backend.size * 0.62))
                        visible: !Backend.wrap; font.family: win.mono; font.pixelSize: Backend.size; lineHeight: v.lh; lineHeightMode: Text.FixedHeight
                        y: edit.y + v.firstRow * v.lh                   // (only the numbers in view: a long file's 100,000 aren't laid out)
                        text: win.zen && Backend.options.zenNoNumbers ? "" : v.shownLines.map(function (n) { return n + 1 }).join("\n") }
                    // folding: an arrow beside each line that has something under it (shown near the pointer, and wherever something is folded)
                    Repeater { model: Backend.wrap || !Backend.options.folding ? [] : v.foldsShown
                        Text { id: foldArrow; required property var modelData; z: 7
                            readonly property bool shut: { for (var k = 0; k < v.hid.length; k++) if (v.hid[k][0] === modelData[0] + 1) return true; return false }
                            x: gutter.width - 13; y: edit.y + v.row(modelData[0]) * v.lh; width: 12; height: v.lh
                            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; text: shut ? "▸" : "▾"; font.pixelSize: Math.max(9, Backend.size - 3)
                            color: shut ? Theme.t.accent : win.gutterInk; opacity: shut || gutterHover.hovered || foldMouse.containsMouse ? 1 : 0
                            MouseArea { id: foldMouse; anchors.fill: parent; anchors.margins: -2; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: Backend.toggleFold(v.index, foldArrow.modelData[0]) } } }
                    Item { x: 0; y: edit.y; width: gutter.width + 8; height: edit.height; HoverHandler { id: gutterHover } }
                    // …and at the end of a folded line, what stands for the lines under it (click to see them again)
                    Repeater { model: Backend.wrap ? [] : v.hid
                        Rectangle { id: foldMark; required property var modelData; z: 7
                            readonly property rect at: { v.rev; return edit.positionToRectangle(Math.max(0, v.posOf(modelData[0], 0) - 1)) }
                            x: edit.x + at.x + 8; y: edit.y + at.y + 2; width: foldText.width + 12; height: v.lh - 4; radius: 5; color: Qt.alpha(Theme.t.accent, 0.18)
                            Text { id: foldText; anchors.centerIn: parent; text: "⋯ " + (foldMark.modelData[1] - foldMark.modelData[0] + 1) + (foldMark.modelData[1] === foldMark.modelData[0] ? " line" : " lines"); color: Theme.t.accent; font.pixelSize: Math.max(9, Backend.size - 3) }
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: Backend.unfoldAt(v.index, foldMark.modelData[0]) } } }
                    // inlay hints, after the end of their lines
                    Repeater { model: Backend.wrap || !Backend.options.inlay ? [] : v.hints
                        Text { required property var modelData; z: 3; visible: (!v.hid.length || !v.isHidden(modelData.line)) && !v.inlineLine(modelData.line)
                            readonly property rect at: { v.rev; return edit.positionToRectangle(Math.max(0, v.posOf(modelData.line + 1, 0) - 1)) }
                            x: edit.x + at.x + 28; y: edit.y + at.y; height: v.lh; verticalAlignment: Text.AlignVCenter
                            text: modelData.text; textFormat: Text.PlainText; font.family: win.mono; font.pixelSize: Math.max(9, Backend.size - 2); font.italic: true; color: win.gutterInk } }
                    // CodeLens: what can be done at a line, at the right of the view (▶ Run Test; the helper's references, Run)
                    Repeater { model: Backend.wrap ? [] : v.lenses
                        Row { id: lensRow; required property var modelData; required property int index; z: 4; spacing: 6; visible: !v.hid.length || !v.isHidden(modelData.line)
                            readonly property var same: v.lenses.filter(function (l) { return l.line === lensRow.modelData.line })
                            readonly property bool first: same.length && same[0].key === modelData.key
                            y: edit.y + v.row(modelData.line) * v.lh + (v.lh - height) / 2
                            x: scroll.contentX + scroll.width - width - (Backend.minimap ? 96 : 18)
                            Repeater { model: lensRow.first ? lensRow.same : []
                                Rectangle { required property var modelData; objectName: "lens"; height: Math.max(16, v.lh - 4); width: lensText.width + 12; radius: 6
                                    color: lensHover.hovered ? Qt.alpha(Theme.t.accent, 0.22) : Qt.alpha(Theme.t.accent, 0.1)
                                    HoverHandler { id: lensHover; cursorShape: Qt.PointingHandCursor }
                                    Text { id: lensText; x: 6; anchors.verticalCenter: parent.verticalCenter; text: parent.modelData.title; textFormat: Text.PlainText; font.pixelSize: Math.max(9, Backend.size - 3)
                                        color: parent.modelData.title.indexOf("✗") === 0 ? win.delInk : parent.modelData.title.indexOf("✓") === 0 ? win.addInk : Theme.t.accent }
                                    TapHandler { onTapped: { var to = Backend.useLens(parent.modelData.key); if (to === "tests") win.showPanel("tests"); else if (to === "search") win.showPanel("search")
                                                             else if (to === "terminal") { win.bottom = "terminal"; win.term = true } } } } } } }
                    // while paused: what the variables hold, at the end of the lines of the function that stopped
                    Repeater { model: Backend.wrap ? [] : v.inl
                        Rectangle { required property var modelData; z: 3; visible: !v.hid.length || !v.isHidden(modelData.line)
                            readonly property rect at: { v.rev; return edit.positionToRectangle(Math.max(0, v.posOf(modelData.line + 1, 0) - 1)) }
                            x: edit.x + at.x + 24; y: edit.y + at.y + 2; height: v.lh - 4; width: inlText.width + 12; radius: 5; color: Qt.rgba(0.96, 0.72, 0.24, 0.13)
                            Text { id: inlText; x: 6; anchors.verticalCenter: parent.verticalCenter; text: parent.modelData.text; textFormat: Text.PlainText; font.family: win.mono
                                font.pixelSize: Math.max(9, Backend.size - 2); font.italic: true; color: "#D9A441" } } }
                    // rulers (editor.rulers): a faint line down each column named
                    Repeater { model: Backend.wrap ? [] : Backend.options.rulers
                        Rectangle { required property int modelData; z: 1; x: edit.x + modelData * widest.advanceWidth; y: 0; width: 1; height: Math.max(scroll.contentHeight, scroll.height); color: Qt.alpha(win.codeInk, 0.1) } }
                    // breakpoints: click a line number to set or clear one
                    MouseArea { objectName: "gutterBreak"; visible: !Backend.wrap; x: 0; y: edit.y; width: gutter.width - 8; height: edit.height; cursorShape: Qt.PointingHandCursor
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        onClicked: function (m) { var line = v.lineAt(Math.floor(m.y / v.lh))
                            if (m.button === Qt.RightButton) v.breakpointMenu(line, mapToItem(win.contentItem, m.x, m.y))
                            else Backend.toggleBreakpoint(v.index, line) } }
                    // breakpoints: a red dot; with a condition or hit count a dot with a bar; a logpoint a diamond; turned
                    // off, grey; not placed by the running debugger (no code there, or not loaded yet), hollow
                    Repeater { model: Backend.wrap ? [] : v.bpm
                        Item { id: bpMark; required property var modelData; x: 3; visible: !v.hid.length || !v.isHidden(modelData.line); y: edit.y + v.row(modelData.line) * v.lh + (v.lh - 11) / 2
                            width: 11; height: 11
                            readonly property color ink: modelData.kind === "off" ? "#8A8F98" : Theme.t.danger
                            Rectangle { visible: bpMark.modelData.kind !== "log"; anchors.fill: parent; radius: 5.5; color: bpMark.modelData.verified && bpMark.modelData.kind !== "off" ? bpMark.ink : "transparent"
                                border.width: bpMark.modelData.verified && bpMark.modelData.kind !== "off" ? 1 : 2; border.color: bpMark.modelData.verified && bpMark.modelData.kind !== "off" ? "#33000000" : bpMark.ink
                                Rectangle { visible: bpMark.modelData.kind === "condition"; x: 3; y: 3.5; width: 5; height: 1.5; color: "white" }
                                Rectangle { visible: bpMark.modelData.kind === "condition"; x: 3; y: 6; width: 5; height: 1.5; color: "white" } }
                            Rectangle { visible: bpMark.modelData.kind === "log"; anchors.centerIn: parent; width: 8; height: 8; rotation: 45; color: bpMark.modelData.verified ? bpMark.ink : "transparent"
                                border.width: bpMark.modelData.verified ? 0 : 2; border.color: bpMark.ink }
                            readonly property string about: (modelData.log ? "**Logs:** `" + modelData.log + "`" : (modelData.condition ? "**When:** `" + modelData.condition + "`" : "")
                                                              + (modelData.hit ? (modelData.condition ? "  \n" : "") + "**On hit:** " + modelData.hit : ""))
                                                             + (!modelData.verified ? "  \nThe debugger couldn't place this one yet (no code on that line, or not loaded yet)." : "")
                            HoverHandler { onHoveredChanged: { if (hovered && bpMark.about) { var p = bpMark.mapToItem(v, 14, 0); v.tipAnchor = { x: p.x, y: p.y, h: bpMark.height }; win.tip = bpMark.about }
                                                               else if (!hovered && win.tip === bpMark.about) win.tip = "" } } } }
                    // a breakpoint's condition, hit count or message, edited in place under its line (as VS Code's)
                    Rectangle { id: bpBox; objectName: "bpEditor"; visible: !!v.bpEdit && v.visible; z: 8
                        x: edit.x + 8; y: v.bpEdit ? edit.y + (v.row(v.bpEdit.line) + 1) * v.lh + 2 : 0; width: Math.min(680, scroll.width - edit.x - 30); height: 44; radius: 12
                        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.danger
                        readonly property string mode: v.bpEdit ? v.bpEdit.mode : "condition"
                        function pick(m) { var e = Object.assign({}, v.bpEdit); e[e.mode] = bpText.text; e.mode = m; v.bpEdit = e; bpText.text = e[m] || ""; bpText.focusIn() }
                        function save() { var e = Object.assign({}, v.bpEdit); e[e.mode] = bpText.text; v.bpEdit = null; Backend.editBreakpoint(v.index, e.line, e.condition, e.hit, e.log); v.focusEditor() }
                        function cancel() { v.bpEdit = null; v.focusEditor() }
                        onVisibleChanged: { win.bpEditing = visible; if (visible) { bpText.text = v.bpEdit[v.bpEdit.mode] || ""; Qt.callLater(bpText.focusIn) } }
                        Row { id: bpModes; x: 6; anchors.verticalCenter: parent.verticalCenter; spacing: 2
                            Seg { objectName: "bpCondition"; text: "Condition"; on: bpBox.mode === "condition"; onClicked: bpBox.pick("condition") }
                            Seg { objectName: "bpHit"; text: "Hit Count"; on: bpBox.mode === "hit"; onClicked: bpBox.pick("hit") }
                            Seg { objectName: "bpLog"; text: "Log Message"; on: bpBox.mode === "log"; onClicked: bpBox.pick("log") } }
                        TextBox { id: bpText; objectName: "bpText"; x: bpModes.width + 14; width: parent.width - x - 8; height: 32; anchors.verticalCenter: parent.verticalCenter; mono: true
                            placeholder: bpBox.mode === "condition" ? "Stop only when this is true (hp <= 0). Enter saves, Esc cancels"
                                         : bpBox.mode === "hit" ? "Stop on this hit: 5, >= 5, or % 5 (every fifth)"
                                         : "Print this instead of stopping; {expressions} are worked out: hp is {hp}"
                            onAccepted: bpBox.save()
                            Keys.onEscapePressed: bpBox.cancel() } }
                    // stopped on an exception: what it is, under the line (× hides it until the next one)
                    Rectangle { objectName: "exceptionBox"; z: 7
                        visible: v.visible && win.dbg.exception !== "" && win.dbg.exception !== v.excHidden && win.dbg.whereFile === v.path && win.dbg.whereLine >= 0
                        x: edit.x + 8; y: edit.y + (v.row(Math.max(0, win.dbg.whereLine)) + 1) * v.lh + 2; width: Math.min(680, scroll.width - edit.x - 30); height: excText.contentHeight + 22; radius: 12
                        color: Theme.t.menu_bg; border.width: 1; border.color: win.delInk
                        Rectangle { x: 0; width: 4; height: parent.height; radius: 2; color: win.delInk }
                        Text { id: excText; x: 16; y: 11; width: parent.width - 52; wrapMode: Text.Wrap; textFormat: Text.PlainText; font.pixelSize: 12; color: Theme.t.text
                            text: "Exception: " + win.dbg.exception }
                        Text { anchors { right: parent.right; rightMargin: 12; top: parent.top; topMargin: 8 } text: "×"; font.pixelSize: 16; color: Theme.t.text_secondary
                            MouseArea { anchors.fill: parent; anchors.margins: -6; cursorShape: Qt.PointingHandCursor; onClicked: v.excHidden = win.dbg.exception } } }
                    // where the debugger stopped
                    Rectangle { visible: win.dbg.whereFile === v.path && win.dbg.whereLine >= 0; x: 0; y: edit.y + v.row(win.dbg.whereLine) * v.lh - 1
                        width: scroll.contentWidth; height: v.lh + 2; color: Qt.rgba(1, 0.78, 0.2, 0.22)
                        Text { x: 1; anchors.verticalCenter: parent.verticalCenter; text: "➜"; color: win.codeWarn; font.pixelSize: Backend.size; visible: !Backend.wrap } }
                    // Git's marks beside the numbers
                    Repeater { model: Backend.wrap ? [] : v.marksShown
                        Rectangle { required property string modelData; readonly property string kind: v.marks[modelData]
                            x: gutter.width - 6; y: edit.y + (v.row(parseInt(modelData)) * v.lh) + (kind === "del" ? v.lh - 3 : 0)
                            width: 3; height: kind === "del" ? 5 : v.lh; radius: 1.5; color: kind === "add" ? win.addInk : kind === "mod" ? win.modInk : win.delInk } }
                    // problems: a dot by the number and a wavy line under the words
                    Repeater { model: v.probs.slice(0, 300)
                        Item { required property var modelData
                            readonly property rect a: edit.positionToRectangle(v.posOf(modelData.line, modelData.col))
                            readonly property rect b: edit.positionToRectangle(v.posOf(modelData.endLine, Math.max(modelData.endCol, modelData.col + 1)))
                            readonly property color ink: modelData.severity === 1 ? win.delInk : modelData.severity === 2 ? win.codeWarn : win.modInk
                            Rectangle { visible: !Backend.wrap; x: 6; y: edit.y + parent.a.y + parent.a.height / 2 - 4; width: 8; height: 8; radius: 4; color: parent.ink }
                            Rectangle { x: edit.x + parent.a.x; y: edit.y + parent.a.y + parent.a.height - 2; width: Math.max(8, (parent.b.y === parent.a.y ? parent.b.x : edit.contentWidth) - parent.a.x); height: 2; color: parent.ink; opacity: 0.85 } } }
                    TextEdit { id: edit; objectName: "editor"; x: Backend.wrap ? 20 : gutter.width + 6; y: 12
                        MouseArea { objectName: "boxSelect"; anchors.fill: parent; z: 2; enabled: !Backend.wrap; acceptedButtons: Qt.LeftButton | Qt.MiddleButton; cursorShape: Qt.IBeamCursor
                            property point from: Qt.point(-1, -1)
                            onPressed: function (m) {
                                if (m.button !== Qt.MiddleButton && !((m.modifiers & Qt.ShiftModifier) && (m.modifiers & Qt.AltModifier))) { m.accepted = false; return }
                                from = Qt.point(m.x, m.y); edit.forceActiveFocus(); v.boxTo(m.x, m.y, m.x, m.y) }
                            onPositionChanged: function (m) { if (from.x >= 0) v.boxTo(from.x, from.y, m.x, m.y) }
                            onReleased: from = Qt.point(-1, -1) }
                        HoverHandler { id: restHover; onPointChanged: { restTimer.restart(); if (v.restShown && !restLeave.running) restLeave.restart() }
                                       onHoveredChanged: if (!hovered) { restTimer.stop(); restLeave.restart() } }
                        // a change of width lays out every line again (seconds, in a long file): so it grows in steps, with
                        // room to spare, not by a letter's width each time the longest line gets one longer
                        property real wideAs: 0
                        onContentWidthChanged: { var need = contentWidth + 20; if (need > wideAs || need < wideAs * 0.5) wideAs = Math.ceil(need * 1.25 / 256) * 256 }
                        width: Backend.wrap ? scroll.width - 40 : Math.max(wideAs, scroll.width - x - 10)
                        color: win.codeInk; selectionColor: win.themed && win.vsTheme.select ? win.vsTheme.select : Qt.alpha(Theme.t.accent, 0.45); selectedTextColor: win.codeInk
                        font.family: win.mono; font.pixelSize: Backend.size; font.features: win.fontFeatures; wrapMode: Backend.wrap ? TextEdit.Wrap : TextEdit.NoWrap; textFormat: TextEdit.PlainText
                        readOnly: !!v.info.readOnly; selectByMouse: true; persistentSelection: true; tabStopDistance: win.tabW * widest.advanceWidth; focus: v.index === Backend.current
                        onActiveFocusChanged: if (activeFocus && win.split && v.index !== Backend.current) { var side = v.side; Backend.select(v.index); win.pane = side }
                        TextMetrics { id: widest; font: edit.font; text: " " }
                        Row { visible: v.ghost !== "" && edit.cursorPosition === v.ghostAt; x: edit.cursorRectangle.x; y: edit.cursorRectangle.y; spacing: 8
                            Text { text: v.ghost.split("\n")[0] === "" && v.ghost.indexOf("\n") >= 0 ? "↵" : v.ghost.split("\n")[0]; font: edit.font; color: Theme.t.text_tertiary; textFormat: Text.PlainText }
                            Rectangle { readonly property int more: v.ghost.split("\n").length - 1; visible: more > 0; anchors.verticalCenter: parent.verticalCenter
                                width: moreL.width + 12; height: 18; radius: 6; color: Qt.alpha(Theme.t.accent, 0.18)
                                Label { id: moreL; anchors.centerIn: parent; text: "+" + parent.more + (parent.more === 1 ? " line" : " lines") + " · Tab"; font.pixelSize: 10; color: Theme.t.accent } } }
                        onCursorPositionChanged: { if (v.visible) { var lc = v.lineCol(); win.curLine = lc[0] + 1; win.curCol = lc[1] + 1 } if (win.tip) win.tip = ""
                            if ((v.ghost !== "" || v.ghostJob >= 0) && cursorPosition !== v.ghostAt) v.dropGhost()
                            if (win.sig && v.visible && !v.inCall()) win.sig = null
                            if (v.visible) { pairTick.restart(); decoTick.restart(); placeTick.restart(); if (v.tweakable || v.tweakAt) tweakTick.restart()
                                if (v.index === Backend.current && !v.loading) win.noteMove(v.info.path, win.curLine - 1, win.curCol - 1) }
                            if (v.snip && !v.multiBusy) Qt.callLater(v.checkSnip)    // after the text has caught up (the cursor moves first)
                            if (win.fixMenu) win.fixMenu = null }
                        // the handle over a number while the game runs: drag it, or press ◂ ▸ (Shift: ten at a time)
                        Rectangle { id: tweakPill; objectName: "tweakPill"; visible: v.tweakAt !== null && v.tweakable; z: 20
                            readonly property rect at: v.tweakAt ? edit.positionToRectangle(v.tweakAt.a) : Qt.rect(0, 0, 0, 0)
                            x: Math.max(0, at.x - 26); y: at.y >= height + 4 ? at.y - height - 4 : at.y + at.height + 4
                            width: tpRow.width + 8; height: 24; radius: 12; color: Theme.t.accent
                            property string start: ""
                            property real x0: 0
                            Row { id: tpRow; x: 4; spacing: 2; anchors.verticalCenter: parent.verticalCenter
                                Pressable { width: 18; height: 18; radius: 9; name: "Smaller, in the running game (Ctrl+Shift+Down)"; color: hovered ? Qt.rgba(1, 1, 1, 0.25) : "transparent"
                                    onClicked: if (v.tweakAt) v.setTweak(Backend.game.nudged(v.tweakAt.text, -1, false))
                                    Glyph { anchors.centerIn: parent; name: "back"; size: 10; ink: Theme.t.onAccent } }
                                Label { id: tpWords; anchors.verticalCenter: parent.verticalCenter; text: "⟷ drag"; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.t.onAccent
                                    MouseArea { id: tpDrag; anchors.fill: parent; anchors.margins: -4; cursorShape: Qt.SizeHorCursor; preventStealing: true
                                        onPressed: function (m) { tweakPill.start = v.tweakAt ? v.tweakAt.text : ""; tweakPill.x0 = mapToItem(edit, m.x, m.y).x }
                                        onPositionChanged: function (m) { if (!pressed || !tweakPill.start) return
                                            var dx = mapToItem(edit, m.x, m.y).x - tweakPill.x0, steps = Math.round(dx / 6) * ((m.modifiers & Qt.ShiftModifier) ? 10 : 1)
                                            var t = Backend.game.nudged(tweakPill.start, steps, false); if (v.tweakAt && t !== v.tweakAt.text) v.setTweak(t) }
                                        onReleased: { tweakSend.stop(); v.sendTweak() } } }
                                Pressable { width: 18; height: 18; radius: 9; name: "Larger, in the running game (Ctrl+Shift+Up)"; color: hovered ? Qt.rgba(1, 1, 1, 0.25) : "transparent"
                                    onClicked: if (v.tweakAt) v.setTweak(Backend.game.nudged(v.tweakAt.text, 1, false))
                                    Glyph { anchors.centerIn: parent; name: "forward"; size: 10; ink: Theme.t.onAccent } } } }
                        TapHandler { acceptedModifiers: Qt.AltModifier; onTapped: function (p) { var at = edit.positionAt(p.position.x, p.position.y); if (!v.taken(at, at)) v.extra = v.extra.concat([{ a: at, p: at }]) } }
                        TapHandler { acceptedModifiers: Qt.NoModifier; onTapped: if (v.extra.length) v.extra = [] }
                        onCursorRectangleChanged: if (v.visible) scroll.follow(cursorRectangle)
                        TapHandler { acceptedModifiers: Qt.ControlModifier; onTapped: function (p) { edit.cursorPosition = edit.positionAt(p.position.x, p.position.y); v.definition() } }
                        Keys.onPressed: function (e) {
                            var ctrl = (e.modifiers & Qt.ControlModifier), shift = (e.modifiers & Qt.ShiftModifier), at = edit.cursorPosition
                            if (v.ghost !== "" && at === v.ghostAt && !win.comp.length) {
                                if (e.key === Qt.Key_Tab && !ctrl && !shift) { v.acceptGhost(); e.accepted = true; return }
                                if (e.key === Qt.Key_Escape) { v.dropGhost(); e.accepted = true; return }
                            }
                            if (win.comp.length) {
                                if (e.key === Qt.Key_Down) { win.compAt = (win.compAt + 1) % win.comp.length; e.accepted = true; return }
                                if (e.key === Qt.Key_Up) { win.compAt = (win.compAt - 1 + win.comp.length) % win.comp.length; e.accepted = true; return }
                                if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Tab) { v.accept(win.comp[win.compAt]); e.accepted = true; return }
                                if (e.key === Qt.Key_Escape) { win.comp = []; e.accepted = true; return }
                            }
                            if (win.fixMenu && win.fixMenu.items.length) {
                                if (e.key === Qt.Key_Down) { win.fixMenu = { items: win.fixMenu.items, k: (win.fixMenu.k + 1) % win.fixMenu.items.length }; e.accepted = true; return }
                                if (e.key === Qt.Key_Up) { win.fixMenu = { items: win.fixMenu.items, k: (win.fixMenu.k - 1 + win.fixMenu.items.length) % win.fixMenu.items.length }; e.accepted = true; return }
                                if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { Backend.applyFix(win.fixMenu.k); win.fixMenu = null; e.accepted = true; return }
                                if (e.key === Qt.Key_Escape) { win.fixMenu = null; e.accepted = true; return }
                            }
                            if (readOnly) return
                            var alt = (e.modifiers & Qt.AltModifier)
                            if (ctrl && shift && v.tweakAt && v.tweakable && (e.key === Qt.Key_Up || e.key === Qt.Key_Down)) {   // the number under the cursor, in the running game
                                v.setTweak(Backend.game.nudged(v.tweakAt.text, (e.key === Qt.Key_Up ? 1 : -1) * (alt ? 10 : 1), false)); e.accepted = true; return }
                            if (alt && !ctrl && (e.key === Qt.Key_Up || e.key === Qt.Key_Down) && win.edFree((shift ? "Alt+Shift+" : "Alt+") + (e.key === Qt.Key_Up ? "Up" : "Down"))) { v.lineCmd((shift ? "copy_" : "") + (e.key === Qt.Key_Up ? "up" : "down")); e.accepted = true; return }
                            if (ctrl && shift && e.key === Qt.Key_K && win.edFree("Ctrl+Shift+K")) { v.lineCmd("delete"); e.accepted = true; return }
                            if (ctrl && !shift && !alt && e.key === Qt.Key_J && win.edFree("Ctrl+J")) { v.lineCmd("join"); e.accepted = true; return }
                            if (ctrl && !shift && !alt && e.key === Qt.Key_L && win.edFree("Ctrl+L")) { v.lineCmd("select"); e.accepted = true; return }
                            if (ctrl && (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && win.edFree(shift ? "Ctrl+Shift+Enter" : "Ctrl+Enter")) { v.lineCmd(shift ? "above" : "below"); e.accepted = true; return }
                            if (e.key === Qt.Key_F7 && win.edFree(shift ? "Shift+F7" : "F7")) { v.goChange(shift ? -1 : 1); e.accepted = true; return }
                            if (ctrl && !shift && e.key === Qt.Key_D && win.edFree("Ctrl+D")) { v.addNext(); e.accepted = true; return }
                            if (ctrl && shift && e.key === Qt.Key_L && win.edFree("Ctrl+Shift+L")) { v.selectEvery(); e.accepted = true; return }
                            if (shift && alt && !ctrl && (e.key === Qt.Key_Right || e.key === Qt.Key_Left) && win.edFree(e.key === Qt.Key_Right ? "Shift+Alt+Right" : "Shift+Alt+Left")) { v.growSel(e.key === Qt.Key_Right); e.accepted = true; return }
                            if (ctrl && alt && (e.key === Qt.Key_Down || e.key === Qt.Key_Up) && win.edFree(e.key === Qt.Key_Down ? "Ctrl+Alt+Down" : "Ctrl+Alt+Up")) { v.addVertical(e.key === Qt.Key_Down ? 1 : -1); e.accepted = true; return }
                            if (ctrl && e.key === Qt.Key_Period && win.edFree("Ctrl+.")) { v.fixHere(); e.accepted = true; return }
                            if (v.snip && e.key === Qt.Key_Tab && !shift) { v.nextStop(); e.accepted = true; return }
                            if (v.snip && e.key === Qt.Key_Escape) { v.snip = null; e.accepted = true; return }
                            if (win.sig && (e.key === Qt.Key_Escape || e.text === ")")) win.sig = null
                            if (v.extra.length && v.multiKey(e)) { e.accepted = true; return }
                            if (e.text === "(" || e.text === ",") Qt.callLater(v.askSignature)
                            if (ctrl && e.key === Qt.Key_Space && win.edFree("Ctrl+Space")) { v.suggest(); e.accepted = true; return }
                            if (ctrl && (e.key === Qt.Key_Slash || e.key === Qt.Key_Question) && win.edFree("Ctrl+/")) { v.toggleComment(); e.accepted = true; return }
                            if (ctrl && e.key === Qt.Key_I && !shift && win.edFree("Ctrl+I")) { v.hover(); e.accepted = true; return }
                            if (e.key === Qt.Key_F12 && shift && win.edFree("Shift+F12")) { v.referencesHere(); e.accepted = true; return }
                            if (e.key === Qt.Key_F2 && win.edFree("F2")) { v.renameHere(); e.accepted = true; return }
                            if (e.key === Qt.Key_F9 && win.edFree("F9")) { var lc9 = v.lineCol(); Backend.toggleBreakpoint(v.index, lc9[0]); e.accepted = true; return }
                            if (e.key === Qt.Key_F12 && alt && win.edFree("Alt+F12")) { v.peek(); e.accepted = true; return }
                            if (e.key === Qt.Key_F12 && !shift && !alt && win.edFree("F12")) { v.definition(); e.accepted = true; return }
                            if (e.key === Qt.Key_Escape && v.peekAt) { v.peekAt = null; e.accepted = true; return }
                            if (e.key === Qt.Key_Tab && !ctrl) {
                                var em = edit.selectedText === "" ? Backend.emmetAt(v.index, v.lineBefore(at)) : ({})
                                if (em.body) { v.startSnippet(at - em.back, at, em.body); e.accepted = true; return }
                                if (edit.selectedText.indexOf("\n") >= 0) v.indent(false); else { edit.remove(edit.selectionStart, edit.selectionEnd); edit.insert(edit.cursorPosition, win.unit) }
                                e.accepted = true; return }
                            if (e.key === Qt.Key_Backtab) { v.indent(true); e.accepted = true; return }
                            if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && !ctrl && !shift) {
                                var line = v.lineBefore(at), ind = /^[ \t]*/.exec(line)[0], trimmed = line.replace(/\s+$/, "")
                                var opens = /[:{(\[]$/.test(trimmed), next = v.charAt(at), pair = { "{": "}", "(": ")", "[": "]" }[trimmed.slice(-1)]
                                edit.remove(edit.selectionStart, edit.selectionEnd)
                                if (pair && next === pair) { edit.insert(edit.cursorPosition, "\n" + ind + win.unit + "\n" + ind); edit.cursorPosition = edit.cursorPosition - 1 - ind.length }
                                else edit.insert(edit.cursorPosition, "\n" + ind + (opens ? win.unit : ""))
                                e.accepted = true; return }
                            if (e.key === Qt.Key_Backspace && !ctrl && edit.selectionStart === edit.selectionEnd && at > 0) {
                                var prev = v.charAt(at - 1), nx = v.charAt(at)
                                if (({ "(": ")", "[": "]", "{": "}", "\"": "\"", "'": "'" })[prev] === nx && nx) { edit.remove(at - 1, at + 1); e.accepted = true; return }
                                var before = v.lineBefore(at)
                                if (before.length && /^ +$/.test(before) && win.unit !== "\t" && before.length % win.unit.length === 0) { edit.remove(at - win.unit.length, at); e.accepted = true; return }
                                return }
                            var ch = e.text
                            if (!ctrl && ch.length === 1) {
                                var closer = ({ "(": ")", "[": "]", "{": "}" })[ch], after = v.charAt(at), prevc = v.charAt(at - 1)
                                if (closer) {
                                    if (edit.selectedText) { var a1 = edit.selectionStart, s1 = edit.selectedText; edit.remove(a1, edit.selectionEnd); edit.insert(a1, ch + s1 + closer); edit.select(a1 + 1, a1 + 1 + s1.length); e.accepted = true; return }
                                    if (!after || /[\s)\]},;:]/.test(after)) { edit.insert(at, ch + closer); edit.cursorPosition = at + 1; e.accepted = true; return }
                                }
                                if ((ch === ")" || ch === "]" || ch === "}") && after === ch) { edit.cursorPosition = at + 1; e.accepted = true; return }
                                if (ch === "\"" || ch === "'" || ch === "`") {
                                    if (after === ch) { edit.cursorPosition = at + 1; e.accepted = true; return }
                                    if (edit.selectedText) { var a2 = edit.selectionStart, s2 = edit.selectedText; edit.remove(a2, edit.selectionEnd); edit.insert(a2, ch + s2 + ch); e.accepted = true; return }
                                    if (!/[A-Za-z0-9_]/.test(prevc) && (!after || /[\s)\]},;:]/.test(after))) { edit.insert(at, ch + ch); edit.cursorPosition = at + 1; e.accepted = true; return }
                                }
                                if (closer === undefined && ch === "}" && /^[ \t]+$/.test(v.lineBefore(at))) {   // a closing brace on its own line steps back
                                    var ls2 = v.lineStartOf(at), sp = edit.getText(ls2, at)
                                    var shorter = sp.indexOf(win.unit) === 0 ? sp.substring(win.unit.length) : sp.replace(/^(\t| {1,4})/, "")
                                    edit.remove(ls2, at); edit.insert(ls2, shorter + "}"); e.accepted = true; return }
                            }
                        } }
                    MouseArea { y: edit.y + edit.height; width: scroll.contentWidth; height: Math.max(0, scroll.contentHeight - y); onClicked: { edit.forceActiveFocus(); edit.cursorPosition = edit.length } } }
                Timer { id: suggestTimer; interval: 260; onTriggered: { if (v.visible && edit.activeFocus) { var w = v.wordBefore(), c = edit.getText(Math.max(0, edit.cursorPosition - 1), edit.cursorPosition)
                    if (c === "." || w.length >= 2 || Backend.isTrigger(v.index, c)) v.suggest() } } }
                // the suggestion list, under the cursor
                Rectangle { id: compBox; visible: v.visible && v.index === Backend.current && win.comp.length > 0; z: 5; width: 380; height: Math.min(8, win.comp.length) * 30 + 10; radius: 12
                    color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                    readonly property point at: edit.mapToItem(v, edit.cursorRectangle.x, edit.cursorRectangle.y + edit.cursorRectangle.height)
                    x: Math.max(0, Math.min(at.x, v.width - width - 10)); y: at.y + height + 6 > v.height ? at.y - edit.cursorRectangle.height - height - 4 : at.y + 4
                    ListView { id: compList; anchors { fill: parent; margins: 5 } clip: true; model: win.comp; currentIndex: win.compAt; highlightMoveDuration: 0
                        onCurrentIndexChanged: positionViewAtIndex(currentIndex, ListView.Contain)
                        delegate: Pressable { required property var modelData; required property int index; width: compList.width; height: 30; radius: 7
                            color: index === win.compAt ? Qt.alpha(Theme.t.accent, 0.25) : hovered ? Theme.t.hover : "transparent"
                            onClicked: { v.accept(modelData); edit.forceActiveFocus() }
                            Rectangle { x: 8; anchors.verticalCenter: parent.verticalCenter; width: 16; height: 16; radius: 4
                                color: modelData.kind === 15 ? "#56D4BC" : [2, 3, 4].indexOf(modelData.kind) >= 0 ? "#B392F0" : [5, 6, 10].indexOf(modelData.kind) >= 0 ? "#79B8FF" : [7, 8, 22].indexOf(modelData.kind) >= 0 ? "#F0B72F" : modelData.kind === 14 ? "#F97583" : Theme.t.text_secondary
                                Text { anchors.centerIn: parent; text: modelData.kind === 15 ? "⌁" : [2, 3, 4].indexOf(modelData.kind) >= 0 ? "ƒ" : [5, 6, 10].indexOf(modelData.kind) >= 0 ? "v" : [7, 8, 22].indexOf(modelData.kind) >= 0 ? "C" : modelData.kind === 9 ? "m" : modelData.kind === 14 ? "k" : "a"
                                    font.pixelSize: 10; font.bold: true; color: "#111" } }
                            Text { x: 32; width: parent.width * 0.55; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; font.family: win.mono; font.pixelSize: 12; color: Theme.t.text
                                textFormat: Text.StyledText; text: "<b>" + modelData.label.substring(0, win.compPrefix.length) + "</b>" + modelData.label.substring(win.compPrefix.length) }
                            Label { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } width: parent.width * 0.38; elide: Text.ElideRight; horizontalAlignment: Text.AlignRight
                                text: modelData.detail; font.pixelSize: 10; secondary: true } } } }
                // beside the list: what the highlighted suggestion is, and its documentation (asked of the helper as it's highlighted)
                property var compInfo: ({ key: "", detail: "", doc: "" })
                readonly property var compItem: win.comp.length && win.compAt < win.comp.length ? win.comp[win.compAt] : null
                onCompItemChanged: { if (compItem && compItem.doc) compInfo = { key: compItem.key, detail: compItem.detail, doc: compItem.doc }; describeTick.restart() }
                Timer { id: describeTick; interval: 110; onTriggered: if (v.compItem && v.compItem.key !== undefined && compBox.visible) Backend.describe(v.index, v.compItem.key) }
                Connections { target: Backend; function onCompletionInfo(i, key, detail, doc) { if (i === v.index && v.compItem && v.compItem.key === key) v.compInfo = { key: key, detail: detail, doc: doc } } }
                Rectangle { id: compDoc; objectName: "compDoc"; z: 5; radius: 12; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                    visible: compBox.visible && !!v.compItem && v.compInfo.key === v.compItem.key && (v.compInfo.doc !== "" || v.compInfo.detail.length > 40)
                    readonly property bool roomRight: compBox.x + compBox.width + 6 + 320 <= v.width - 10
                    width: Math.min(320, Math.max(200, v.width - compBox.width - 30)); height: Math.min(compBox.height * 1.6, docCol.height + 20)
                    x: roomRight ? compBox.x + compBox.width + 6 : Math.max(0, compBox.x - width - 6); y: compBox.y; clip: true
                    Column { id: docCol; x: 12; y: 10; width: parent.width - 24; spacing: 6
                        Text { visible: v.compInfo.detail !== ""; width: parent.width; wrapMode: Text.WrapAnywhere; text: v.compInfo.detail; font.family: win.mono; font.pixelSize: 11; color: Theme.t.text; textFormat: Text.PlainText }
                        Label { objectName: "compDocText"; visible: v.compInfo.doc !== ""; width: parent.width; wrapMode: Text.WordWrap; text: v.compInfo.doc; font.pixelSize: 11; secondary: true; textFormat: Text.PlainText } } }
                // sticky scroll: the scopes the top of the view is inside
                Column { objectName: "stickyRows"; visible: v.visible && v.sticky.length > 0 && !v.info.binary; z: 4; x: scroll.x; y: scroll.y; width: scroll.width
                    Repeater { model: v.sticky
                        Rectangle { required property var modelData; width: parent.width; height: edit.cursorRectangle.height + 2; color: win.slab
                            Text { x: 0; width: gutter.width; horizontalAlignment: Text.AlignRight; rightPadding: 14; anchors.verticalCenter: parent.verticalCenter; text: modelData.line + 1
                                font.family: win.mono; font.pixelSize: Backend.size; color: win.gutterInk }
                            Text { x: edit.x - scroll.contentX; anchors.verticalCenter: parent.verticalCenter; text: modelData.text; font.family: win.mono; font.pixelSize: Backend.size; color: win.codeInk; textFormat: Text.PlainText }
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: v.goTo(modelData.line, 0) } } }
                    Rectangle { width: parent.width; height: 1; color: Theme.t.islandLine } }
                // what the call being typed wants
                Rectangle { objectName: "sigTip"; visible: v.visible && v.index === Backend.current && win.sig !== null && !win.comp.length; z: 6; radius: 10
                    width: Math.min(v.width - 40, sigText.implicitWidth + 24); height: sigText.height + (sigDoc.visible ? sigDoc.height + 6 : 0) + 16
                    color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                    readonly property point at: edit.mapToItem(v, edit.cursorRectangle.x, edit.cursorRectangle.y)
                    x: Math.max(8, Math.min(at.x - 30, v.width - width - 10)); y: at.y - height - 6 < 0 ? at.y + edit.cursorRectangle.height + 6 : at.y - height - 6
                    function esc(t) { return t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;") }
                    Text { id: sigText; x: 12; y: 8; font.family: win.mono; font.pixelSize: 12; color: Theme.t.text; textFormat: Text.StyledText
                        text: !win.sig ? "" : win.sig.a < 0 ? parent.esc(win.sig.label) : parent.esc(win.sig.label.substring(0, win.sig.a)) + "<b><font color='" + Theme.t.accent + "'>"
                              + parent.esc(win.sig.label.substring(win.sig.a, win.sig.b)) + "</font></b>" + parent.esc(win.sig.label.substring(win.sig.b)) }
                    Text { id: sigDoc; visible: !!win.sig && win.sig.doc !== ""; x: 12; y: sigText.height + 12; width: Math.min(520, v.width - 64); wrapMode: Text.Wrap; maximumLineCount: 4; elide: Text.ElideRight
                        font.pixelSize: 11; color: Theme.t.text_secondary; text: win.sig ? win.sig.doc : "" } }
                // quick fixes at the cursor
                Rectangle { objectName: "fixMenu"; visible: v.visible && v.index === Backend.current && win.fixMenu !== null; z: 7; width: 360; height: (win.fixMenu ? win.fixMenu.items.length : 0) * 30 + 10; radius: 12
                    color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                    readonly property point at: edit.mapToItem(v, edit.cursorRectangle.x, edit.cursorRectangle.y + edit.cursorRectangle.height)
                    x: Math.max(0, Math.min(at.x, v.width - width - 10)); y: at.y + height + 6 > v.height ? at.y - edit.cursorRectangle.height - height - 4 : at.y + 4
                    Column { x: 5; y: 5; width: parent.width - 10
                        Repeater { model: win.fixMenu ? win.fixMenu.items : []
                            Pressable { required property var modelData; required property int index; width: parent.width; height: 30; radius: 7
                                color: win.fixMenu && index === win.fixMenu.k ? Qt.alpha(Theme.t.accent, 0.25) : hovered ? Theme.t.hover : "transparent"
                                onClicked: { Backend.applyFix(index); win.fixMenu = null; edit.forceActiveFocus() }
                                Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "💡"; font.pixelSize: 11 }
                                Label { x: 30; width: parent.width - 40; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.title; font.pixelSize: 12 } } } } }
                // Markdown as it reads, beside its text
                Rectangle { objectName: "mdPreview"; visible: win.mdPreview && v.info.lang === "Markdown"; z: 3; anchors { right: parent.right; top: parent.top; bottom: parent.bottom; margins: 6 }
                    width: parent.width / 2 - 10; radius: 12; color: Theme.t.dark ? "#16181D" : "#FFFFFF"; border.width: 1; border.color: Theme.t.islandLine; clip: true
                    Flickable { id: mdFlick; anchors.fill: parent; anchors.margins: 18; contentHeight: mdText.height + 40; boundsBehavior: Flickable.StopAtBounds; clip: true
                        contentY: scroll.contentHeight > scroll.height ? Math.max(0, Math.min(contentHeight - height, scroll.contentY / (scroll.contentHeight - scroll.height) * (contentHeight - height))) : 0
                        Text { id: mdText; width: mdFlick.width; wrapMode: Text.Wrap; textFormat: Text.MarkdownText; text: v.mdShown ? v.mdCopy : ""; color: Theme.t.text; font.pixelSize: 14
                            baseUrl: "file://" + v.path; onLinkActivated: function (link) { Qt.openUrlExternally(link) } } } }
                // ---- a Godot shader drawn beside its code: on a sprite, a sphere or the sky; its uniforms as controls; its errors
                Rectangle { id: shaderPane; objectName: "shaderPane"; visible: v.shaderShown; z: 3; anchors { right: parent.right; top: parent.top; bottom: parent.bottom; margins: 6 }
                    width: parent.width / 2 - 10; radius: 12; color: Theme.t.dark ? "#16181D" : "#FFFFFF"; border.width: 1; border.color: Theme.t.islandLine; clip: true
                    readonly property var st: Backend.shader.state
                    readonly property bool mine: st.path === v.path
                    property bool playing: true
                    property real t: 0
                    property var fx: null
                    property string built: ""
                    property var values: ({})                   // what the controls are set to (kept through each compile)
                    property var pics: ({})                     // a picture chosen for a sampler
                    property string picFor: ""
                    function qmlValue(c, val) {
                        var x = val || []
                        if (c.type === "bool") return !!x[0]
                        if (c.type === "int" || c.type === "uint") return Math.round(x[0] || 0)
                        if (c.type === "float") return x[0] || 0
                        if (c.type === "vec2") return Qt.vector2d(x[0], x[1])
                        if (c.type === "vec3") return Qt.vector3d(x[0], x[1], x[2])
                        if (c.type === "vec4") return Qt.vector4d(x[0], x[1], x[2], x[3])
                        return undefined }
                    function valueOf(c) { var k = c.name + ":" + c.type; return values[k] !== undefined ? values[k] : c.value }
                    function set(c, val) { var m = Object.assign({}, values); m[c.name + ":" + c.type] = val; values = m; if (fx && fx[c.prop] !== undefined) fx[c.prop] = qmlValue(c, val) }
                    function place() { if (!fx) return
                        var s = Math.min(fxHost.width, fxHost.height) * 0.62
                        fx.huginn_sprite = Qt.vector4d((fxHost.width - s) / 2, (fxHost.height - s) / 2, s, s)
                        fx.huginn_texture_pixel_size = Qt.vector2d(1 / 256, 1 / 256) }
                    function rebuild() {
                        if (st.path !== v.path || !st.qml || st.qml === built) return       // (st itself: mine may not have caught up yet)
                        var made = null
                        try { made = Qt.createQmlObject(st.qml, fxHost, "shaderPreview") } catch (e) { toast.say("The preview couldn't be drawn on this computer's graphics. The shader itself compiled; Godot's editor shows it.", true); console.warn("shader preview: " + e.message); return }
                        if (fx) fx.destroy()
                        fx = made; built = st.qml
                        var cs = st.controls || []
                        for (var i = 0; i < cs.length; i++) {
                            var c = cs[i]
                            if (c.kind === "texture") { if (pics[c.prop]) fx.picture(c.prop, pics[c.prop]) }
                            else if (fx[c.prop] !== undefined && values[c.name + ":" + c.type] !== undefined) fx[c.prop] = qmlValue(c, values[c.name + ":" + c.type])
                        }
                        place() }
                    onStChanged: rebuild()
                    onMineChanged: rebuild()
                    onVisibleChanged: if (visible) rebuild()
                    FrameAnimation { running: shaderPane.visible && shaderPane.playing; onTriggered: { shaderPane.t += frameTime; if (shaderPane.fx) { shaderPane.fx.huginn_time = shaderPane.t; shaderPane.fx.huginn_turn = shaderPane.t * 0.35 } } }
                    Row { id: spHead; x: 14; y: 10; spacing: 6; height: 28; width: parent.width - 28
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "PREVIEW"; font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                        Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; secondary: true; width: parent.width - 220; elide: Text.ElideRight
                            text: ({ canvas_item: "2D · on a sprite", spatial: "3D · on a sphere", sky: "Sky · looking around" })[shaderPane.st.kind] || "" }
                        Seg { objectName: "shaderPlay"; icon: shaderPane.playing ? "pause" : "play"; tip: shaderPane.playing ? "Stop TIME" : "Let TIME run"; onClicked: shaderPane.playing = !shaderPane.playing }
                        Seg { icon: "refresh"; tip: "TIME from 0"; onClicked: { shaderPane.t = 0; if (shaderPane.fx) shaderPane.fx.huginn_time = 0 } }
                        Seg { icon: "x"; tip: "Hide the preview (Ctrl+Shift+V)"; onClicked: win.shaderPreview = false } }
                    Rectangle { id: stage; objectName: "shaderStage"; x: 12; y: 44; width: parent.width - 24; height: Math.min(width * 0.72, parent.height * 0.48); radius: 10; clip: true
                        color: shaderPane.st.kind === "canvas_item" ? "transparent" : "#0D1117"
                        Image { anchors.fill: parent; visible: shaderPane.st.kind === "canvas_item"; source: "image://shadertex/screen"; fillMode: Image.PreserveAspectCrop; sourceSize: Qt.size(256, 256) }
                        Item { id: fxHost; anchors.fill: parent; onWidthChanged: shaderPane.place(); onHeightChanged: shaderPane.place() }
                        Rectangle { visible: !shaderPane.mine || (!shaderPane.st.ok && !shaderPane.fx); anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.55)
                            Label { anchors.centerIn: parent; width: parent.width - 40; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; color: "#FFFFFF"
                                text: !shaderPane.mine ? "Drawing…" : !Backend.shader.available ? "The preview needs Qt's shader baker (qt6-shader-baker)." : "Nothing to draw until it compiles." } }
                        Rectangle { visible: shaderPane.mine && !!shaderPane.st.stale && !!shaderPane.fx; anchors { left: parent.left; bottom: parent.bottom; margins: 8 } height: 22; radius: 11
                            width: staleL.width + 16; color: Qt.rgba(0, 0, 0, 0.6)
                            Label { id: staleL; anchors.centerIn: parent; text: "the last version that worked"; font.pixelSize: 10; color: "#FFFFFF" } } }
                    Flickable { id: spBody; x: 12; y: stage.y + stage.height + 10; width: parent.width - 24; height: parent.height - y - 10; clip: true; contentHeight: spCol.height; boundsBehavior: Flickable.StopAtBounds
                        Column { id: spCol; width: spBody.width; spacing: 6
                            // what's wrong, on its line (the lines are underlined in the code too)
                            Repeater { model: shaderPane.mine ? (shaderPane.st.errors || []) : []
                                Pressable { required property var modelData; width: spCol.width; height: seText.height + 12; radius: 8; color: hovered ? Theme.t.hover : Qt.alpha(win.delInk, 0.12)
                                    name: (modelData.line >= 0 ? "Line " + (modelData.line + 1) + ": " : "") + modelData.message; onClicked: if (modelData.line >= 0) v.goTo(modelData.line, 0)
                                    Label { id: seText; x: 10; y: 6; width: parent.width - 20; wrapMode: Text.WordWrap; font.pixelSize: 12; color: win.delInk
                                        text: (modelData.line >= 0 ? "Line " + (modelData.line + 1) + "  " : "") + modelData.message } } }
                            Label { visible: shaderPane.mine && shaderPane.st.vertexShown === false; width: spCol.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                                text: "vertex() isn't drawn on the sphere: the preview shows fragment()." }
                            Label { visible: shaderPane.mine && (shaderPane.st.controls || []).length > 0; text: "UNIFORMS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true; topPadding: 4 }
                            Repeater { id: spControls; model: shaderPane.mine ? (shaderPane.st.controls || []) : []
                                Column { id: crow; required property var modelData; width: spCol.width; spacing: 3
                                    readonly property var c: modelData
                                    readonly property var val: shaderPane.valueOf(c)
                                    Row { width: parent.width; spacing: 6; height: 22
                                        Label { anchors.verticalCenter: parent.verticalCenter; text: crow.c.name; font.family: win.mono; font.pixelSize: 12; width: parent.width - 90; elide: Text.ElideRight }
                                        Label { anchors.verticalCenter: parent.verticalCenter; visible: crow.c.kind === "number" && crow.c.count === 1; width: 50; horizontalAlignment: Text.AlignRight; font.pixelSize: 11; secondary: true
                                            text: crow.val ? (crow.c.type === "float" ? Number(crow.val[0]).toFixed(2) : String(Math.round(crow.val[0]))) : "" }
                                        Seg { visible: crow.c.kind === "number" || crow.c.kind === "color" || crow.c.kind === "bool"; icon: "check"; tip: "Make this its first value in the code"
                                            onClicked: { var f = Backend.shader.firstValue(v.index, crow.c.name, crow.c.type, crow.val || []); if (f.text) { var at = edit.text.indexOf(f.old); if (at >= 0) v.replaceRange(at, at + f.old.length, f.text) } } } }
                                    // a number (or each of a vector's): a slider in its range
                                    Repeater { model: crow.c.kind === "number" && !(crow.c.enum && crow.c.enum.length) ? crow.c.count : 0
                                        Knob { required property int index; width: crow.width; from: crow.c.min; to: crow.c.max; step: crow.c.step || 0; whole: crow.c.type === "int" || crow.c.type === "uint"
                                            label: crow.c.count > 1 ? "xyzw".charAt(index) : ""; name: crow.c.name + (crow.c.count > 1 ? " " + "xyzw".charAt(index) : "")
                                            value: crow.val ? crow.val[index] : 0
                                            onMoved: function (x) { var a = (crow.val || []).slice(); a[index] = x; shaderPane.set(crow.c, a) } } }
                                    Flow { visible: !!(crow.c.enum && crow.c.enum.length); width: crow.width; spacing: 4
                                        Repeater { model: crow.c.enum || []
                                            Seg { required property var modelData; required property int index; text: modelData; on: crow.val && Math.round(crow.val[0]) === index; onClicked: shaderPane.set(crow.c, [index]) } } }
                                    Row { visible: crow.c.kind === "bool"; spacing: 8
                                        Toggle { name: crow.c.name; on: !!(crow.val && crow.val[0]); onToggled: function (b) { shaderPane.set(crow.c, [b ? 1 : 0]) } } }
                                    // a colour: what it is, and its red, green, blue (and alpha)
                                    Row { visible: crow.c.kind === "color"; spacing: 8; width: crow.width
                                        Rectangle { width: 34; height: 34; radius: 8; border.width: 1; border.color: Theme.t.islandLine; anchors.verticalCenter: parent.verticalCenter
                                            color: crow.val ? Qt.rgba(crow.val[0], crow.val[1], crow.val[2], crow.val.length > 3 ? crow.val[3] : 1) : "transparent" }
                                        Column { width: parent.width - 42; spacing: 1
                                            Repeater { model: crow.c.kind === "color" ? (crow.c.type === "vec4" ? 4 : 3) : 0
                                                Knob { required property int index; width: parent.width; from: 0; to: 1; label: "RGBA".charAt(index); name: crow.c.name + " " + ["red", "green", "blue", "alpha"][index]
                                                    value: crow.val ? crow.val[index] : 0; onMoved: function (x) { var a = (crow.val || [0, 0, 0, 1]).slice(); a[index] = x; shaderPane.set(crow.c, a) } } } } }
                                    // a picture it samples: the preview's own, or one of the project's
                                    Row { visible: crow.c.kind === "texture"; spacing: 6
                                        Image { width: 34; height: 34; source: shaderPane.pics[crow.c.prop] || ("image://shadertex/" + crow.c.texture); fillMode: Image.PreserveAspectCrop; sourceSize: Qt.size(68, 68) }
                                        Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; secondary: true; width: crow.width - 150; elide: Text.ElideLeft
                                            text: shaderPane.pics[crow.c.prop] ? decodeURIComponent(shaderPane.pics[crow.c.prop].replace(/^.*\//, "")) : "the preview's " + crow.c.texture + (crow.c.repeat ? " · repeats" : "") }
                                        Seg { text: "Choose…"; onClicked: shaderPane.picFor = shaderPane.picFor === crow.c.prop ? "" : crow.c.prop } }
                                    Column { visible: shaderPane.picFor === crow.c.prop && crow.c.kind === "texture"; width: crow.width; spacing: 1
                                        Pressable { width: parent.width; height: 24; radius: 6; color: hovered ? Theme.t.hover : "transparent"; name: "The preview's own picture"
                                            onClicked: { var m = Object.assign({}, shaderPane.pics); delete m[crow.c.prop]; shaderPane.pics = m; shaderPane.picFor = ""; if (shaderPane.fx) shaderPane.fx.picture(crow.c.prop, "image://shadertex/" + crow.c.texture) }
                                            Label { x: 8; anchors.verticalCenter: parent.verticalCenter; text: "The preview's own"; font.pixelSize: 11 } }
                                        Repeater { model: shaderPane.picFor === crow.c.prop ? Backend.shader.pictures() : []
                                            Pressable { required property var modelData; width: parent.width; height: 24; radius: 6; color: hovered ? Theme.t.hover : "transparent"; name: modelData.rel
                                                onClicked: { var m = Object.assign({}, shaderPane.pics); m[crow.c.prop] = modelData.url; shaderPane.pics = m; shaderPane.picFor = ""; if (shaderPane.fx) shaderPane.fx.picture(crow.c.prop, modelData.url) }
                                                Label { x: 8; width: parent.width - 16; anchors.verticalCenter: parent.verticalCenter; text: modelData.rel; font.pixelSize: 11; elide: Text.ElideLeft } } } }
                                    Label { visible: crow.c.kind === "fixed"; font.pixelSize: 11; secondary: true; text: "keeps its first value here (" + crow.c.type + ")" } } } } } }
                Seg { objectName: "shaderShow"; visible: v.visible && v.info.lang === "Godot Shader" && !win.shaderPreview; z: 4; anchors { right: parent.right; top: parent.top; margins: 10 }
                    icon: "eye"; text: "Preview"; tip: "Show the shader's preview (Ctrl+Shift+V)"; onClicked: win.shaderPreview = true }
                // what the language server says about the word under the cursor
                Rectangle { id: peekBox; objectName: "peekBox"; visible: v.visible && v.peekAt !== null; z: 6; width: Math.min(760, v.width - 60); height: peekCode.contentHeight + 52; radius: 12; clip: true
                    color: win.slab; border.width: 1; border.color: Theme.t.accent
                    readonly property point at: edit.mapToItem(v, 0, edit.cursorRectangle.y + edit.cursorRectangle.height)
                    x: Math.max(20, (v.width - width) / 2); y: at.y + 6 + height > v.height ? Math.max(8, at.y - edit.cursorRectangle.height - height - 6) : at.y + 6
                    Rectangle { width: parent.width; height: 34; radius: 12; color: Qt.alpha(Theme.t.accent, 0.14)
                        Label { x: 14; width: parent.width - 150; elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; font.weight: Font.DemiBold; color: win.codeInk
                            text: v.peekAt ? v.peekAt.name + "  ·  line " + (v.peekAt.line + 1) : "" }
                        Row { anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } spacing: 2
                            Seg { text: "Open"; tip: "Go there (F12)"; onClicked: { var w = v.peekAt; v.peekAt = null; Backend.openFile(w.path, true, w.line, 0) } }
                            Seg { icon: "x"; onClicked: { v.peekAt = null; v.focusEditor() } } } }
                    Rectangle { visible: v.peekAt !== null; x: 0; y: 40 + (v.peekAt ? (v.peekAt.line - v.peekAt.first) : 0) * (peekCode.contentHeight / Math.max(1, peekCode.lineCount)); width: parent.width; height: peekCode.contentHeight / Math.max(1, peekCode.lineCount); color: win.lineGlow }
                    Text { x: 12; y: 40; width: 44; horizontalAlignment: Text.AlignRight; color: win.gutterInk; font.family: win.mono; font.pixelSize: Math.max(10, Backend.size - 1); textFormat: Text.PlainText
                        text: { if (!v.peekAt) return ""; var n = v.peekAt.text.split("\n").length, a = []; for (var k = 0; k < n; k++) a.push(v.peekAt.first + k + 1); return a.join("\n") } }
                    Text { id: peekCode; x: 68; y: 40; width: parent.width - 80; clip: true; color: win.codeInk; font.family: win.mono; font.pixelSize: Math.max(10, Backend.size - 1); textFormat: Text.PlainText
                        text: v.peekAt ? v.peekAt.text.replace(/\t/g, "    ") : "" } }
                Rectangle { id: tipBox; objectName: "tipBox"; visible: v.visible && win.tip !== ""; z: 6; width: Math.min(560, v.width - 40, Math.max(180, tipText.implicitWidth + 26)); height: Math.min(260, tipText.contentHeight + 24); radius: 12; clip: true
                    color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                    readonly property point at: v.tipAnchor ? Qt.point(v.tipAnchor.x, v.tipAnchor.y) : edit.mapToItem(v, edit.cursorRectangle.x, edit.cursorRectangle.y)
                    readonly property real below: v.tipAnchor ? v.tipAnchor.h : edit.cursorRectangle.height
                    x: Math.max(0, Math.min(at.x, v.width - width - 10)); y: at.y - height - 6 < 0 ? at.y + below + 6 : at.y - height - 6
                    HoverHandler { id: tipHover }                // (a tip from resting the pointer stays while the pointer is on it)
                    Text { id: tipText; x: 12; y: 12; width: Math.min(implicitWidth, parent.width - 24); wrapMode: Text.Wrap; textFormat: Text.MarkdownText; text: win.tip; color: Theme.t.text; font.pixelSize: 12 } }
                Connections { target: win; function onTipChanged() { if (win.tip === "") v.tipAnchor = null } }
                // the pointer resting on the code: while paused, what the expression there holds; else any problem there
                // and what the helper says it is (as VS Code's hover)
                Timer { id: restTimer; interval: 600; onTriggered: v.restHere() }
                Timer { id: restLeave; interval: 300; onTriggered: if (v.restShown && !tipHover.hovered && !restHover.hovered) { v.restShown = false; win.tip = "" } }
                property bool restShown: false
                Connections { target: Backend; function onHoverText(i, text) { if (i === v.index && v.restPending) { v.restPending = false; v.restShown = true } } }
                property bool restPending: false
                property string restWord: ""
                function restHere() {
                    if (!restHover.hovered || !v.visible || win.comp.length || win.palOpen) return
                    var p = restHover.point.position, at = edit.positionAt(p.x, p.y), r = edit.positionToRectangle(at)
                    if (p.y < r.y - 2 || p.y > r.y + r.height + 2 || p.x > r.x + widest.advanceWidth * 2) return       // past the end of the line, or the text
                    var lc = Backend.lineColOf(index, at), q = edit.mapToItem(v, r.x, r.y)
                    if (win.tip !== "" && !v.restShown) return                                                     // (one asked for with Ctrl+I stays)
                    var word = lc[0] + ":" + Backend.wordAt(index, lc[0], lc[1])
                    if (v.restShown && word === v.restWord) return                                                 // (still on the same name)
                    if (v.restShown) { v.restShown = false; win.tip = "" }
                    v.restWord = word
                    v.tipAnchor = { x: q.x, y: q.y, h: r.height }
                    v.restPending = true
                    Backend.restAt(index, lc[0], lc[1]) }
            } }

        // find and replace, floating at the slab's top right
        Rectangle { id: findBar; objectName: "findBar"; visible: win.finding && Backend.current >= 0; z: 8; anchors { right: parent.right; rightMargin: 14; top: parent.top; topMargin: 10 } width: Math.min(466, parent.width - 28); height: win.replacing ? 84 : 46; radius: 12
            color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
            Row { x: 8; y: 7; spacing: 4
                Rectangle { width: Math.max(80, findBar.width - 310); height: 32; radius: 8; color: Theme.t.capsule; border.width: 1; border.color: findBox.activeFocus ? Theme.t.accent : Theme.t.capsule_border
                    TextInput { id: findBox; objectName: "findBox"; x: 8; width: parent.width - 16; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.text; font.pixelSize: 13; clip: true; selectByMouse: true
                        onTextChanged: win.refind()
                        Keys.onPressed: function (e) { if (win.findKeys(e)) return; if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { win.step((e.modifiers & Qt.ShiftModifier) ? -1 : 1); e.accepted = true } else if (e.key === Qt.Key_Escape) { win.finding = false; win.findScope = null; win.view().focusEditor(); e.accepted = true } }
                        Text { visible: !findBox.text; text: "Find"; color: Theme.t.text_secondary; font: findBox.font } } }
                Seg { id: matchCase; property bool on2: false; text: "Aa"; on: on2; tip: "Match case (Alt+C)"; onClicked: { on2 = !on2; win.refind() } }
                Seg { id: matchWord; property bool on2: false; text: "W"; on: on2; tip: "Whole words (Alt+W)"; onClicked: { on2 = !on2; win.refind() } }
                Seg { id: matchRe; property bool on2: false; text: ".*"; on: on2; tip: "Pattern (Alt+R)"; onClicked: { on2 = !on2; win.refind() } }
                Seg { id: inSel; objectName: "findInSelection"; text: "Sel"; on: !!win.findScope; tip: "Find in selection (Alt+L)"; onClicked: win.toggleScope() }
                Label { width: 48; horizontalAlignment: Text.AlignHCenter; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; secondary: true
                    text: findBox.text ? (win.matches.length ? (win.matchAt + 1) + "/" + win.matches.length : "none") : "" }
                Seg { icon: "up"; tip: "Previous (Shift+Enter)"; onClicked: win.step(-1) }
                Seg { icon: "down"; tip: "Next (Enter)"; onClicked: win.step(1) }
                Seg { objectName: "findClose"; icon: "x"; tip: "Close (Escape)"; onClicked: { win.finding = false; win.findScope = null; var v = win.view(); if (v) v.focusEditor() } } }
            Row { visible: win.replacing; x: 8; y: 46; spacing: 6
                Rectangle { width: Math.max(80, findBar.width - 310); height: 30; radius: 8; color: Theme.t.capsule; border.width: 1; border.color: replaceBox.activeFocus ? Theme.t.accent : Theme.t.capsule_border
                    TextInput { id: replaceBox; objectName: "replaceBox"; x: 8; width: parent.width - 16; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.text; font.pixelSize: 13; clip: true; selectByMouse: true
                        Keys.onPressed: function (e) { win.findKeys(e) }
                        Keys.onReturnPressed: win.replaceOne()
                        Text { visible: !replaceBox.text; text: "Replace with"; color: Theme.t.text_secondary; font: replaceBox.font } } }
                Seg { id: keepCase; objectName: "findPreserve"; property bool on2: false; text: "AB"; on: on2; tip: "Preserve case (Alt+P): Enemy → Boss, ENEMY → BOSS"; anchors.verticalCenter: parent.verticalCenter; onClicked: on2 = !on2 }
                Btn { text: "Replace"; onClicked: win.replaceOne() }
                Btn { text: "All"; onClicked: win.replaceEvery() } } }

        // nothing open
        Column { visible: Backend.tabs.length === 0 && !studioView.visible; anchors.centerIn: parent; spacing: 14; width: 420
            Rectangle { anchors.horizontalCenter: parent.horizontalCenter; width: 76; height: 76; radius: 22; color: Theme.t.accent
                Text { anchors.centerIn: parent; text: "{ }"; color: Theme.t.onAccent; font.family: win.mono; font.pixelSize: 28; font.bold: true } }
            Label { anchors.horizontalCenter: parent.horizontalCenter; text: Backend.root ? Backend.rootName : "Forge"; font.pixelSize: 26; font.weight: Font.Bold }
            Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; secondary: true
                text: Backend.root ? "Pick a file on the left, or press Ctrl+P and type part of its name." : "Open a project folder to start. Forge reads its files, its Git history and speaks to your language's tools." }
            Row { anchors.horizontalCenter: parent.horizontalCenter; spacing: 8
                Btn { visible: !Backend.root; primary: true; text: "Open Folder…"; onClicked: { win.browseAt = Backend.home; win.ask("open") } }
                Btn { text: "New File"; onClicked: win.newFile() }
                Btn { text: "Languages…"; onClicked: win.ask("langs", { mode: "manage" }) } }
            Column { visible: !Backend.root && Backend.recent.length > 0; width: parent.width; spacing: 2; topPadding: 8
                Label { text: "RECENT"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                Repeater { model: Backend.recent.slice(0, 6)
                    Pressable { required property var modelData; width: parent.width; height: 34; radius: 9; color: hovered ? Theme.t.hover : "transparent"; onClicked: Backend.openFolder(modelData.path)
                        Label { x: 10; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.weight: Font.DemiBold }
                        Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: modelData.where; secondary: true; font.pixelSize: 11 } } } }
            Grid { anchors.horizontalCenter: parent.horizontalCenter; columns: 2; columnSpacing: 18; rowSpacing: 6; topPadding: 10
                Repeater { model: ["Ctrl+P", "Go to a file", "Ctrl+Shift+P", "Every command", "Ctrl+Shift+F", "Search the project", "Ctrl+`", "The terminal", "F5", "Run"]
                    Label { required property string modelData; required property int index; text: modelData; font.pixelSize: 12; font.family: index % 2 === 0 ? win.mono : Theme.t.font
                        color: index % 2 === 0 ? Theme.t.accent : Theme.t.text_secondary } } } }

        // ---- the studio's first day: a checklist on the start page (Backend.studio, huginn_code_studio.py)
        Rectangle { id: studioView; objectName: "studioView"; anchors.fill: parent; z: 6; radius: 12; color: Theme.t.dark ? "#0B0D12" : "#F6F7F9"
            visible: (Backend.tabs.length === 0 && studioView.st.showing) || win.studioOpen
            readonly property var st: Backend.studio.state
            readonly property var steps: st.steps || []
            readonly property string projTab: win.studioTab
            Flickable { anchors.fill: parent; contentHeight: studioCol.height + 80; clip: true; boundsBehavior: Flickable.StopAtBounds
                Column { id: studioCol; y: 40; x: Math.max(24, (parent.width - width) / 2); width: Math.min(640, parent.width - 48); spacing: 14
                    Row { spacing: 12
                        Rectangle { width: 44; height: 44; radius: 13; color: studioView.st.allDone ? Qt.alpha(Theme.t.success, 0.18) : Theme.t.accent
                            Text { visible: !studioView.st.allDone; anchors.centerIn: parent; text: "{ }"; color: Theme.t.onAccent; font.family: win.mono; font.pixelSize: 16; font.bold: true }
                            Glyph { visible: studioView.st.allDone; anchors.centerIn: parent; name: "check"; size: 20; ink: Theme.t.success } }
                        Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                            Label { text: (studioView.st.allDone ? "STUDIO SETUP  ·  DONE" : "STUDIO SETUP  ·  " + (studioView.st.doneCount || 0) + " OF 5 DONE")
                                          + (studioView.st.skippedCount ? "  ·  " + studioView.st.skippedCount + " SKIPPED" : ""); font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                            Label { objectName: "studioTitle"; text: studioView.st.allDone ? (studioView.st.project ? studioView.st.project + " is ready" : "Forge is set up") : "Set up Forge for making games"; font.pixelSize: 22; font.weight: Font.Bold } } }
                    Label { visible: !studioView.st.allDone; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                        text: "What a studio needs on day one. Skip any step you don't need now (Set Up brings it back); Ctrl+Shift+P › Studio Setup brings all of this back." }
                    // the steps
                    Repeater { model: studioView.steps
                        Rectangle { id: srow; required property var modelData; required property int index
                            readonly property bool cur: studioView.st.current === modelData.id && !studioView.st.allDone
                            width: studioCol.width; height: srCol.height + 28; radius: 12
                            color: cur ? Qt.alpha(Theme.t.accent, 0.10) : Theme.t.hover; border.width: 1; border.color: cur ? Qt.alpha(Theme.t.accent, 0.6) : win.glassLine
                            opacity: modelData.skipped ? 0.55 : modelData.enabled || modelData.done ? 1 : 0.6
                            Column { id: srCol; x: 16; y: 14; width: parent.width - 32; spacing: 12
                                Item { width: parent.width; height: Math.max(36, srText.y + srText.height)
                                    Rectangle { y: 4; width: 26; height: 26; radius: 13; color: srow.modelData.done ? Qt.alpha(Theme.t.success, 0.18) : srow.cur ? Theme.t.accent : "transparent"
                                        border.width: srow.modelData.done || srow.cur ? 0 : 1.5; border.color: win.glassLine
                                        Glyph { visible: srow.modelData.done; anchors.centerIn: parent; name: "check"; size: 13; ink: Theme.t.success }
                                        Label { visible: !srow.modelData.done; anchors.centerIn: parent; text: srow.modelData.skipped ? "–" : srow.index + 1; font.pixelSize: 11; font.weight: Font.Bold; secondary: !srow.cur } }
                                    Label { x: 40; width: parent.width - 40 - srBtns.width - 10; text: srow.modelData.title + (srow.modelData.skipped ? "  ·  Skipped" : ""); font.weight: Font.DemiBold; font.pixelSize: 14 }
                                    Label { id: srText; x: 40; y: 21; width: parent.width - 40 - srBtns.width - 10; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: !srow.cur
                                        text: srow.modelData.text }
                                    Row { id: srBtns; anchors.right: parent.right; y: 2; spacing: 6
                                        readonly property bool live: !srow.modelData.skipped
                                        Btn { objectName: "studioUnskip-" + srow.modelData.id; visible: !!srow.modelData.skipped && !studioView.st.everyDone; text: "Set Up"; onClicked: Backend.studio.unskipStep(srow.modelData.id) }
                                        Btn { visible: srBtns.live && srow.modelData.id === "engine" && !srow.modelData.done && !srow.cur; text: "Get Godot"; onClicked: Backend.studio.getGodot() }
                                        Btn { visible: srBtns.live && srow.modelData.id === "deck" && !studioView.st.allDone; text: srow.modelData.done ? "Change" : "Pair a Deck…"; onClicked: { Backend.decks.checkAll(); win.ask("deck", {}) } }
                                        Btn { objectName: "studioBudget"; visible: srBtns.live && srow.modelData.id === "budget" && !srow.modelData.done; text: "Add"; enabled: srow.modelData.enabled
                                            onClicked: { var why = Backend.studio.addBudget(); if (why) toast.say(why, true) } }
                                        Btn { visible: srow.modelData.id === "budget" && srow.modelData.done; text: "Show"; onClicked: Backend.openRel("budgets.toml", 0, 0) }
                                        Btn { visible: srBtns.live && srow.modelData.id !== "deck" && srow.modelData.id !== "budget" && (srow.modelData.done || !srow.cur) && !(srow.modelData.id === "engine" && !srow.modelData.done) && !studioView.st.allDone
                                            text: srow.cur ? "Done" : srow.modelData.done ? "Change" : "Set Up"; onClicked: Backend.studio.pick(srow.modelData.id) }
                                        Btn { visible: srBtns.live && srow.modelData.id === "engine" && !srow.modelData.done && !srow.cur; text: "Unreal…"; onClicked: Backend.studio.pick("engine") }
                                        // this step alone, not the whole setup
                                        Btn { objectName: "studioSkip-" + srow.modelData.id; visible: srBtns.live && !srow.modelData.done; text: "Skip"; onClicked: Backend.studio.skipStep(srow.modelData.id) } } }
                                // 1: the engine
                                Column { visible: srow.cur && srow.modelData.id === "engine"; width: parent.width; spacing: 8
                                    Row { spacing: 10; width: parent.width
                                        Label { width: 70; anchors.verticalCenter: parent.verticalCenter; text: "Godot"; font.weight: Font.DemiBold; font.pixelSize: 12 }
                                        Label { width: parent.width - 80 - gBtn.width - 10; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                                            text: srow.modelData.godot ? "Godot " + srow.modelData.godot + " is here. Godot Manager keeps the versions each project needs." : "Not here yet: Godot Manager gets the official builds." }
                                        Btn { id: gBtn; text: srow.modelData.godot ? "Godot Versions…" : "Get Godot"; primary: !srow.modelData.godot; onClicked: Backend.studio.getGodot() } }
                                    Row { spacing: 10; width: parent.width
                                        Label { width: 70; anchors.verticalCenter: parent.verticalCenter; text: "Unreal"; font.weight: Font.DemiBold; font.pixelSize: 12 }
                                        Label { width: parent.width - 80 - uBtn.width - 10; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                                            text: srow.modelData.unreal ? "Unreal Engine " + srow.modelData.unreal + " is here." : "Built from Epic's source, or the Linux build: choose its folder (the one holding Engine/)." }
                                        Btn { id: uBtn; text: "Choose Folder…"; onClicked: win.ask("unreal", { now: Backend.build.unrealRoot || (Backend.home + "/UnrealEngine") }) } } }
                                // 2: Git
                                Column { visible: srow.cur && srow.modelData.id === "git"; width: parent.width; spacing: 8
                                    Row { spacing: 8; width: parent.width
                                        Field { id: gitName; objectName: "gitName"; width: (parent.width - 8) / 2; icon: "user"; placeholder: "Your name, as on commits"; text: srow.modelData.name || "" }
                                        Field { id: gitMail; objectName: "gitMail"; width: (parent.width - 8) / 2; icon: "mail"; placeholder: "Your e-mail"; text: srow.modelData.email || ""; onAccepted: gitSave.clicked() } }
                                    Row { spacing: 10; width: parent.width
                                        Label { width: parent.width - gitSave.width - lfsBtn.width - 20; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                                            text: srow.modelData.lfs ? "Git LFS is here: big art, sound and models stay out of the history, and can be locked." : "Git LFS keeps big art and sound out of the history, and lets people lock them." }
                                        Btn { id: lfsBtn; visible: !srow.modelData.lfs; text: "Add Git LFS"; onClicked: Backend.addTools("Git LFS") }
                                        Btn { id: gitSave; objectName: "gitSave"; primary: true; text: "Save"; onClicked: { var why = Backend.studio.saveGit(gitName.text, gitMail.text); if (why) toast.say(why, true) } } } }
                                // 3: the project
                                Column { objectName: "studioProject"; visible: srow.cur && srow.modelData.id === "project"; width: parent.width; spacing: 10
                                    Row { spacing: 2
                                        Seg { text: "Clone from Git"; on: studioView.projTab === "clone"; onClicked: win.studioTab = "clone" }
                                        Seg { text: "New Godot Project"; on: studioView.projTab === "new"; onClicked: win.studioTab = "new" }
                                        Seg { text: "Open a Folder"; on: studioView.projTab === "open"; onClicked: win.studioTab = "open" } }
                                    Row { visible: studioView.projTab === "clone"; spacing: 8; width: parent.width
                                        Field { id: cloneUrl; objectName: "cloneUrl"; width: parent.width - 168; icon: "link"; placeholder: "https://git.your-studio…/game.git, or git@host:team/game.git"; onAccepted: cloneBtn.clicked() }
                                        Field { id: cloneInto; width: 160; icon: "folder"; placeholder: "~/Games"; text: "~/Games" } }
                                    Row { visible: studioView.projTab === "clone"; spacing: 8; width: parent.width
                                        Column { width: parent.width - cloneBtn.width - termBtn.width - 16; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                                            Rectangle { visible: !!studioView.st.clone.url && !studioView.st.clone.failed && studioView.st.clone.progress < 100; width: parent.width; height: 4; radius: 2; color: win.glassLine
                                                Rectangle { width: parent.width * (studioView.st.clone.progress || 0) / 100; height: 4; radius: 2; color: Theme.t.accent } }
                                            Label { objectName: "cloneSays"; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12; color: studioView.st.clone.failed ? win.delInk : Theme.t.text_secondary
                                                text: studioView.st.clone.text || "It signs in the way your Git server does: an SSH key, or a token in the terminal if it asks." } }
                                        Btn { id: termBtn; visible: !!studioView.st.clone.auth || !!studioView.st.clone.there; text: studioView.st.clone.there ? "Open It" : "Clone in the Terminal"
                                            onClicked: studioView.st.clone.there ? Backend.studio.openCloned() : Backend.studio.cloneInTerminal() }
                                        Btn { id: cloneBtn; objectName: "cloneBtn"; primary: true; text: !!studioView.st.clone.url && !studioView.st.clone.failed && studioView.st.clone.progress < 100 && !studioView.st.clone.there ? "Cancel" : "Clone"
                                            onClicked: { if (text === "Cancel") { Backend.studio.cancelClone(); return } var why = Backend.studio.clone(cloneUrl.text, cloneInto.text); if (why) toast.say(why, true) } } }
                                    Row { visible: studioView.projTab === "new"; spacing: 8; width: parent.width
                                        Field { id: newName; objectName: "newName"; width: parent.width - 168; icon: "gamepad"; placeholder: "The game's name"; onAccepted: newBtn.clicked() }
                                        Field { id: newInto; width: 160; icon: "folder"; placeholder: "~/Games"; text: "~/Games" } }
                                    Row { visible: studioView.projTab === "new"; spacing: 8; width: parent.width
                                        Label { width: parent.width - newBtn.width - 8; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                                            text: "A Godot " + (studioView.steps.length && studioView.steps[0].godot ? studioView.steps[0].godot + " " : "") + "project with a 1280×800 window (the Steam Deck's), a main scene, and Git with LFS for art and sound." }
                                        Btn { id: newBtn; objectName: "newBtn"; primary: true; text: "Make It"; onClicked: { var why = Backend.studio.newProject(newName.text, newInto.text); if (why) toast.say(why, true) } } }
                                    Column { visible: studioView.projTab === "open"; spacing: 6; width: parent.width
                                        Btn { primary: true; text: "Open Folder…"; onClicked: { win.browseAt = Backend.home; win.ask("open") } }
                                        Repeater { model: Backend.recent.slice(0, 4)
                                            Pressable { required property var modelData; width: parent.width; height: 30; radius: 8; color: hovered ? Theme.t.hover : "transparent"; name: "Open " + modelData.name
                                                onClicked: Backend.openFolder(modelData.path)
                                                Label { x: 8; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.weight: Font.DemiBold; font.pixelSize: 12 }
                                                Label { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } text: modelData.where; secondary: true; font.pixelSize: 11 } } } } } } } }
                    // all done: try it
                    Column { visible: !!studioView.st.allDone && !!studioView.st.project; width: parent.width; spacing: 10; topPadding: 6
                        Label { text: "TRY IT"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                        Row { spacing: 8
                            Btn { objectName: "studioRun"; primary: true; text: "Run the Game"; onClicked: win.runTask("godot:run") }
                            Btn { visible: !!studioView.st.deck; text: "Run on " + studioView.st.deck; onClicked: win.runTask("deckrun:godot") }
                            Btn { text: "Run the Tests"; onClicked: { win.showPanel("tests"); Backend.runTests([]) } } } }
                    Row { spacing: 12; topPadding: 6
                        Btn { objectName: "studioSkip"; visible: !studioView.st.allDone && !win.studioOpen; text: "Skip Setup"; onClicked: Backend.studio.skip() }
                        Btn { objectName: "studioClose"; visible: !!studioView.st.allDone || win.studioOpen; text: studioView.st.allDone && studioView.st.scene ? "Close, and Open " + studioView.st.scene.split("/").pop() : "Close"
                            onClicked: { var sc = studioView.st.scene; win.studioOpen = false; if (studioView.st.allDone) Backend.studio.close(); if (studioView.st.allDone && sc) Backend.openRel(sc.substring(6), 0, 0) } }
                        Label { visible: !studioView.st.allDone && !win.studioOpen; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; secondary: true
                            text: "Forge's usual start page instead: Open Folder, recent projects" } } } } }
    }

    // ================================================================ the terminal
    Rectangle { visible: win.split; z: 4; x: slab.x + slab.width / 2 - 1; y: slab.y + 8; width: 2; height: slab.height - 16; radius: 1; color: win.glassLine }
    // the debugger's controls: in the bottom panel's header, or floating at the foot of the editor when the panel is closed
    component DebugButtons: Row { spacing: 2
        Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: win.dbg.state === "stopped" ? Theme.t.caution : Theme.t.success }
        Label { text: win.dbg.state === "stopped" ? "Paused" : win.dbg.state === "starting" ? "Starting…" : "Running"; font.pixelSize: 11; leftPadding: 4; rightPadding: 6; anchors.verticalCenter: parent.verticalCenter }
        Seg { icon: win.dbg.state === "stopped" ? "play" : "pause"; tip: win.dbg.state === "stopped" ? "Continue (F5)" : "Pause (F6)"; onClicked: win.dbg.state === "stopped" ? win.dbg.resume() : win.dbg.pause() }
        Seg { icon: "next"; tip: "Step over (F10)"; enabled: win.dbg.state === "stopped"; opacity: enabled ? 1 : 0.4; onClicked: win.dbg.stepOver() }
        Seg { icon: "down"; tip: "Step into (F11)"; enabled: win.dbg.state === "stopped"; opacity: enabled ? 1 : 0.4; onClicked: win.dbg.stepIn() }
        Seg { icon: "up"; tip: "Step out (Shift+F11)"; enabled: win.dbg.state === "stopped"; opacity: enabled ? 1 : 0.4; onClicked: win.dbg.stepOut() }
        Seg { icon: "refresh"; tip: "Restart"; onClicked: win.dbg.restart() }
        Seg { icon: "stop"; tip: "Stop (Shift+F5)"; danger: true; onClicked: win.dbg.stop() } }
    Rectangle { id: dbgBar; objectName: "dbgBar"; visible: win.dbg.active && !win.term; z: 9; y: slab.y + slab.height - height - 12; x: slab.x + (slab.width - width) / 2; height: 40; width: dbgFloat.width + 14; radius: 16
        color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
        DebugButtons { id: dbgFloat; x: 7; anchors.verticalCenter: parent.verticalCenter } }
    Rectangle { id: termBox; objectName: "termBox"; visible: win.term; x: slab.x; width: slab.width; height: Math.min(280, win.height * 0.34); y: slab.y + slab.height + 10; radius: 16
        color: !win.clear ? (Theme.t.dark ? "#0B0D10" : "#F7F8FA") : Theme.t.dark ? Qt.rgba(0.024, 0.028, 0.06, 0.8) : Qt.rgba(1, 1, 1, 0.88)
        border.width: 1; border.color: win.glassLine; clip: true
        property var sh: win.term && win.bottom === "terminal" ? Backend.terminal : null
        Row { x: 8; y: 6; spacing: 2; z: 3
            Seg { text: "Terminal"; on: win.bottom === "terminal"; onClicked: { win.bottom = "terminal"; Qt.callLater(function () { termKeys.forceActiveFocus() }) } }
            Seg { text: "Debug" + (win.dbg.active ? " ·" : ""); on: win.bottom === "debug"; onClicked: win.bottom = "debug" }
            Seg { objectName: "buildTab"; text: "Build" + (win.bld.running ? " ·" : win.bld.errors ? " " + win.bld.errors : ""); on: win.bottom === "build"; onClicked: win.bottom = "build" } }
        // ---- build: the project's tasks on the left, the running task's output on the right (a line that names a place opens it)
        Item { id: buildPanel; objectName: "buildPanel"; visible: win.bottom === "build"; anchors { fill: parent; topMargin: 42; leftMargin: 10; rightMargin: 10; bottomMargin: 8 }
            property string hint: ""                                        // what the task under the pointer would run
            readonly property var groupNames: ({ "build": "BUILD", "run": "RUN", "test": "TEST", "package": "PACKAGE", "clean": "CLEAN", "setup": "SET UP" })
            ListView { id: taskList; objectName: "taskList"; width: Math.min(280, parent.width * 0.3); height: parent.height; clip: true; boundsBehavior: Flickable.StopAtBounds; spacing: 1
                model: win.bld.tasks
                section.property: "group"
                section.delegate: Label { required property string section; x: 8; height: 22; verticalAlignment: Text.AlignBottom; text: buildPanel.groupNames[section] || section; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                delegate: Pressable { id: taskRow; required property var modelData; width: taskList.width - 6; height: 30; radius: 8
                    readonly property bool now: win.bld.running && win.bld.taskName === modelData.name
                    color: now ? Qt.alpha(Theme.t.accent, 0.2) : hovered ? Theme.t.hover : "transparent"
                    onClicked: win.runTask(modelData.id)
                    Rectangle { visible: taskRow.modelData.default; x: 4; anchors.verticalCenter: parent.verticalCenter; width: 4; height: 14; radius: 2; color: Theme.t.accent }
                    Label { x: 14; width: parent.width - 44; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: taskRow.modelData.name; font.pixelSize: 12
                        font.weight: taskRow.modelData.default ? Font.DemiBold : Font.Normal; color: taskRow.modelData.group === "setup" && !taskRow.modelData.command ? win.modInk : Theme.t.text }
                    Seg { visible: taskRow.hovered && !taskRow.modelData.default && taskRow.modelData.group === "build" && !!taskRow.modelData.command
                        anchors { right: parent.right; rightMargin: 2; verticalCenter: parent.verticalCenter } icon: "check"; tip: "Make this what Build (Ctrl+Shift+B) runs"; onClicked: win.bld.makeDefault(taskRow.modelData.id) }
                    onHoveredChanged: buildPanel.hint = hovered ? (modelData.detail ? modelData.detail + ":  " : "") + modelData.command : "" }
                footer: Column { width: taskList.width - 6; topPadding: 8; spacing: 2
                    Label { visible: toolRep.count > 0; x: 8; text: "TOOLS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                    Repeater { id: toolRep; model: win.bld.packs.filter(function (p) { return !p.ready })
                        Pressable { id: packRow; required property var modelData; width: taskList.width - 6; height: 30; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                            readonly property bool adding: Backend.addingTools.indexOf(modelData.name) >= 0
                            onClicked: if (!adding) Backend.addTools(modelData.name)
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "plus"; size: 12; ink: Theme.t.text_secondary }
                            Label { x: 30; width: parent.width - 36; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; secondary: packRow.adding; text: packRow.adding ? "Adding " + packRow.modelData.name + "…" : "Add " + packRow.modelData.name }
                            onHoveredChanged: buildPanel.hint = hovered ? modelData.about : "" } } }
                Label { visible: taskList.count === 0; y: 20; width: taskList.width - 12; x: 6; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                    text: Backend.root ? "Nothing to build was found here. Forge looks for project.godot, a .uproject, CMakeLists.txt, Cargo.toml, a Makefile, go.mod, package.json, or your own .huginn-tasks.json." : "Open a project folder to see what it can build." } }
            Rectangle { x: taskList.width + 4; width: 1; height: parent.height; color: Theme.t.islandLine }
            Item { x: taskList.width + 14; width: parent.width - x; height: parent.height
                Row { id: buildHead; height: 26; spacing: 6
                    Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; font.weight: Font.DemiBold; text: win.bld.taskName || "Build" }
                    Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; secondary: true; width: Math.min(implicitWidth, buildOut.width - 260); elide: Text.ElideRight
                        text: !win.bld.running && buildPanel.hint ? buildPanel.hint : win.bld.status }
                    Label { visible: win.bld.errors + win.bld.warnings > 0 && win.bld.running; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; color: win.bld.errors ? win.delInk : Theme.t.cautionText
                        text: (win.bld.errors ? win.bld.errors + (win.bld.errors === 1 ? " error" : " errors") : "") + (win.bld.errors && win.bld.warnings ? ", " : "") + (win.bld.warnings ? win.bld.warnings + (win.bld.warnings === 1 ? " warning" : " warnings") : "") } }
                Row { anchors.right: parent.right; height: 26; spacing: 2
                    Seg { visible: win.bld.running; icon: "stop"; tip: "Stop"; onClicked: win.bld.stop() }
                    Seg { visible: !win.bld.running && !!win.bld.taskName; icon: "refresh"; tip: "Run it again"; onClicked: win.bld.again() }
                    Seg { visible: win.bld.problems.length > 0; icon: "up"; tip: "Previous error (Shift+F8)"; onClicked: win.bld.step(-1) }
                    Seg { visible: win.bld.problems.length > 0; icon: "down"; tip: "Next error (F8)"; onClicked: win.bld.step(1) }
                    Seg { visible: !win.bld.running && buildOut.count > 0; icon: "trash"; tip: "Clear"; onClicked: win.bld.clear() } }
                ListView { id: buildOut; objectName: "buildOut"; y: 30; width: parent.width; height: parent.height - 30; clip: true; boundsBehavior: Flickable.StopAtBounds; model: win.bld.lines; reuseItems: true
                    property bool follow: true                                  // stay at the end while it runs, until you scroll up
                    onCountChanged: if (follow) Qt.callLater(positionViewAtEnd)
                    onMovementEnded: follow = atYEnd
                    delegate: Item { id: outRow; required property int index; required property string text; required property string kind; required property string path
                        width: buildOut.width; height: outText.height
                        Rectangle { anchors.fill: parent; visible: outMouse.containsMouse && !!outRow.path; color: Theme.t.hover; radius: 4 }
                        Text { id: outText; x: 4; width: parent.width - 8; wrapMode: Text.WrapAnywhere; textFormat: Text.PlainText; text: outRow.text; font.family: win.mono; font.pixelSize: 12; renderType: Text.NativeRendering
                            font.underline: outMouse.containsMouse && !!outRow.path
                            color: outRow.kind === "error" ? win.delInk : outRow.kind === "warning" ? Theme.t.cautionText : outRow.kind === "command" || outRow.kind === "note" ? Theme.t.text_secondary : outRow.kind === "done" ? win.addInk : Theme.t.text }
                        MouseArea { id: outMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: outRow.path ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: if (outRow.path) win.bld.open(outRow.index) } } }
                Label { visible: buildOut.count === 0; anchors.centerIn: parent; width: Math.min(460, parent.width - 20); wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                    text: "Choose a task, or press Ctrl+Shift+B to build. Errors in the output open the file at the line when clicked; F8 goes to the next one." } } }
        DebugButtons { objectName: "dbgDock"; visible: win.dbg.active; z: 3; y: 6; height: 32; anchors.horizontalCenter: parent.horizontalCenter }
        // ---- the debugger: where it stopped, what things hold, and a console
        Item { id: dbgPanel; visible: win.bottom === "debug"; anchors { fill: parent; topMargin: 42; leftMargin: 10; rightMargin: 10; bottomMargin: 8 }
            property string leftShows: "stack"                              // the left column: the call stack or the breakpoints
            property string midShows: "vars"                                // the middle one: the variables or the watched expressions
            readonly property bool idle: !win.dbg.active
            readonly property bool anyBps: Backend.breakpointList.length > 0 || win.dbg.functionBreakpoints.length > 0
            readonly property bool columns: !idle || anyBps || win.dbg.watches.length > 0
            Label { visible: !dbgPanel.columns && win.dbg.output.length === 0; anchors.centerIn: parent; secondary: true; width: 520; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
                text: "Click beside a line number to set a breakpoint (right-click for a condition or a logpoint), then press F5. Python uses debugpy; C, C++, Rust and Go use GDB or LLDB; C# uses netcoredbg."
                      + (Backend.launches.length ? "\n\nThis project's launch.json:" : "") }
            Flow { visible: !dbgPanel.columns && win.dbg.output.length === 0 && Backend.launches.length > 0; anchors { horizontalCenter: parent.horizontalCenter; top: parent.verticalCenter; topMargin: 44 } width: Math.min(parent.width - 40, 620); spacing: 6
                Repeater { model: Backend.launches
                    Seg { required property var modelData; text: modelData.name; on: modelData.chosen; opacity: modelData.ok ? 1 : 0.5
                        tip: modelData.ok ? (modelData.chosen ? "What F5 starts" : "Debug with this, and make it what F5 starts") : "Can't be started here: " + modelData.why
                        onClicked: Backend.startLaunch(modelData.name) } } }
            // ---- left: the call stack (each thread's) or the breakpoints
            Item { id: stackCol; visible: dbgPanel.columns; width: parent.width * 0.3; height: parent.height
                Row { id: leftTabs; spacing: 2; height: 24
                    Seg { objectName: "stackTab"; text: "Call Stack"; on: dbgPanel.leftShows === "stack" && !dbgPanel.idle; enabled: !dbgPanel.idle; opacity: enabled ? 1 : 0.5; onClicked: dbgPanel.leftShows = "stack" }
                    Seg { objectName: "bpTab"; text: "Breakpoints" + (dbgPanel.anyBps ? " " + (Backend.breakpointList.length + win.dbg.functionBreakpoints.length) : ""); on: dbgPanel.leftShows === "bps" || dbgPanel.idle; onClicked: dbgPanel.leftShows = "bps" } }
                Label { visible: dbgPanel.leftShows === "stack" && !dbgPanel.idle && !!win.dbg.reason; y: 28; width: parent.width; elide: Text.ElideRight; secondary: true; font.pixelSize: 11; text: win.dbg.reason }
                Flow { id: threadRow; visible: dbgPanel.leftShows === "stack" && !dbgPanel.idle && win.dbg.threads.length > 1; y: 46; width: parent.width; spacing: 3
                    Repeater { model: win.dbg.threads.slice(0, 12)
                        Seg { required property var modelData; text: modelData.name; on: win.dbg.thread === modelData.id; onClicked: win.dbg.pickThread(modelData.id) } } }
                ListView { objectName: "frameList"; visible: dbgPanel.leftShows === "stack" && !dbgPanel.idle; y: threadRow.visible ? threadRow.y + threadRow.height + 4 : 46; width: parent.width; height: parent.height - y; clip: true
                    model: win.dbg.frames; boundsBehavior: Flickable.StopAtBounds
                    delegate: Pressable { required property var modelData; width: ListView.view.width; height: 24; radius: 6
                        color: win.dbg.frame === modelData.id ? Qt.alpha(Theme.t.accent, 0.2) : (hovered ? Theme.t.hover : "transparent")
                        onClicked: win.dbg.selectFrame(modelData.id)
                        Text { x: 6; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 12; elide: Text.ElideRight; font.family: win.mono; font.pixelSize: 11; color: modelData.file ? Theme.t.text : Theme.t.text_secondary
                            text: modelData.name + "   " + modelData.short + (modelData.file ? ":" + (modelData.line + 1) : "") } } }
                // the breakpoints: exceptions to stop on, each breakpoint (tick to turn off), functions by name
                ListView { id: bpList; objectName: "breakpointList"; visible: dbgPanel.leftShows === "bps" || dbgPanel.idle; y: 30; width: parent.width; height: parent.height - y - 30; clip: true
                    boundsBehavior: Flickable.StopAtBounds; spacing: 1
                    header: Column { width: bpList.width; spacing: 1
                        Repeater { model: win.dbg.exceptionFilters
                            Pressable { required property var modelData; width: bpList.width; height: 24; radius: 6; color: hovered ? Theme.t.hover : "transparent"
                                onClicked: { win.dbg.chooseException(modelData.filter, !modelData.on); Backend.keepDebug() }
                                Text { x: 6; anchors.verticalCenter: parent.verticalCenter; text: parent.modelData.on ? "☑" : "☐"; color: parent.modelData.on ? Theme.t.accent : Theme.t.text_secondary; font.pixelSize: 13 }
                                Text { x: 26; width: parent.width - 30; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; color: Theme.t.text; text: "Stop on: " + parent.modelData.label } } }
                        Label { visible: win.dbg.exceptionFilters.length === 0 && dbgPanel.idle; width: bpList.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; bottomPadding: 4
                            text: "Which exceptions to stop on is offered once the debugger has started." } }
                    model: Backend.breakpointList.concat(win.dbg.functionBreakpoints.map(function (f) { return { fn: true, index: f.index, name: f.name, on: f.on } }))
                    delegate: Pressable { id: bpRow; required property var modelData; width: bpList.width; height: 26; radius: 6; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: if (!modelData.fn) Backend.openAt(modelData.path, modelData.line)
                        Text { x: 6; anchors.verticalCenter: parent.verticalCenter; text: bpRow.modelData.on ? "☑" : "☐"; color: bpRow.modelData.on ? Theme.t.danger : Theme.t.text_secondary; font.pixelSize: 13
                            MouseArea { anchors.fill: parent; anchors.margins: -4; onClicked: { if (bpRow.modelData.fn) win.dbg.enableFunction(bpRow.modelData.index, !bpRow.modelData.on); else Backend.enableBreakpoint(bpRow.modelData.path, bpRow.modelData.line, !bpRow.modelData.on); Backend.keepDebug() } } }
                        Text { x: 26; width: parent.width - 52; elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; textFormat: Text.PlainText
                            color: bpRow.modelData.on ? Theme.t.text : Theme.t.text_secondary
                            text: bpRow.modelData.fn ? "ƒ " + bpRow.modelData.name
                                  : bpRow.modelData.rel + ":" + (bpRow.modelData.line + 1) + (bpRow.modelData.log ? "   logs " + bpRow.modelData.log : bpRow.modelData.condition ? "   when " + bpRow.modelData.condition : "")
                                    + (bpRow.modelData.hit ? "   hit " + bpRow.modelData.hit : "") }
                        Text { visible: bpRow.hovered; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } text: "×"; font.pixelSize: 14; color: Theme.t.text_secondary
                            MouseArea { anchors.fill: parent; anchors.margins: -4; onClicked: { if (bpRow.modelData.fn) win.dbg.removeFunction(bpRow.modelData.index); else Backend.removeBreakpoint(bpRow.modelData.path, bpRow.modelData.line); Backend.keepDebug() } } } } }
                Row { visible: dbgPanel.leftShows === "bps" || dbgPanel.idle; y: parent.height - 26; spacing: 2
                    Seg { objectName: "addFunctionBp"; text: "+ Function"; tip: "Stop when a function by this name starts"; onClicked: win.ask("fnbreak") }
                    Seg { visible: dbgPanel.anyBps; text: "All Off"; onClicked: { win.dbg.enableAll(false); Backend.keepDebug(); Backend.refreshMarks() } }
                    Seg { visible: dbgPanel.anyBps; text: "All On"; onClicked: { win.dbg.enableAll(true); Backend.keepDebug(); Backend.refreshMarks() } }
                    Seg { visible: dbgPanel.anyBps; text: "Remove All"; danger: true; onClicked: win.sure({ title: "Remove every breakpoint?", text: "In every file of the project, and the function breakpoints too.", button: "Remove All", danger: true,
                                                                                                         act: function () { win.dbg.removeAll(); Backend.keepDebug(); Backend.refreshMarks(); return "" } }) } } }
            // ---- middle: the variables or the watched expressions
            Item { id: midCol; visible: dbgPanel.columns; x: stackCol.width + 12; width: parent.width * 0.36; height: parent.height
                Row { spacing: 2; height: 24
                    Seg { objectName: "varsTab"; text: "Variables"; on: dbgPanel.midShows === "vars"; onClicked: dbgPanel.midShows = "vars" }
                    Seg { objectName: "watchTab"; text: "Watch" + (win.dbg.watches.length ? " " + win.dbg.watches.filter(function (w) { return w.depth === 0 }).length : ""); on: dbgPanel.midShows === "watch"; onClicked: dbgPanel.midShows = "watch" } }
                property int editing: -1                                        // the variable row whose value is being typed
                ListView { id: varList; objectName: "varList"; visible: dbgPanel.midShows === "vars"; y: 30; width: parent.width; height: parent.height - 30; clip: true; model: win.dbg.variables; boundsBehavior: Flickable.StopAtBounds
                    Label { visible: dbgPanel.idle; anchors.centerIn: parent; secondary: true; font.pixelSize: 11; text: "What the variables hold shows here while the program is paused." }
                    delegate: Item { id: varRow; required property var modelData; required property int index; width: ListView.view.width; height: 22
                        Text { x: varRow.modelData.depth * 14; width: 12; anchors.verticalCenter: parent.verticalCenter; text: varRow.modelData.expandable ? (varRow.modelData.open ? "▾" : "▸") : ""; color: Theme.t.text_secondary; font.pixelSize: 11 }
                        Text { visible: midCol.editing !== varRow.index; x: varRow.modelData.depth * 14 + 14; width: parent.width - x; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; font.family: win.mono; font.pixelSize: 11; textFormat: Text.PlainText
                            color: varRow.modelData.scope ? Theme.t.text_secondary : Theme.t.text; font.weight: varRow.modelData.scope ? Font.DemiBold : Font.Normal
                            text: varRow.modelData.scope ? varRow.modelData.name : varRow.modelData.name + " = " + (varRow.modelData.shown || varRow.modelData.value)
                                  + (varRow.modelData.type && varRow.modelData.type !== varRow.modelData.shown ? "   " + varRow.modelData.type : "") }
                        TextBox { id: valBox; visible: midCol.editing === varRow.index; x: varRow.modelData.depth * 14 + 14; width: parent.width - x - 4; height: 22; mono: true
                            onVisibleChanged: if (visible) { text = varRow.modelData.value; Qt.callLater(focusIn) }
                            onAccepted: { midCol.editing = -1; win.dbg.setValue(varRow.modelData.parent || 0, varRow.modelData.name, text) }
                            Keys.onEscapePressed: midCol.editing = -1 }
                        MouseArea { anchors.fill: parent; enabled: midCol.editing !== varRow.index; acceptedButtons: Qt.LeftButton | Qt.RightButton
                            onClicked: function (m) {
                                if (m.button === Qt.RightButton && !varRow.modelData.scope) {
                                    var row = varRow.modelData, p = mapToItem(win.contentItem, m.x, m.y), items = [
                                        { text: "Add to Watch", act: function () { win.dbg.addWatch(row.expr || row.name); dbgPanel.midShows = "watch"; Backend.keepDebug() } },
                                        { text: "Copy Value", act: function () { Backend.copyText(row.value) } }]
                                    if (win.dbg.canSetValue) items.push({ text: "Set Value…", act: function () { midCol.editing = varRow.index } })
                                    win.menuFor = { items: items, x: p.x, y: p.y }
                                } else if (varRow.modelData.expandable) win.dbg.expand(varRow.modelData.ref) }
                            onDoubleClicked: if (!varRow.modelData.scope && win.dbg.canSetValue) midCol.editing = varRow.index } } }
                ListView { id: watchList; objectName: "watchList"; visible: dbgPanel.midShows === "watch"; y: 30; width: parent.width; height: parent.height - 30 - 34; clip: true; model: win.dbg.watches; boundsBehavior: Flickable.StopAtBounds
                    delegate: Item { id: wRow; required property var modelData; width: ListView.view.width; height: 22
                        HoverHandler { id: wHover }
                        Text { x: wRow.modelData.depth * 14; width: 12; anchors.verticalCenter: parent.verticalCenter; text: wRow.modelData.ref > 0 ? (wRow.modelData.open ? "▾" : "▸") : ""; color: Theme.t.text_secondary; font.pixelSize: 11 }
                        Text { x: wRow.modelData.depth * 14 + 14; width: parent.width - x - 20; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; font.family: win.mono; font.pixelSize: 11; textFormat: Text.PlainText
                            color: wRow.modelData.error ? Theme.t.text_secondary : Theme.t.text
                            text: (wRow.modelData.depth === 0 ? wRow.modelData.expr : wRow.modelData.name) + " = "
                                  + (wRow.modelData.error ? "not available (" + wRow.modelData.error + ")" : dbgPanel.idle || win.dbg.state !== "stopped" ? "…" : (wRow.modelData.shown || wRow.modelData.value)) }
                        MouseArea { anchors.fill: parent; onClicked: { if (wRow.modelData.depth === 0) win.dbg.expandWatch(wRow.modelData.watch); else if (wRow.modelData.expandable) win.dbg.expand(wRow.modelData.ref) }
                            onDoubleClicked: if (wRow.modelData.depth === 0) { watchBox.editing = wRow.modelData.watch; watchBox.text = wRow.modelData.expr; watchBox.focusIn() } }
                        Text { visible: wHover.hovered && wRow.modelData.depth === 0; anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } text: "×"; font.pixelSize: 14; color: Theme.t.text_secondary
                            MouseArea { anchors.fill: parent; anchors.margins: -4; onClicked: { win.dbg.removeWatch(wRow.modelData.watch); Backend.keepDebug() } } } } }
                TextBox { id: watchBox; objectName: "watchBox"; visible: dbgPanel.midShows === "watch"; y: parent.height - 32; width: parent.width; height: 30; mono: true
                    property int editing: -1
                    placeholder: editing >= 0 ? "Change the expression (empty removes it)" : "Add an expression to watch"
                    onAccepted: { if (editing >= 0) win.dbg.editWatch(editing, text); else win.dbg.addWatch(text); editing = -1; text = ""; Backend.keepDebug() }
                    Keys.onEscapePressed: { editing = -1; text = "" } } }
            // ---- right: the console
            Column { x: dbgPanel.columns ? midCol.x + midCol.width + 12 : 0; width: parent.width - x; height: parent.height; spacing: 4
                visible: !dbgPanel.idle || win.dbg.output.length > 0
                Row { width: parent.width; spacing: 6
                    Label { text: "CONSOLE"; secondary: true; font.pixelSize: 10; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                    Label { text: "Clear"; color: Theme.t.accent; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter; MouseArea { anchors.fill: parent; onClicked: win.dbg.clearConsole() } } }
                ListView { id: dcon; width: parent.width; height: parent.height - 52; clip: true; model: win.dbg.output; boundsBehavior: Flickable.StopAtBounds; onCountChanged: positionViewAtEnd()
                    delegate: Text { required property var modelData; width: dcon.width; wrapMode: Text.WrapAnywhere; font.family: win.mono; font.pixelSize: 11; textFormat: Text.PlainText; text: modelData.text
                        color: ({ error: win.delInk, info: Theme.t.text_secondary, input: Theme.t.accent, result: win.addInk })[modelData.kind] || Theme.t.text } }
                TextBox { width: parent.width; mono: true; placeholder: win.dbg.state === "stopped" ? "Type an expression to work it out here" : "The console answers while the program is paused"
                    onAccepted: { win.dbg.evaluate(text); text = "" } } } }
        Label { visible: !termBox.sh && win.bottom === "terminal"; anchors.centerIn: parent; secondary: true; text: demo ? "The terminal opens here (Ctrl+`)." : "The terminal needs the “pyte” library." }
        TextMetrics { id: tcell; font: tprobe.font; text: "MMMMMMMMMM" }
        Text { id: tprobe; visible: false; font.family: termBox.sh ? termBox.sh.font : win.mono; font.pixelSize: 13; text: "M" }
        ListView { id: tscreen; visible: win.bottom === "terminal"; anchors { fill: parent; margins: 10; leftMargin: 14; topMargin: 42 } clip: true; model: termBox.sh ? termBox.sh.rows : null; boundsBehavior: Flickable.StopAtBounds
            onWidthChanged: trefit.restart(); onHeightChanged: trefit.restart(); onCountChanged: positionViewAtEnd()
            delegate: Text { required property string line; width: tscreen.width; height: tprobe.height; textFormat: Text.RichText; text: line; font: tprobe.font; color: Theme.t.text; renderType: Text.NativeRendering }
            MouseArea { anchors.fill: parent; acceptedButtons: Qt.LeftButton | Qt.MiddleButton; onClicked: function (m) { termKeys.forceActiveFocus(); if (m.button === Qt.MiddleButton && termBox.sh) termBox.sh.paste() } } }
        Timer { id: trefit; interval: 80; onTriggered: if (termBox.sh) termBox.sh.fit(Math.floor(tscreen.width / (tcell.advanceWidth / 10)), Math.floor(tscreen.height / tprobe.height)) }
        onShChanged: trefit.restart()
        Item { id: termKeys; focus: false
            Keys.onPressed: function (e) {
                if (!termBox.sh) return
                if ((e.modifiers & Qt.ControlModifier) && (e.key === Qt.Key_QuoteLeft || e.key === Qt.Key_AsciiTilde) && (e.modifiers & Qt.ShiftModifier)) { win.newTerm(); e.accepted = true; return }
                if ((e.modifiers & Qt.ControlModifier) && e.key === Qt.Key_QuoteLeft) { win.toggleTerm(); e.accepted = true; return }
                if ((e.modifiers & Qt.ControlModifier) && (e.key === Qt.Key_PageDown || e.key === Qt.Key_PageUp)) { win.nextTerm(e.key === Qt.Key_PageDown ? 1 : -1); e.accepted = true; return }
                if ((e.modifiers & Qt.ControlModifier) && (e.modifiers & Qt.ShiftModifier)) { if (e.key === Qt.Key_V) termBox.sh.paste(); else if (e.key === Qt.Key_C) termBox.sh.copyAll(); e.accepted = true; return }
                termBox.sh.key(e.key, e.modifiers, e.text); e.accepted = true } }
        // the terminals: a tab each (its folder, from the shell's title), × closes one, + opens another
        Row { id: termTabs; objectName: "termTabs"; visible: win.bottom === "terminal" && Backend.terminals.length > 0; z: 3; spacing: 2
            anchors { right: parent.right; rightMargin: 40; top: parent.top; topMargin: 6 }
            Repeater { model: Backend.terminals
                Pressable { id: tt; required property var modelData; required property int index; objectName: "termTab" + index
                    readonly property bool front: index === Backend.terminalIndex
                    width: Math.min(150, ttLabel.implicitWidth + (ttX.visible ? 40 : 22)); height: 26; radius: 8
                    name: "Terminal " + (index + 1) + (win.termName(modelData) ? ": " + win.termName(modelData) : "")
                    Accessible.checkable: true; Accessible.checked: front
                    color: front ? Qt.alpha(Theme.t.accent, 0.18) : hovered ? Theme.t.hover : "transparent"
                    onClicked: { Backend.pickTerminal(index); Qt.callLater(function () { termKeys.forceActiveFocus() }) }
                    Label { id: ttLabel; x: 10; width: parent.width - (ttX.visible ? 34 : 18); elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11
                        text: win.termName(tt.modelData) ? (tt.index + 1) + "  " + win.termName(tt.modelData) : "Terminal " + (tt.index + 1); font.weight: tt.front ? Font.DemiBold : Font.Normal }
                    Pressable { id: ttX; visible: tt.hovered || tt.front; anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } width: 18; height: 18; radius: 9
                        name: "Close terminal " + (tt.index + 1); color: hovered ? Theme.t.hover : "transparent"; onClicked: Backend.closeTerminal(tt.index)
                        Glyph { anchors.centerIn: parent; name: "x"; size: 9 } } } }
            Pressable { objectName: "termNew"; width: 26; height: 26; radius: 8; name: "New terminal"; color: hovered ? Theme.t.hover : "transparent"; onClicked: win.newTerm()
                Glyph { anchors.centerIn: parent; name: "plus"; size: 12 } } }
        Pressable { anchors { right: parent.right; top: parent.top; margins: 8 } width: 26; height: 26; radius: 13; name: "Hide the panel"; color: hovered ? Theme.t.hover : "transparent"
            onClicked: win.toggleTerm()
            Glyph { anchors.centerIn: parent; name: "x"; size: 11 } } }

    // ================================================================ the status line: a row of small islands
    // The branch, the problems and whatever is going on at the left; where the cursor is, wrapping and the language
    // at the right. Each one is a way in: the branches, the problems, Go to Line, wrapping, the language's helper.
    // a slider for a shader's number: drag, click, or the arrow keys (Shift: ten steps); to the screen reader, a slider
    component Knob: Item { id: kb
        property real from: 0; property real to: 1; property real step: 0; property real value: 0; property bool whole: false
        property string label: ""; property string name: ""
        signal moved(real x)
        readonly property real frac: to > from ? Math.max(0, Math.min(1, (value - from) / (to - from))) : 0
        function snap(x) { x = Math.max(from, Math.min(to, x)); if (whole) return Math.round(x); if (step > 0) x = from + Math.round((x - from) / step) * step; return Math.round(x * 10000) / 10000 }
        function nudge(k) { var st = step > 0 ? step : whole ? 1 : (to - from) / 100; moved(snap(value + k * st)) }
        height: 20; activeFocusOnTab: true
        Accessible.role: Accessible.Slider; Accessible.name: name; Accessible.description: String(value); Accessible.focusable: true
        Accessible.onIncreaseAction: nudge(1); Accessible.onDecreaseAction: nudge(-1)
        Keys.onPressed: function (e) { var k = (e.modifiers & Qt.ShiftModifier) ? 10 : 1
            if (e.key === Qt.Key_Right || e.key === Qt.Key_Up) { nudge(k); e.accepted = true } else if (e.key === Qt.Key_Left || e.key === Qt.Key_Down) { nudge(-k); e.accepted = true } }
        Label { id: kbL; visible: kb.label !== ""; width: 14; anchors.verticalCenter: parent.verticalCenter; text: kb.label; font.pixelSize: 10; secondary: true }
        Rectangle { id: kbTrack; x: kbL.visible ? 18 : 0; width: parent.width - x; height: 6; radius: 3; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.hover
            Rectangle { width: parent.width * kb.frac; height: parent.height; radius: 3; color: Theme.t.accent }
            Rectangle { x: parent.width * kb.frac - 7; width: 14; height: 14; radius: 7; anchors.verticalCenter: parent.verticalCenter; color: "#FFFFFF"; border.width: kb.activeFocus ? 2 : 1; border.color: kb.activeFocus ? Theme.t.accent : Theme.t.islandLine }
            MouseArea { anchors.fill: parent; anchors.margins: -8; preventStealing: true
                function at(m) { kb.forceActiveFocus(); kb.moved(kb.snap(kb.from + (kb.to - kb.from) * Math.max(0, Math.min(1, m.x / kbTrack.width)))) }
                onPressed: function (m) { at(m) } onPositionChanged: function (m) { if (pressed) at(m) } } } }
    component StatusPill: Pressable { height: 28; radius: 14; color: hovered ? win.glassHover : win.glass; border.width: 1; border.color: win.glassLine }
    Item { id: statusBar; objectName: "statusBar"; visible: !win.zen; x: 12; width: parent.width - 24; y: parent.height - 12 - height; height: 28
        Row { id: statusLeft; spacing: 8; width: parent.width - statusRight.width - 16; height: parent.height; clip: true
            StatusPill { objectName: "branchPill"; visible: Backend.isGit; width: brRow.width + 24; onClicked: win.ask("branches")
                Row { id: brRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Glyph { name: "route"; size: 12; ink: Theme.t.accent; anchors.verticalCenter: parent.verticalCenter }
                    Label { text: Backend.branch + (Backend.changes.length ? " · " + Backend.changes.length + " changed" : ""); font.pixelSize: 11 } } }
            StatusPill { objectName: "gamePill"; visible: !!Backend.game.state.running; width: gpRow.width + 24; onClicked: win.showPanel("game")
                name: "The running game: " + (Backend.game.state.name || "") + ", " + Backend.game.hitches.length + " stutters"
                Row { id: gpRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: win.addInk }
                    Label { font.pixelSize: 11; text: (Backend.game.state.name || "The game") + (Backend.game.state.fps ? " · " + Backend.game.state.fps + " fps" : "")
                        + (Backend.game.hitches.length ? " · " + Backend.game.hitches.length + (Backend.game.hitches.length === 1 ? " stutter" : " stutters") : "") } } }
            StatusPill { objectName: "problemsPill"; width: prRow.width + 24; onClicked: win.showPanel("problems")
                Row { id: prRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: Backend.problems.length ? win.delInk : Backend.scenes.broken.length ? Theme.t.caution : win.addInk }
                    Label { text: Backend.problems.length ? Backend.problems.length + (Backend.problems.length === 1 ? " problem" : " problems")
                                : Backend.scenes.broken.length ? Backend.scenes.broken.length + (Backend.scenes.broken.length === 1 ? " path points" : " paths point") + " at nothing" : "No problems"; font.pixelSize: 11 } } }
            StatusPill { objectName: "remotePill"; visible: !!Backend.remote.spec; width: rmRow.width + 24; color: hovered ? win.glassHover : Qt.tint(win.glass, Qt.alpha(Theme.t.accent, 0.18)); onClicked: win.openPalette(">Remote")
                Row { id: rmRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: Backend.remote.connected ? win.addInk : win.delInk }
                    Label { font.pixelSize: 11; text: "SSH: " + (Backend.remote.spec || "") + (Backend.remote.connected ? "" : "  (not connected)") } } }
            StatusPill { objectName: "containerPill"; visible: !!Backend.container.has && !Backend.remote.spec; width: bxRow.width + 24
                color: hovered ? win.glassHover : !!Backend.container.running ? Qt.tint(win.glass, Qt.alpha(Theme.t.accent, 0.18)) : win.glass; onClicked: !!Backend.container.running ? win.openPalette(">Container") : win.containerAsk()
                Row { id: bxRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { visible: !!Backend.container.running || !!Backend.container.starting; width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: Backend.container.running ? win.addInk : Theme.t.text_secondary }
                    Label { font.pixelSize: 11; text: Backend.container.running ? "Container: " + Backend.container.title : Backend.container.starting ? "Container: starting…" : "Open in Container" } } }
            StatusPill { objectName: "vcsPill"; visible: !!win.tab && !!Backend.fileVcs.text; width: vcRow.width + 24
                onClicked: if (Backend.fileVcs.state === "needs") { var why = Backend.claimFile(Backend.current); if (why) toast.say(why, true) } else win.showPanel("git")
                Row { id: vcRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Glyph { name: Backend.fileVcs.state === "mine" ? "unlock" : "lock"; size: 11; anchors.verticalCenter: parent.verticalCenter
                        ink: Backend.fileVcs.state === "mine" ? win.addInk : Backend.fileVcs.state === "blocked" ? win.delInk : Theme.t.caution }
                    Label { font.pixelSize: 11; text: Backend.fileVcs.text || "" } } }
            StatusPill { objectName: "buildPill"; visible: win.bld.running || win.bld.errors + win.bld.warnings > 0; width: bpRow.width + 24; onClicked: win.showBuild()
                Row { id: bpRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: win.bld.running ? win.modInk : win.bld.errors ? win.delInk : Theme.t.caution }
                    Label { font.pixelSize: 11; text: win.bld.running ? "Building…" : win.bld.errors ? win.bld.errors + (win.bld.errors === 1 ? " build error" : " build errors") : win.bld.warnings + (win.bld.warnings === 1 ? " build warning" : " build warnings") } } }
            Rectangle { objectName: "crumbs"; visible: !!win.tab && win.crumbs.length > 0; height: 28; radius: 14; width: crumbRow.width + 8; color: win.glass; border.width: 1; border.color: win.glassLine
                Row { id: crumbRow; x: 4; spacing: 0; anchors.verticalCenter: parent.verticalCenter
                    Repeater { model: win.crumbs
                        Pressable { required property var modelData; required property int index; width: crL.width + 14; height: 22; radius: 11; color: hovered ? Theme.t.hover : "transparent"
                            onClicked: { var v = win.view(); if (v) v.goTo(modelData.line, 0) }
                            Label { id: crL; anchors.centerIn: parent; text: (index ? "› " : "") + modelData.name; font.pixelSize: 11; font.family: win.mono; secondary: index < win.crumbs.length - 1 } } } } }
            Label { visible: Backend.busy !== ""; anchors.verticalCenter: parent.verticalCenter; leftPadding: 4; text: Backend.busy + "…"; font.pixelSize: 11; secondary: true } }
        Row { id: statusRight; visible: !!win.tab; anchors { right: parent.right; verticalCenter: parent.verticalCenter } spacing: 8
            StatusPill { objectName: "cursorPill"; width: curL.width + 24; onClicked: win.openPalette(":")
                Label { id: curL; anchors.centerIn: parent; font.pixelSize: 11; secondary: true
                    text: ["Ln " + win.curLine + ", Col " + win.curCol, (Backend.status.indent || "") + (Backend.status.config ? " (.editorconfig)" : ""), Backend.status.encoding || "", Backend.status.eol || ""]
                          .filter(function (t) { return t !== "" }).join("  ·  ") } }
            StatusPill { objectName: "wrapPill"; width: wrapL.width + 24; onClicked: Backend.setWrap(!Backend.wrap)
                Label { id: wrapL; anchors.centerIn: parent; text: Backend.wrap ? "Wrap" : "No wrap"; font.pixelSize: 11; secondary: true } }
            StatusPill { objectName: "langPill"; width: lgRow.width + 24; onClicked: win.ask("langs", { mode: "manage" })
                Row { id: lgRow; x: 12; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: win.tab ? win.langInk(win.tab.lang) : "transparent" }
                    Label { text: (Backend.status.lang || "") + (Backend.status.server ? "  ·  " + Backend.status.server : ""); font.pixelSize: 11; font.weight: Font.DemiBold } } } } }
}
