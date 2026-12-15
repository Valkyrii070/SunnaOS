"""Godot's text scenes and resources (.tscn, .tres), read and written back as Godot writes them, for Forge:
  - what changed in a scene, in words: "Player › speed: 300 → 350", a node added, a connection gone;
  - a scene with a merge conflict settled object by object (three-way, a property at a time; only real clashes
    are asked about);
  - the places in scenes that use a script's function, signal or exported variable (Find All References, Rename);
  - res:// paths kept right when files move, and the ones that point at nothing found.

The format (resource_format_text.cpp in Godot's source): a header [gd_scene …] or [gd_resource …], then sections:
[ext_resource …], [sub_resource …] and their `key = value` lines, [node name= type= parent= instance=…] and its
properties, [connection signal= from= to= method=…], [editable path=…], and in a .tres [resource]. A value can run
over several lines (a long array, a string with line breaks)."""
from __future__ import annotations

import re
from pathlib import Path

SCENE_SUFFIXES = (".tscn", ".tres", ".escn")
TEXT_SUFFIXES = (".tscn", ".tres", ".escn", ".gd", ".gdshader", ".gdshaderinc", ".godot", ".cfg", ".import", ".cs", ".json", ".gdextension", ".remap")
SKIP_DIRS = {".godot", ".import", ".git", "node_modules"}
REF = re.compile(r'(Ext|Sub)Resource\(\s*"([^"]+)"\s*\)')
RES_PATH = re.compile(r'"(res://[^"\n]*)"')
NOISE = {"load_steps"}                                      # header bits that change with the file, not with what it means


# ------------------------------------------------------------------------------------------- reading
class Section:
    __slots__ = ("kind", "attrs", "props", "gap", "raw", "line", "end", "changed", "loose")

    def __init__(self, kind: str, attrs: list, line: int = 0):
        self.kind, self.attrs, self.props, self.gap, self.raw, self.line, self.end, self.changed = kind, attrs, [], None, "", line, line, False
        self.loose = []                                     # lines in it that aren't key = value (a comment): (before which property, the line)

    def get(self, key: str, default=None):
        for k, v in self.attrs:
            if k == key:
                return unquote(v)
        return default

    def raw_attr(self, key: str):
        return next((v for k, v in self.attrs if k == key), None)

    def set_attr(self, key: str, raw_value) -> None:
        for n, (k, _v) in enumerate(self.attrs):
            if k == key:
                if raw_value is None:
                    self.attrs.pop(n)
                else:
                    self.attrs[n] = (k, raw_value)
                self.changed = True
                return
        if raw_value is not None:
            self.attrs.append((key, raw_value))
            self.changed = True

    def prop(self, key: str):
        return next((p[1] for p in self.props if p[0] == key), None)

    def props_map(self) -> dict:
        return {p[0]: p[1] for p in self.props}

    def header(self) -> str:
        return "[" + " ".join([self.kind] + [f"{k}={v}" for k, v in self.attrs]) + "]"

    def text(self) -> str:
        if self.raw and not self.changed:
            return self.raw
        out = [self.header()]
        for n, (k, v, *_l) in enumerate(self.props):
            out += [ln for at, ln in self.loose if at == n]
            out.append(f"{k} = {v}")
        out += [ln for at, ln in self.loose if at >= len(self.props)]
        return "\n".join(out)


def unquote(v):
    if v is None:
        return None
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return v


def quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_header(line: str):
    """[node name="Player" type="X" parent="." groups=["a"]] → ("node", [(key, raw value)…])."""
    s = line.strip()
    if not (s.startswith("[") and s.endswith("]")):
        return None
    s = s[1:-1]
    m = re.match(r"\s*([A-Za-z_]\w*)", s)
    if not m:
        return None
    kind, i, attrs = m.group(1), m.end(), []
    while i < len(s):
        while i < len(s) and s[i].isspace():
            i += 1
        m = re.match(r"([A-Za-z_][\w/]*)\s*=\s*", s[i:])
        if not m:
            break
        key = m.group(1)
        i += m.end()
        start, depth, in_str = i, 0, False
        while i < len(s):
            ch = s[i]
            if in_str:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch.isspace() and depth == 0:
                break
            i += 1
        attrs.append((key, s[start:i]))
    return kind, attrs


def _balance(text: str, depth: int, in_str: bool):
    i = 0
    while i < len(text):
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch in ";#":                                    # a comment to the end of the line: its quotes and brackets don't count
            break
        elif ch == '"':
            in_str = True
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        i += 1
    return depth, in_str


class Scene:
    """A .tscn or .tres as its sections, each kept as it was written unless it's changed."""

    def __init__(self, text: str):
        self.head, self.sections, self.tail = None, [], ""
        lines = text.split("\n")
        cur, depth, in_str, value_line = None, 0, False, None
        blank_run = 0
        for n, line in enumerate(lines):
            if value_line is not None:                      # a value still open from the line before
                value_line[1] += "\n" + line
                cur.end = n
                depth, in_str = _balance(line, depth, in_str)
                if depth <= 0 and not in_str:
                    value_line = None
                continue
            st = line.strip()
            if st.startswith("[") and st.endswith("]") and (got := parse_header(st)):
                sec = Section(got[0], got[1], n)
                sec.gap = blank_run
                blank_run = 0
                if self.head is None and sec.kind in ("gd_scene", "gd_resource"):
                    self.head = sec
                else:
                    self.sections.append(sec)
                cur = sec
                continue
            if not st:
                blank_run += 1
                continue
            if cur is not None:
                blank_run = 0
                m = re.match(r"^([^=\s][^=]*?)\s*=\s?(.*)$", line)
                if m and not st.startswith((";", "#")):
                    value_line = [m.group(1).strip(), m.group(2), n]
                    cur.props.append(value_line)
                    cur.end = n
                    depth, in_str = _balance(m.group(2), 0, False)
                    if depth <= 0 and not in_str:
                        value_line = None
                else:                                       # a comment, or a line Forge doesn't read: kept where it was
                    cur.loose.append((len(cur.props), line))
                    cur.end = n
        self.tail = "\n" if text.endswith("\n") else ""
        for sec in ([self.head] if self.head else []) + self.sections:      # each section's own text, exactly as written
            sec.raw = "\n".join(lines[sec.line:sec.end + 1])

    # ---- what's in it
    def ext(self) -> dict:
        return {s.get("id"): {"path": s.get("path", ""), "type": s.get("type", ""), "uid": s.get("uid", "")} for s in self.sections if s.kind == "ext_resource"}

    def subs(self) -> dict:
        return {s.get("id"): s for s in self.sections if s.kind == "sub_resource"}

    def nodes(self) -> list:
        return [s for s in self.sections if s.kind == "node"]

    def connections(self) -> list:
        return [s for s in self.sections if s.kind == "connection"]

    @staticmethod
    def path_of(node: Section) -> str:
        parent, name = node.get("parent"), node.get("name", "")
        if parent is None:
            return "."
        return name if parent == "." else f"{parent}/{name}"

    def root_name(self) -> str:
        r = next((n for n in self.nodes() if n.get("parent") is None), None)
        return r.get("name", "") if r else ""

    def node(self, path: str):
        return next((n for n in self.nodes() if self.path_of(n) == path), None)

    def resource(self):
        return next((s for s in self.sections if s.kind == "resource"), None)

    # ---- writing
    def text(self) -> str:
        out = []
        if self.head is not None:
            if self.head.raw_attr("load_steps") is not None:
                steps = 1 + sum(1 for s in self.sections if s.kind in ("ext_resource", "sub_resource"))
                if str(steps) != self.head.raw_attr("load_steps"):
                    self.head.set_attr("load_steps", str(steps))
            out.append(self.head.text())
        prev = None
        for s in self.sections:
            if s.gap is not None and s.raw and not s.changed:
                gap = s.gap                                  # (as it was)
            else:                                            # Godot's way: resources and connections run on, the rest have a line between
                gap = 0 if prev is not None and prev.kind == s.kind and s.kind in ("ext_resource", "connection", "editable") else 1
            out.append("\n" * (1 + gap) + s.text())
            prev = s
        return "".join(out).lstrip("\n") + "\n"


def nice_value(raw, ext: dict = None, subs: dict = None) -> str:
    """A value as it reads: a resource by its file or type, a long one cut short."""
    if raw is None:
        return "—"
    ext, subs = ext or {}, subs or {}

    def name_of(m):
        if m.group(1) == "Ext":
            e = ext.get(m.group(2))
            return e["path"].rsplit("/", 1)[-1] if e and e.get("path") else f'ExtResource("{m.group(2)}")'
        s = subs.get(m.group(2))
        return f"a {s.get('type')}" if s is not None else f'SubResource("{m.group(2)}")'
    v = REF.sub(name_of, raw.replace("\n", " "))
    v = re.sub(r"\s+", " ", v)
    return v if len(v) <= 90 else v[:87] + "…"


# ------------------------------------------------------------------------------------------- what changed
def _where(scene: Scene, path: str) -> str:
    root = scene.root_name() or "the scene"
    return root if path == "." else root + " › " + path.replace("/", " › ")


def diff(old_text: str, new_text: str) -> list:
    """What changed between two versions of a scene or resource, in words: [{kind, where, key, old, new, text}]."""
    a, b = Scene(old_text or ""), Scene(new_text or "")
    ea, eb, sa, sb = a.ext(), b.ext(), a.subs(), b.subs()
    rows = []

    def add(kind, where, text, key="", old="", new=""):
        rows.append({"kind": kind, "where": where, "key": key, "old": old, "new": new, "text": text})
    # header (a .tres's own type, a scene's uid)
    if a.head is not None and b.head is not None:
        for k in sorted({k for k, _v in a.head.attrs} | {k for k, _v in b.head.attrs}):
            if k in NOISE or k == "format":
                continue
            x, y = a.head.raw_attr(k), b.head.raw_attr(k)
            if x != y:
                add("head", "the file", f"{k}: {nice_value(x)} → {nice_value(y)}", k, nice_value(x), nice_value(y))
    # resources it loads
    pa, pb = {v["path"] for v in ea.values()}, {v["path"] for v in eb.values()}
    for p in sorted(pb - pa):
        add("res+", "loads", f"Now loads {p}", new=p)
    for p in sorted(pa - pb):
        add("res-", "loads", f"No longer loads {p}", old=p)
    # resources made inside it
    for sid in sorted(set(sa) | set(sb)):
        x, y = sa.get(sid), sb.get(sid)
        what = (y if y is not None else x).get("type", "resource")
        if x is None:
            add("sub+", f"a {what}", f"A {what} was made in the scene")
        elif y is None:
            add("sub-", f"a {what}", f"A {what} was taken out of the scene")
        else:
            for k, ov, nv in _prop_changes(x, y):
                add("prop", f"a {what} ({sid})", f"{k}: {nice_value(ov, ea, sa)} → {nice_value(nv, eb, sb)}", k, nice_value(ov, ea, sa), nice_value(nv, eb, sb))
    # nodes
    na, nb = {a.path_of(n): n for n in a.nodes()}, {b.path_of(n): n for n in b.nodes()}
    gone, new = [p for p in na if p not in nb], [p for p in nb if p not in na]
    moved = {}
    for p in list(gone):                                    # the same node under another name or parent (its unique_id, or all else alike)
        x = na[p]
        for q in new:
            y = nb[q]
            same_id = x.raw_attr("unique_id") is not None and x.raw_attr("unique_id") == y.raw_attr("unique_id")
            alike = x.get("type") == y.get("type") and x.get("instance") == y.get("instance") and x.props_map() == y.props_map()
            if q not in moved.values() and (same_id or (x.raw_attr("unique_id") is None and alike)):
                moved[p] = q
                break
    for p, q in moved.items():
        gone.remove(p)
        new.remove(q)
        same_parent = (na[p].get("parent") == nb[q].get("parent"))
        add("move", _where(b, q), (f"Renamed {na[p].get('name')} → {nb[q].get('name')}" if same_parent else f"Moved from {_where(a, p)}"), old=p, new=q)
    for q in new:
        y = nb[q]
        inst = REF.search(y.raw_attr("instance") or "")
        what = y.get("type") or ((eb.get(inst.group(2)) or {}).get("path", "a scene").rsplit("/", 1)[-1] if inst else "node")
        add("node+", _where(b, q), f"Added {y.get('name')} ({what})")
    for p in gone:
        add("node-", _where(a, p), f"Removed {na[p].get('name')}")
    for p in na:
        if p not in nb and p not in moved:
            continue
        x, y = na[p], nb[moved.get(p, p)]
        where = _where(b, moved.get(p, p))
        for k in ("type", "groups", "index", "instance"):
            if x.raw_attr(k) != y.raw_attr(k):
                add("prop", where, f"{k}: {nice_value(x.raw_attr(k), ea, sa)} → {nice_value(y.raw_attr(k), eb, sb)}", k)
        for k, ov, nv in _prop_changes(x, y):
            o, n_ = nice_value(ov, ea, sa), nice_value(nv, eb, sb)
            text = f"{k} set to {n_}" if ov is None else f"{k} back to its default (was {o})" if nv is None else f"{k}: {o} → {n_}"
            add("prop", where, text, k, o if ov is not None else "", n_ if nv is not None else "")
    # a .tres's own values
    ra, rb = a.resource(), b.resource()
    if ra is not None or rb is not None:
        for k, ov, nv in _prop_changes(ra or Section("resource", []), rb or Section("resource", [])):
            add("prop", "the resource", f"{k}: {nice_value(ov, ea, sa)} → {nice_value(nv, eb, sb)}", k, nice_value(ov, ea, sa), nice_value(nv, eb, sb))
    # connections
    def conn_key(c):
        return (c.get("signal"), c.get("from"), c.get("to"), c.get("method"))
    ca, cb = {conn_key(c): c for c in a.connections()}, {conn_key(c): c for c in b.connections()}
    for k in cb:
        if k not in ca:
            add("conn+", _where(b, k[1]), f"Connected {k[0]} → {_where(b, k[2])}.{k[3]}()")
    for k in ca:
        if k not in cb:
            add("conn-", _where(a, k[1]), f"Disconnected {k[0]} → {_where(a, k[2])}.{k[3]}()")
    return rows


def _prop_changes(x: Section, y: Section):
    xm, ym = x.props_map(), y.props_map()
    for k in list(dict.fromkeys(list(xm) + list(ym))):
        if xm.get(k) != ym.get(k):
            yield k, xm.get(k), ym.get(k)


# ------------------------------------------------------------------------------------------- settling a merge
def node_key(scene: Scene, n: Section) -> str:
    """A node's identity: its unique_id (Godot 4.6 and later write one, and it stays through a rename or a move),
    else its path."""
    uid = n.raw_attr("unique_id")
    return f"node#{uid}" if uid else "node:" + scene.path_of(n)


def _entities(scene: Scene) -> dict:
    """Every object a merge goes by: ext resources by path, sub resources by id, nodes by identity, connections by
    what they join, editables by path; each with its values (props, and header bits as @key)."""
    ext, subs = scene.ext(), scene.subs()
    out, seen = {}, {}
    for s in scene.sections:
        if s.kind == "ext_resource":
            key = "ext:" + s.get("path", "")
        elif s.kind == "sub_resource":
            key = "sub:" + s.get("id", "")
        elif s.kind == "node":
            key = node_key(scene, s)
        elif s.kind == "connection":
            key = "conn:" + "|".join(str(s.get(k)) for k in ("signal", "from", "to", "method"))
        elif s.kind == "editable":
            key = "edit:" + s.get("path", "")
        elif s.kind == "resource":
            key = "resource"
        else:                                               # (a kind Forge doesn't know: the first, second… of its kind on each side)
            seen[s.kind] = seen.get(s.kind, 0) + 1
            key = f"{s.kind}:{seen[s.kind]}"
        vals = {"@" + k: _norm_refs(v, ext, subs) for k, v in s.attrs if k != "id"}
        vals.update({k: _norm_refs(v, ext, subs) for k, v, *_l in s.props})
        if key in out:                                      # two that go by the same name (one path loaded twice, the same
            n = 2                                           # connection twice): both kept, never one written over the other
            while f"{key}#{n}" in out:
                n += 1
            key = f"{key}#{n}"
        out[key] = (s, vals)
    return out


def _norm_refs(raw, ext: dict, subs: dict):
    """A value with its ExtResource ids put as the paths they stand for (ids differ between branches)."""
    if raw is None:
        return None
    return REF.sub(lambda m: f'ExtResource(@{ext[m.group(2)]["path"]})' if m.group(1) == "Ext" and m.group(2) in ext else m.group(0), raw)


def _follow_renames(base_e: dict, side_e: dict) -> None:
    """A node a side renamed or moved (scenes written without unique ids are keyed by path): matched back to the
    base's node when exactly one new node there is the same one (its type or scene, and all its properties), and
    its children with it, so the other side's edits to it follow it instead of coming back as a second node."""
    def plain(vals):
        return {k: v for k, v in vals.items() if k not in ("@name", "@parent", "@index")}
    gone = [k for k in base_e if k.startswith("node:") and k not in side_e]
    new = [k for k in side_e if k.startswith("node:") and k not in base_e]
    moves = {}
    for bk in gone:
        bv = plain(base_e[bk][1])
        cands = [nk for nk in new if nk not in moves and plain(side_e[nk][1]) == bv]
        if len(cands) == 1:
            moves[cands[0]] = bk
    for nk, bk in list(moves.items()):                       # what's under it moved with it
        newp, oldp = nk[5:], bk[5:]
        for k in new:
            if k not in moves and k.startswith("node:" + newp + "/"):
                cand = "node:" + oldp + k[5 + len(newp):]
                if cand in base_e and cand not in side_e:
                    moves[k] = cand
    for nk, bk in moves.items():
        if bk not in side_e:
            side_e[bk] = side_e.pop(nk)


def _merge_head(b, o, t):
    """The [gd_scene …] line merged like a section's properties: what only theirs changed (a new uid, a format)
    comes in; what both changed keeps ours; with no head of ours, theirs (or the base's)."""
    if o is None:
        return t or b
    if t is None:
        return o
    base = dict(b.attrs) if b else {}
    ours, theirs = dict(o.attrs), dict(t.attrs)
    changed = False
    for k in list(dict.fromkeys(list(ours) + list(theirs))):
        if k == "load_steps":                                # (counted again when written)
            continue
        if ours.get(k) == base.get(k) and theirs.get(k) != base.get(k):
            o.set_attr(k, theirs.get(k))
            changed = True
    if changed:
        o.changed = True
    return o


def merge3(base: str, ours: str, theirs: str, choices: dict = None) -> dict:
    """A scene three ways: what both sides changed put together, a property at a time. Where both changed the same
    thing differently, `choices` (conflict id → "ours" or "theirs"; ours when not said) decides. A node renamed or
    moved on one side keeps what the other side did to it, and what the other side points at it follows it.
    → {text, conflicts: [{id, where, key, ours, theirs, base, pick}], auto: how many changes came in by themselves}."""
    choices = choices or {}
    B, O, T = Scene(base or ""), Scene(ours), Scene(theirs)
    be, oe, te = _entities(B), _entities(O), _entities(T)
    for e, sc in ((be, B), (te, T)):                           # (a side written before unique ids: matched by path)
        for n in sc.nodes():
            k = node_key(sc, n)
            if k.startswith("node:") and k not in oe:
                twin = next((ok for ok, (os_, _v) in oe.items() if ok.startswith("node#") and O.path_of(os_) == sc.path_of(n)), None)
                if twin:
                    e[twin] = e.pop(k)
    for side in (oe, te):                                     # renamed or moved on one side, with no unique id: followed anyway
        _follow_renames(be, side)
    conflicts, auto = [], 0

    def where_of(key):
        src = oe.get(key) or te.get(key) or be.get(key)
        if key.startswith("node"):
            sc = O if key in oe else T if key in te else B
            return (sc.root_name() or "the scene") + ("" if sc.path_of(src[0]) == "." else " › " + sc.path_of(src[0]).replace("/", " › "))
        return key.split(":", 1)[-1] if key != "resource" else "the resource"

    def pick(cid, where, key, ov, tv, bv, words=None):
        p = choices.get(cid, "ours")
        o_w, t_w = words or (nice_value(_denorm(ov)), nice_value(_denorm(tv)))
        conflicts.append({"id": cid, "where": where, "key": key, "ours": o_w, "theirs": t_w,
                          "base": nice_value(_denorm(bv)) if bv is not None and not words else "", "pick": p})
        return tv if p == "theirs" else ov

    out_vals, keep = {}, []
    for key in list(oe) + [k for k in te if k not in oe]:
        b, o, t = be.get(key), oe.get(key), te.get(key)
        where = where_of(key)
        if o is not None and t is not None:
            bv = b[1] if b else {}
            vals = {}
            for k in dict.fromkeys(list(o[1]) + list(t[1])):
                x, y, z = o[1].get(k), t[1].get(k), bv.get(k)
                if x == y:
                    v = x
                elif x == z:
                    v, auto = y, auto + 1
                elif y == z:
                    v = x
                else:
                    v = pick(f"{key}#{k}", where, k.lstrip("@"), x, y, z)
                if v is not None:
                    vals[k] = v
            out_vals[key] = vals
            keep.append(key)
        elif o is not None:
            if b is not None and b[1] != o[1]:               # changed on our side, gone on theirs
                if pick(f"{key}#gone", where, "changed on our side, removed on theirs", "kept", None, None, ("keep it, as changed", "leave it out")) == "kept":
                    out_vals[key], _ = o[1], keep.append(key)
            elif b is None:
                out_vals[key], _ = o[1], keep.append(key)
            else:
                auto += 1                                    # they removed it, we hadn't touched it
        elif t is not None:
            if b is not None and b[1] != t[1]:
                if pick(f"{key}#gone", where, "removed on our side, changed on theirs", None, "kept", None, ("leave it out", "keep it, as changed")) == "kept":
                    out_vals[key], _ = t[1], keep.append(key)
            elif b is None:
                out_vals[key], _ = t[1], keep.append(key)
                auto += 1
    # ids: ours kept; one of theirs that clashes with one of ours made fresh
    ids, taken = {}, {s.get("id") for s in O.sections if s.get("id")}
    for key in keep:
        s = (oe.get(key) or te.get(key))[0]
        if s.kind in ("ext_resource", "sub_resource"):
            old_id = s.get("id")
            if key not in oe and old_id in taken:
                n, new_id = 2, f"{old_id}_m"
                while new_id in taken:
                    new_id, n = f"{old_id}_m{n}", n + 1
                ids[old_id] = new_id
            taken.add(ids.get(old_id, old_id))
    ext_paths = {(oe.get(k) or te.get(k))[0].get("path"): ids.get((oe.get(k) or te.get(k))[0].get("id"), (oe.get(k) or te.get(k))[0].get("id"))
                 for k in keep if k.startswith("ext:")}
    made = {}
    for key in keep:
        s, vals = (oe.get(key) or te.get(key))[0], out_vals[key]
        ns = Section(s.kind, [], s.line)
        order = [k for k, _v in s.attrs] + [k[1:] for k in vals if k.startswith("@") and k[1:] not in [a for a, _v in s.attrs]]
        for k in order:
            if k == "id":
                ns.attrs.append(("id", quote(ids.get(s.get("id"), s.get("id")))))
            elif "@" + k in vals:
                ns.attrs.append((k, _denorm(vals["@" + k], ext_paths, ids)))
        ns.props = [[k, _denorm(v, ext_paths, ids), 0] for k, v in vals.items() if not k.startswith("@")]
        ns.loose = list((oe.get(key) or te.get(key))[0].loose)          # (its comments come along)
        if key in oe and oe[key][1] == vals and not ids.get(s.get("id")):
            ns.raw, ns.gap, ns.end = oe[key][0].raw, oe[key][0].gap, oe[key][0].end          # (ours, untouched: written as it was)
        else:
            ns.changed = True
        made[key] = ns
    # where nodes are now: every path any side had for a node, to the path it has in the merge
    final_nodes = [k for k in keep if made[k].kind == "node"]
    aliases = {}
    for sc, ents in ((B, be), (O, oe), (T, te)):
        for k, (sec, _v) in ents.items():
            if k.startswith("node"):
                aliases.setdefault(sc.path_of(sec), k)
    final_path = {}

    def path_now(old):
        if old in (None, "."):
            return old
        k = aliases.get(old)
        return final_path.get(k, old) if k else old
    pending = list(final_nodes)
    for _round in range(len(pending) + 1):                   # (a parent's path first, then its children's)
        left = []
        for k in pending:
            ns = made[k]
            parent = ns.get("parent")
            if parent is None:
                final_path[k] = "."
                continue
            pk = aliases.get(parent) if parent != "." else None
            if pk and pk in made and pk not in final_path:
                left.append(k)
                continue
            p_now = "." if parent == "." else final_path.get(pk, parent) if pk else parent
            if p_now != parent:
                ns.set_attr("parent", quote(p_now))
            final_path[k] = ns.get("name", "") if p_now == "." else f"{p_now}/{ns.get('name', '')}"
        if not left:
            break
        pending = left
    for k in keep:
        ns = made[k]
        if ns.kind == "connection":
            for attr in ("from", "to"):
                old = ns.get(attr)
                now = path_now(old)
                if now != old:
                    ns.set_attr(attr, quote(now))
        elif ns.kind == "editable":
            old = ns.get("path")
            if path_now(old) != old:
                ns.set_attr("path", quote(path_now(old)))
    # order: ours as it was; theirs' new resources after their kind, their new nodes at the end of their parent's children
    final = [made[k] for k in keep if k in oe]
    for k in keep:
        if k in oe:
            continue
        ns = made[k]
        if ns.kind == "node" and ns.get("parent") is not None:
            parent = ns.get("parent")
            at = None
            for i, x in enumerate(final):
                if x.kind != "node":
                    continue
                xp = Scene.path_of(x)
                if parent == "." or xp == parent or xp.startswith(parent + "/"):
                    at = i + 1
            at = at if at is not None else len([x for x in final if x.kind != "connection" and x.kind != "editable"])
        else:
            same = [i for i, x in enumerate(final) if x.kind == ns.kind]
            if same:
                at = same[-1] + 1
            else:
                rank = ["ext_resource", "sub_resource", "resource", "node", "connection", "editable"]
                r = rank.index(ns.kind) if ns.kind in rank else len(rank)
                at = next((i for i, x in enumerate(final) if (rank.index(x.kind) if x.kind in rank else len(rank)) > r), len(final))
        final.insert(at, ns)
    merged = Scene("")
    merged.head, merged.sections = _merge_head(B.head, O.head, T.head), final
    return {"text": merged.text(), "conflicts": conflicts, "auto": auto}


def _denorm(raw, ext_paths: dict = None, ids: dict = None):
    """Back from paths to ids: ExtResource(@res://x) → ExtResource("the id it has in the merged scene")."""
    if raw is None:
        return None
    ext_paths, ids = ext_paths or {}, ids or {}
    raw = re.sub(r"ExtResource\(@([^)]+)\)", lambda m: f'ExtResource("{ext_paths.get(m.group(1), m.group(1))}")', raw)
    if ids:
        raw = REF.sub(lambda m: f'{m.group(1)}Resource("{ids.get(m.group(2), m.group(2))}")', raw)
    return raw


def merge_sides(root: Path, rel: str, git) -> tuple:
    """The three sides of a file in a merge conflict (git's stages 1, 2, 3): (base, ours, theirs)."""
    def show(n):
        r = git(root, "show", f":{n}:{rel}", timeout=15)
        return r.stdout if r.returncode == 0 else None
    return show(1) or "", show(2), show(3)


# ------------------------------------------------------------------------------------------- scripts and scenes
def scene_files(root: Path, limit: int = 4000) -> list:
    out = []
    for p in sorted(root.rglob("*")):
        if len(out) >= limit:
            break
        if p.suffix in SCENE_SUFFIXES and not any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            out.append(p)
    return out


def scripts_of(scene: Scene, root: Path, depth: int = 0, cache: dict = None) -> dict:
    """{node path: the res:// script it runs}: its own script, or (for an instanced scene) its root's, and the nodes
    inside an instanced scene too, at their path here (Keeper2/Light), for a connection made to one of them."""
    cache = {} if cache is None else cache
    ext = scene.ext()
    out = {}
    for n in scene.nodes():
        path = scene.path_of(n)
        s = n.prop("script")
        m = REF.search(s or "")
        if m and m.group(1) == "Ext" and m.group(2) in ext:
            out[path] = ext[m.group(2)]["path"]
            continue
        inst = REF.search(n.raw_attr("instance") or "")
        if inst and depth < 4 and inst.group(2) in ext:
            sub_path = ext[inst.group(2)]["path"]
            if sub_path not in cache:
                cache[sub_path] = None
                f = root / sub_path[6:] if sub_path.startswith("res://") else None
                if f and f.is_file():
                    try:
                        sub = Scene(f.read_text(encoding="utf-8", errors="replace"))
                        cache[sub_path] = {k: v for k, v in scripts_of(sub, root, depth + 1, cache).items() if k != "@resource"}
                    except OSError:
                        pass
            inner = cache.get(sub_path) or {}
            if inner.get("."):
                out[path] = inner["."]
            for q, v in inner.items():                     # (one this scene gives a script of its own keeps it: set later, below)
                if q != ".":
                    out.setdefault(q if path == "." else f"{path}/{q}", v)
    res = scene.resource()
    if res is not None:
        m = REF.search(res.prop("script") or "")
        if m and m.group(2) in ext:
            out["@resource"] = ext[m.group(2)]["path"]
    return out


def scene_refs(root: Path, script_res: str, name: str, texts: dict = None) -> list:
    """Places in the project's scenes that use `name` from the script at `script_res`: a connection to its function
    (method=), from its signal (signal=), or a value given to its exported variable. [{path, line, col, length,
    text, kind}] (path absolute, line and col 0-based). `texts` has the open files' text as it is in their tabs."""
    texts, hits, cache = texts or {}, [], {}
    for f in scene_files(root):
        try:
            text = texts.get(str(f)) or f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if name not in text:
            continue
        sc = Scene(text)
        runs = scripts_of(sc, root, cache=cache)
        lines = text.split("\n")
        for c in sc.connections():
            for attr, node_attr, kind in (("method", "to", "method"), ("signal", "from", "signal")):
                if c.get(attr) == name and runs.get(c.get(node_attr)) == script_res:
                    line = lines[c.line]
                    col = line.find(f'{attr}="{name}"') + len(attr) + 2
                    hits.append({"path": str(f), "line": c.line, "col": col, "length": len(name), "text": line.strip()[:400], "kind": kind})
        for n in sc.nodes() + ([sc.resource()] if sc.resource() is not None else []):
            key = sc.path_of(n) if n.kind == "node" else "@resource"
            if runs.get(key) != script_res:
                continue
            for k, _v, ln in n.props:
                if k == name:
                    hits.append({"path": str(f), "line": ln, "col": lines[ln].find(name), "length": len(name), "text": lines[ln].strip()[:400], "kind": "property"})
    return hits


def rename_edits(root: Path, script_res: str, old: str, new: str, texts: dict = None) -> dict:
    """The edits that carry a rename into the scenes: {path: [LSP edits]}."""
    out = {}
    for h in scene_refs(root, script_res, old, texts):
        out.setdefault(h["path"], []).append({"range": {"start": {"line": h["line"], "character": h["col"]}, "end": {"line": h["line"], "character": h["col"] + h["length"]}},
                                              "newText": new})
    return out


# ------------------------------------------------------------------------------------------- paths
def res_of(root: Path, path: Path) -> str:
    return "res://" + Path(path).relative_to(root).as_posix()


def text_files(root: Path, limit: int = 20000):
    n = 0
    for p in root.rglob("*"):
        if p.is_file() and (p.suffix in TEXT_SUFFIXES or p.name == "project.godot") and not any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            n += 1
            if n > limit:
                return
            yield p


def path_edits(root: Path, old_res: str, new_res: str, folder: bool, texts: dict = None) -> dict:
    """Every "res://…" that names the moved file (or something in the moved folder), as edits to name it again."""
    texts, out = texts or {}, {}
    for f in text_files(root):
        try:
            text = texts.get(str(f)) or f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if old_res not in text:
            continue
        for n, line in enumerate(text.split("\n")):
            for m in RES_PATH.finditer(line):
                p = m.group(1)
                if p == old_res or (folder and p.startswith(old_res.rstrip("/") + "/")):
                    out.setdefault(str(f), []).append({"range": {"start": {"line": n, "character": m.start(1)}, "end": {"line": n, "character": m.end(1)}},
                                                      "newText": new_res + p[len(old_res):]})
    return out


def sidecars(path: Path) -> list:
    """The files Godot keeps beside one: its .uid (scripts, shaders: Godot 4.4 and later) and its .import (pictures,
    sounds, models)."""
    return [q for q in (path.with_name(path.name + ".uid"), path.with_name(path.name + ".import")) if q.is_file()]


def broken(root: Path, texts: dict = None, limit: int = 300) -> list:
    """res:// paths in the project that point at nothing: [{path, line, col, res, message}]."""
    texts, out = texts or {}, []
    for f in text_files(root):
        if f.suffix == ".import":                            # (Godot writes these; it puts them right itself)
            continue
        try:
            text = texts.get(str(f)) or f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "res://" not in text:
            continue
        for n, line in enumerate(text.split("\n")):
            for m in RES_PATH.finditer(line):
                p = m.group(1)
                if p in ("res://", "res:///") or any(c in p for c in "%{}*?") or p.startswith("res://.godot/") or line.lstrip().startswith(("#", "//")):
                    continue
                target = root / p[6:]
                if not target.exists():
                    out.append({"path": str(f), "line": n, "col": m.start(1), "res": p, "message": f"{p} isn't there"})
                    if len(out) >= limit:
                        return out
    return out
