"""Language server documentation, semantic tokens and Linux file URIs."""
import re
from urllib.parse import unquote, urlsplit


def local_path(uri):
    try:
        parts = urlsplit(uri)
    except (TypeError, ValueError):
        return ""
    if parts.scheme != "file":
        return ""
    host = "//" + parts.netloc if parts.netloc else ""
    return host + unquote(parts.path)


def doc_text(doc) -> str:
    """A helper's documentation (plain text or Markdown) as plain text for beside a suggestion: code fences dropped,
    blank lines kept to one, at most 1,500 characters."""
    text = doc.get("value", "") if isinstance(doc, dict) else doc if isinstance(doc, str) else ""
    text = re.sub(r"^```[^\n]*\n?", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:1500] + ("…" if len(text) > 1500 else "")


# The language helper's semantic tokens (what each name is: a parameter, a property, a type…) as the styler's kinds.
# Comments, strings, numbers, key words and operators are left to the styler's own reading of the line.
SEM_KIND = {"namespace": "ns", "type": "type", "class": "type", "enum": "type", "interface": "type", "struct": "type", "typeParameter": "type",
            "concept": "type", "parameter": "param", "property": "prop", "field": "prop", "enumMember": "enumm", "event": "prop", "function": "func",
            "method": "func", "member": "func", "macro": "deco", "decorator": "deco", "attribute": "deco", "label": "deco", "variable": "plain"}


def decode_semantic(data: list, types: list, lines: list) -> dict:
    """LSP's semantic tokens (five numbers each: lines down, characters along in UTF-16, length, type, modifiers) as
    {line: [(start, length, kind)]} in the line's own characters."""
    from huginn_code_more import from16
    out, line, col = {}, 0, 0
    for k in range(0, len(data) - 4, 5):
        try:
            dl, ds, n, tt = int(data[k]), int(data[k + 1]), int(data[k + 2]), int(data[k + 3])
        except (TypeError, ValueError):
            return out
        if dl:
            line, col = line + dl, ds
        else:
            col += ds
        kind = SEM_KIND.get(types[tt]) if 0 <= tt < len(types) else None
        if kind is None or line >= len(lines) or n <= 0:
            continue
        text = lines[line]
        a, b = from16(text, col), from16(text, col + n)
        if b > a:
            out.setdefault(line, []).append((a, b - a, kind))
    return out
