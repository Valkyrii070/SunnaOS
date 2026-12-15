"""The old Forge import path and the Qt interface used by Code.qml survive the split."""
import ast
import os
import sys
from collections import Counter
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root / "apps"))
import huginn_code


def names_used(tree):
    aliases = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name == "huginn_code":
                    aliases.add(item.asname or item.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "huginn_code":
            for item in node.names:
                yield item.name
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
            yield node.attr


used = set()
for folder in ("apps", "shell", "scripts/tests"):
    for file in (root / folder).rglob("*.py"):
        source = file.read_bytes()
        if b"huginn_code" in source:
            used.update(names_used(ast.parse(source, filename=str(file))))
assert {"Code", "MinimapProvider", "git", "diff_rows"} <= used
missing = used.difference(vars(huginn_code))
assert not missing, sorted(missing)
print(len(used), "names used by apps, shell and tests still resolve.")

forwarder = root / "apps/huginn_code.py"
tree = ast.parse(forwarder.read_bytes())
for index, node in enumerate(tree.body):
    if index == 0 and ast.get_docstring(tree) is not None:
        continue
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        continue
    assert isinstance(node, ast.Assign) and len(node.targets) == 1, node.lineno
    target = node.targets[0]
    assert isinstance(target, ast.Name) and target.id == "__all__", node.lineno
    assert isinstance(node.value, (ast.List, ast.Tuple))
    assert all(isinstance(item, ast.Constant) and isinstance(item.value, str) for item in node.value.elts)
assert set(huginn_code.__all__) <= vars(huginn_code).keys()
print("huginn_code contains only imports and re-exports.")

# Measure class declarations. Instances can acquire extra slots when Python callbacks connect.
meta = huginn_code.Code.staticMetaObject
methods = Counter(meta.method(i).methodType().name for i in range(meta.methodOffset(), meta.methodCount()))
properties = meta.propertyCount() - meta.propertyOffset()
assert methods == {"Slot": 208, "Signal": 49} and properties == 68, (methods, properties)
print("Code exposes 208 slots, 68 properties and 49 signals of its own.")
