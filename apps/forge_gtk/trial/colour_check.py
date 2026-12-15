"""T10 compares classes, ignoring only how adjacent same-class runs are split."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def classes(lines, spans):
    table = [["plain"] * len(line) for line in lines]
    for line, start, end, kind in spans:
        if not 1 <= line <= len(lines) or not 0 <= start < end <= len(table[line - 1]):
            raise ValueError("Bad colour span")
        table[line - 1][start:end] = [kind] * (end - start)
    return table


def compare(spans):
    sample = (ROOT / "player.gd").read_bytes()
    reference = json.loads((ROOT / "reference.json").read_text())
    if hashlib.sha256(sample).hexdigest() != reference["sha256"]:
        raise ValueError("player.gd changed since the Qt reference was recorded.")
    lines = sample.decode().splitlines()
    before, after = classes(lines, reference["spans"]), classes(lines, spans)
    diff = []
    for number, (old, new) in enumerate(zip(before, after), 1):
        text = lines[number - 1]
        start = 0
        while start < len(text):
            left, right = old[start], new[start]
            end = start + 1
            while end < len(text) and old[end] == left and new[end] == right:
                end += 1
            if left != right:
                part = text[start:end]
                # Only the prefix may differ, and only on a literal in the fixed fixture.
                gap = left == "plain" and right == "string" and part in ("&", "^", "r") and text[end:end + 1] == '"'
                note = "Godot 4 literal prefix omitted by Qt" if gap else "unexplained"
                row = f"{number}:{start}-{end} {part!r} {left} -> {right} ({note})"
                print(row)
                diff.append({"span": row, "gap": gap})
            start = end
    return {"commit": reference["commit"], "differences": diff, "pass": all(row["gap"] for row in diff)}


if __name__ == "__main__":
    import sys

    result = compare(json.load(sys.stdin))
    sys.exit(0 if result["pass"] else 1)
