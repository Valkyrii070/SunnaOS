import {EditorState} from "@codemirror/state"
import {StreamLanguage, HighlightStyle, syntaxHighlighting} from "@codemirror/language"
import {Tag, highlightTree} from "@lezer/highlight"
import words from "./keywords.json" with {type: "json"}

// Keep the exported list intact so changes to Forge's source are easy to see.
const retired = new Set(["export", "onready", "tool", "master", "puppet", "remote", "yield"])
const keywords = new Set(words.filter(word => !retired.has(word)))
const kinds = ["key", "type", "number", "string", "deco", "comment", "func", "br0", "br1", "br2"]
const tokenTable = Object.fromEntries(kinds.map(kind => [kind, Tag.define()]))
const style = HighlightStyle.define(kinds.map(kind => ({tag: tokenTable[kind], class: "gd-" + kind})))

function stringBody(stream, state, quote) {
  while (!stream.eol()) {
    if (stream.match(quote)) {
      state.quote = ""
      return "string"
    }
    if (stream.next() === "\\") stream.next()
  }
  if (quote.length === 3) state.quote = quote
  return "string"
}

export const mode = StreamLanguage.define({
  name: "gdscript",
  languageData: {commentTokens: {line: "#"}},
  tokenTable: {...tokenTable, gdType: tokenTable.type},
  mergeTokens: false,
  startState: () => ({quote: "", depth: 0, declaration: ""}),
  token(stream, state) {
    if (state.quote) return stringBody(stream, state, state.quote)
    if (stream.eatSpace()) return null
    if (stream.eat("#")) {
      stream.skipToEnd()
      return "comment"
    }
    const opening = stream.match(/^[&^r]?("""|'''|"|')/)
    if (opening) return stringBody(stream, state, opening[1])
    if (stream.match(/^@\w+|^[$%](?:"(?:[^"\\]|\\.)*"|[A-Za-z_][\w/]*)/)) return "deco"
    if (stream.match(/^0[xX][\da-fA-F_]+|^0[bB][01_]+|^\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?/)) return "number"
    const word = stream.match(/^[A-Za-z_]\w*/)
    const declaration = state.declaration
    state.declaration = ""
    if (word) {
      const name = word[0]
      if (keywords.has(name)) {
        if (name === "class_name") state.declaration = "gdType"
        if (name === "func" || name === "signal") state.declaration = "func"
        return "key"
      }
      if (declaration) return declaration
      if (/^(bool|int|float)$/.test(name)) return "gdType"
      if (stream.peek() === "(") return "func"
      return /^[A-Z]./.test(name) ? "gdType" : null
    }
    const ch = stream.next()
    if ("([{".includes(ch)) return "br" + (state.depth++ % 3)
    if (")]}".includes(ch)) {
      state.depth = Math.max(0, state.depth - 1)
      return "br" + (state.depth % 3)
    }
    return null
  }
})

export const gdscript = [mode, syntaxHighlighting(style)]

// Use the same syntax tree and highlighter as the displayed editor, including
// lines outside the viewport. A triple-quoted token can cross a line boundary.
export function spans(text) {
  const doc = EditorState.create({doc: text}).doc
  const rows = []
  highlightTree(mode.parser.parse(text), style, (start, end, cls) => {
    while (start < end) {
      const line = doc.lineAt(start)
      const stop = Math.min(end, line.to)
      if (stop > start) rows.push([line.number, start - line.from, stop - line.from, cls.slice(3)])
      start = stop + 1
    }
  })
  return rows
}
