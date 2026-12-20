import {EditorState, EditorSelection} from "@codemirror/state"
import {EditorView, keymap, forgeBase, lineNumbers} from "@codemirror/view"
import {history, defaultKeymap, historyKeymap, simplifySelection, toggleComment} from "@codemirror/commands"
import {selectNextOccurrence, searchKeymap} from "@codemirror/search"
import {autocompletion, closeCompletion, startCompletion} from "@codemirror/autocomplete"
import {indentUnit} from "@codemirror/language"
import {gdscript, spans} from "./gdscript.js"

const tabs = new Map()
let view, active = "", pending = [], scheduled = false
let cursors = null
let request = 0, query, timing = false, keys = []

function send(type, fields = {}) {
  window.webkit.messageHandlers.forge.postMessage(JSON.stringify({v: 1, doc: active, type, ...fields}))
}

function report() {
  scheduled = false
  if (!pending.length) return
  const tab = tabs.get(active)
  const changes = pending
  pending = []
  send("changed", {base: tab.version++, changes})
  if (cursors) send("cursors", {selections: cursors})
  cursors = null
}

function update(change) {
  if (change.docChanged) {
    // fromB is the position after all preceding changes in this transaction.
    change.changes.iterChanges((from, to, fromB, toB, inserted) => {
      pending.push([fromB, fromB + to - from, inserted.toString()])
    })
    if (!scheduled) {
      scheduled = true
      requestAnimationFrame(() => {
        report()
        if (keys.length) {
          const now = performance.now()
          send("timing", {ms: keys.map(start => now - start)})
          keys = []
        }
      })
    }
  }
  if (change.selectionSet || change.docChanged) {
    const selection = change.state.selection
    const ranges = [selection.main, ...selection.ranges.filter(r => r !== selection.main)]
    const selections = ranges.map(r => [r.anchor, r.head])
    if (pending.length) cursors = selections
    else send("cursors", {selections})
  }
}

function shortcut(key, id, edit) {
  return {key, preventDefault: true, run(editor) {
    const ok = !edit || edit(editor)
    if (ok) send("command", {id})
    return true
  }}
}

function complete(context) {
  return new Promise(resolve => {
    query = {resolve, from: context.pos, id: ++request, start: performance.now()}
    send("wants", {what: "completion", at: context.pos, req: request, sent: Date.now()})
  })
}

const extensions = [
  gdscript, history(), lineNumbers(), EditorState.allowMultipleSelections.of(true),
  EditorView.contentAttributes.of({"aria-label": "GDScript editor"}),
  EditorView.updateListener.of(update),
  keymap.of([
    shortcut("Ctrl-Shift-p", "palette"), shortcut("Ctrl-s", "save"),
    shortcut("Ctrl-Tab", "next"), shortcut("Ctrl-Shift-Tab", "previous"),
    shortcut("Ctrl-d", "add-cursor", selectNextOccurrence),
    shortcut("Ctrl-/", "comment", toggleComment),
    shortcut("Escape", "single-cursor", simplifySelection),
    ...defaultKeymap, ...historyKeymap, ...searchKeymap
  ]),
  autocompletion({override: [complete], activateOnTyping: false, updateSyncTime: 0})
]

function show(id, req) {
  report()
  if (view && id !== active) tabs.get(active).state = view.state
  active = id
  const state = tabs.get(id).state
  if (view) view.setState(state)
  else view = new EditorView({state, parent: document.querySelector("main")})
  view.focus()
  requestAnimationFrame(() => send("paint", {req}))
}

function answer(msg) {
  if (!query || query.id !== msg.req || msg.items.length !== 200) throw Error("Unexpected answer")
  const {start, resolve, from} = query
  query = null
  // Observe CodeMirror's own completion list, not just the response arriving.
  const observer = new MutationObserver(() => {
    const option = view.dom.querySelector(".cm-tooltip-autocomplete li")
    if (!option) return
    observer.disconnect()
    requestAnimationFrame(() => {
      if (!option.getBoundingClientRect().height) throw Error("Completion list is hidden")
      send("listed", {req: msg.req, ms: performance.now() - start})
      // Keep the list mounted through the GTK paint acknowledgement.
    })
  })
  observer.observe(view.dom, {childList: true, subtree: true})
  resolve({from, options: msg.items, filter: false})
}

function receive(json) {
  const m = JSON.parse(json)
  if (m.type === "attach") {
    if (active === m.doc) report()
    const state = EditorState.create({doc: m.text, extensions: [extensions,
      EditorState.readOnly.of(m.readOnly), EditorState.tabSize.of(m.tabSize), indentUnit.of(m.indentUnit)]})
    tabs.set(m.doc, {state, version: m.version})
    if (m.show) show(m.doc, m.req)
    return
  }
  if (m.type === "show") return show(m.doc, m.req)
  if (m.doc !== active) throw Error("Wrong tab")
  switch (m.type) {
    case "flush":
    case "snapshot": {
      report()
      const reply = {version: tabs.get(active).version, req: m.req}
      if (m.type === "snapshot") reply.text = view.state.doc.toString()
      send(m.type === "flush" ? "flushed" : "snapshotted", reply)
      break
    }
    case "answer": answer(m); break
    case "dismiss": closeCompletion(view); break
    case "complete": startCompletion(view); break
    case "colours": send("colours", {spans: spans(view.state.doc.toString())}); break
    case "position":
      timing = m.timing
      keys = []
      view.focus()
      view.dispatch({selection: EditorSelection.single(m.anchor, m.head),
                     effects: EditorView.scrollIntoView(m.head, {y: "center"})})
      break
  }
}

if (typeof document !== "undefined") {
  document.addEventListener("keydown", event => {
    if (timing && !event.ctrlKey && !event.altKey && !event.metaKey && event.key.length === 1) {
      keys.push(performance.now())
    }
  }, true)
  window.addEventListener("error", event => send("error", {text: event.message}))
  window.forge = {receive}
  send("ready", {bundleVersion: "g0-1"})
} else {
  // Build time only. Capture the identical module order and generated class
  // names used by this bundle. The custom scheme permits only external CSS.
  const state = EditorState.create({extensions})
  const modules = state.facet(EditorView.styleModule).concat(forgeBase).reverse()
  console.log(modules.map(module => module.getRules()).join("\n"))
}
