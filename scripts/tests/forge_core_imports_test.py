"""Keep Forge's core usable without either frontend, including indirect imports."""
import ast
import os
import subprocess
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
apps = Path(sys.argv[1]).resolve() / "apps"
blocked = {
    "forge_core": {"PySide6", "shiboken6", "gi", "huginn_app", "forge_qml", "forge_gtk"},
    "forge_qml": {"forge_gtk"},
    "forge_gtk": {"forge_qml"},
}
probe = """
import importlib
import sys
apps, module, *blocked = sys.argv[1:]
sys.path.insert(0, apps)
for name in blocked:
    sys.modules[name] = None
importlib.import_module(module)
"""


def imports(tree):
    # Include imports inside functions and TYPE_CHECKING blocks, which a startup probe misses.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                yield (node.module or "") + "." + alias.name


for package, forbidden in blocked.items():
    assert (apps / package / "__init__.py").is_file(), package
    for file in sorted((apps / package).rglob("*.py")):
        if "__pycache__" in file.parts:
            continue
        tree = ast.parse(file.read_bytes(), filename=str(file))
        for name in imports(tree):
            parts = name.lstrip(".").removeprefix("apps.").split(".")
            assert parts[0] not in forbidden, f"{file} imports {name}"
        if package == "forge_core":
            relative = file.relative_to(apps).with_suffix("")
            if relative.name == "__init__":
                relative = relative.parent
            module = ".".join(relative.parts)
            # One process per module prevents a previous import from masking a dependency.
            subprocess.run([sys.executable, "-IB", "-c", probe, str(apps), module, *sorted(forbidden)], check=True, timeout=30)
            print("Imported", module, "without either frontend.")
print("All three package boundaries passed.")
