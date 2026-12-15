"""Forge: debug expressions and language server edits."""
import re


INLINE_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
INLINE_OBJECT = re.compile(r"<(?:[\w.]+\.)?(\w+) (?:object|instance) at 0x[0-9a-fA-F]+>")
INLINE_FLOW = re.compile(r"(\}\s*)?(if|else|elif|for|foreach|while|switch|match|catch|try|do|with|loop|unsafe|lock|using)\b")
INLINE_HEAD = re.compile(r"^(async\s+)?(def|func|fn|function|static\s+func|pub(\(crate\))?\s+fn|override\s+func)\b|\)\s*(const\s*)?(->[^{]*)?\{?\s*$")


def inline_values(lines: list, stop: int, values: dict, reach: int = 60) -> list:
    """The values beside the code while paused: for each line of the function that stopped, from its first line (the
    nearest line above, less indented, that starts a function) to the line it stopped at, the variables on that
    line that the frame holds: [{line, text: "x = 5, name = 'Astrid'"}]."""
    if not values or not (0 <= stop < len(lines)):
        return []

    def indent(t: str) -> int:
        return len(t) - len(t.lstrip(" \t"))
    deep, start = indent(lines[stop]), max(0, stop - 30)
    for k in range(stop - 1, max(-1, stop - reach), -1):
        t = lines[k]
        if t.strip() and indent(t) < deep and INLINE_HEAD.search(t.strip()) and not INLINE_FLOW.match(t.strip()):
            start = k
            break
    out = []
    for k in range(start, stop + 1):
        code = lines[k].strip()
        if not code or code.startswith(("#", "//", "/*", "*")):
            continue
        names = []
        for w in INLINE_WORD.findall(code):
            if w in values and w not in names:
                names.append(w)
        if names:
            shown = []
            for w in names:
                v = " ".join(str(values[w]).split())
                obj = INLINE_OBJECT.fullmatch(v)                  # (Python's <game.Enemy object at 0x7f…>: just Enemy)
                if obj:
                    v = obj.group(1)
                shown.append(f"{w} = {v if len(v) <= 40 else v[:39] + '…'}")
            out.append({"line": k, "text": ", ".join(shown)[:160]})
    return out


DEBUG_EXPR = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:(?:\.|->|::)[A-Za-z_][A-Za-z0-9_]*)*")


def debug_expression(text: str, col: int) -> str:
    """The expression under the pointer for the debugger: the name there, with what it's a member of (self.speed,
    player->hp, Game::state), up to the name the pointer is on."""
    for m in DEBUG_EXPR.finditer(text or ""):
        if m.start() <= col < m.end():
            expr = m.group(0)
            ends = [k.end() for k in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", expr)]
            cut = next((e for e in ends if m.start() + e > col), len(expr))
            return expr[:cut]
    return ""


def lsp_edit_ok(e) -> bool:
    """An LSP TextEdit: {range: {start: {line, character}, end: {…}}, newText}."""
    try:
        r = e["range"]
        return isinstance(e.get("newText"), str) and all(isinstance(r[k][f], int) and r[k][f] >= 0 for k in ("start", "end") for f in ("line", "character"))
    except (KeyError, TypeError, AttributeError):
        return False
