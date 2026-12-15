"""Forge: language definitions and helper installation."""
import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import subprocess
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
import huginn_code_more as more
import huginn_vscode as vsc


from forge_core import languages

STATE = languages.STATE
TEXT_LIMIT = languages.TEXT_LIMIT
HEAVY = languages.HEAVY
LIST_LIMIT = languages.LIST_LIMIT
LANGS = languages.LANGS
ASSOCIATIONS = languages.ASSOCIATIONS
GRAMMAR_LANGS = languages.GRAMMAR_LANGS
grammar_languages = languages.grammar_languages

_VEC = [f"{p}{k}{n}" for p in ("", "i", "u", "b", "d") for k in ("vec",) for n in "234"]
TYPES = {
    "GLSL": set("float double int uint bool mat2 mat3 mat4 mat2x3 mat2x4 mat3x2 mat3x4 mat4x2 mat4x3 sampler1D sampler2D sampler3D samplerCube sampler2DArray sampler2DShadow samplerCubeShadow "
                "isampler2D usampler2D image2D atomic_uint".split() + _VEC),
    "Godot Shader": set("float int uint bool mat2 mat3 mat4 sampler2D isampler2D usampler2D sampler2DArray sampler3D samplerCube samplerCubeArray".split() + _VEC),
    "HLSL": set("bool int uint dword half float double min16float min10float min16int min12int min16uint string vector matrix Texture1D Texture2D Texture3D TextureCube Texture2DArray "
                "SamplerState SamplerComparisonState sampler sampler2D samplerCUBE RWTexture2D Buffer RWBuffer StructuredBuffer RWStructuredBuffer ByteAddressBuffer".split()
                + [f"{t}{n}" for t in ("float", "int", "uint", "bool", "half", "double") for n in ("2", "3", "4", "2x2", "3x3", "4x4", "3x4", "4x3")]),
    "GDScript": set("bool int float".split()),
    "C": set("size_t ssize_t int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t intptr_t uintptr_t ptrdiff_t wchar_t".split()),
    "C++": set("size_t ssize_t int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t intptr_t uintptr_t ptrdiff_t wchar_t char8_t char16_t char32_t "
               "int8 int16 int32 int64 uint8 uint16 uint32 uint64".split()),                # (the last eight are Unreal's)
}
HASH_LINES = ("C", "C++", "GLSL", "HLSL", "Godot Shader", "C#")          # a line starting with # is the preprocessor's
SHEBANG = {"python": "Python", "bash": "Shell", "sh": "Shell", "zsh": "Shell", "node": "JavaScript", "godot": "GDScript"}
# {f} is the file and {out} a program built from it, both quoted for the shell when filled in (a file may be called
# anything, $(…) and quotes included); what's built goes in a folder only you can read, never a shared /tmp name.
LSP_RESTARTS = 3                                          # a helper that stopped is started again this many times a session
RUNNERS = {"Python": "python3 {f}", "Shell": "bash {f}", "JavaScript": "node {f}", "TypeScript": "{tsx} {f}", "Go": "go run {f}",
           "C": "cc {f} -o {out} && {out}", "C++": "c++ {f} -o {out} && {out}", "Lua": "lua {f}", "GLSL": "glslangValidator {f}", "Rust": "rustc {f} -o {out} && {out}"}
BUILT = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "forge-run"


def built_program(doc_path: str) -> str:
    """Where Run puts what it builds from a file: a folder of your own (0700), one program per file name."""
    try:
        BUILT.mkdir(parents=True, exist_ok=True)
        os.chmod(BUILT, 0o700)
    except OSError:
        pass
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(doc_path).stem)[:60] or "program"
    return str(BUILT / stem)


# Adding a language: what it takes, from Ubuntu's archive (apt, through the system's password prompt) and, for the
# helpers Ubuntu doesn't package, from npm into the user's own folder (no password). "tools" are what Run and the
# terminal use (a compiler, an interpreter); a language is ready when its helper (language server) is there.
UNSAVED = STATE.with_name("code-unsaved")                 # work you hadn't saved, kept through a quit or a crash: one file per document
STASH_LIMIT = 4 * 1024 * 1024
TOOLS_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "code-tools"
NPM_REGISTRY = "https://registry.npmjs.org"
NPM_LOCK_PATH = more.APPS_DIR / "data" / "forge-npm-lock.json"
NPM_LOCK_SHA256 = "5127ae6eafd5b5559357007ba0984723806cec43e191f9a54df5f93512ef4410"
NPM_LOCK_DIR = "npm-" + NPM_LOCK_SHA256[:12]
NPM_GROUPS = ("typescript", "tsx", "web", "bash", "yaml")
CSHARP_LS_VERSION = "0.28.0"
CSHARP_LS_SHA512 = "oTi5yPnendY0PpsNDI9NUWN7un44YGt8Kwix2R6O76OfEhIwV/ZiX0JYErQ2HlKEG9KFZwTsEn/1AUTOBRcKmQ=="
CSHARP_LS_URL = f"https://api.nuget.org/v3-flatcontainer/csharp-ls/{CSHARP_LS_VERSION}/csharp-ls.{CSHARP_LS_VERSION}.nupkg"
TYPESCRIPT_DIR = "typescript-5.9.3-lsp-4.4.1"
CSHARP_DIR = f"csharp-ls-{CSHARP_LS_VERSION}"
EXTRA_BIN = [*(str(TOOLS_HOME / NPM_LOCK_DIR / group / "bin") for group in NPM_GROUPS),
             str(TOOLS_HOME / TYPESCRIPT_DIR / "node_modules" / ".bin"), str(TOOLS_HOME / CSHARP_DIR),
             str(TOOLS_HOME / "bin"), "/usr/lib/qt6/bin", "/usr/lib/go/bin"]
LANG_PACKS = {
    "Python": {"apt": ["python3-pylsp", "python3-pyflakes", "python3-autopep8"], "tools": ["python3"]},
    "C": {"apt": ["clangd", "build-essential", "gdb"], "tools": ["cc"]},
    "C++": {"apt": ["clangd", "build-essential", "gdb"], "tools": ["c++"]},
    "Rust": {"apt": ["rustc", "cargo", "rust-src", "gdb"], "tools": ["cargo"]},
    "Go": {"apt": ["golang-go", "gopls"], "tools": ["go"]},
    "JavaScript": {"apt": ["nodejs", "npm"], "npm": ["typescript"], "tools": ["node"]},
    "TypeScript": {"apt": ["nodejs", "npm"], "npm": ["typescript", "tsx"], "tools": ["node", "tsx"]},
    "Java": {"apt": ["default-jdk"], "tools": ["javac"]},
    "Shell": {"apt": ["shellcheck", "nodejs", "npm"], "npm": ["bash"], "tools": ["bash"]},
    "HTML": {"apt": ["nodejs", "npm"], "npm": ["web"], "tools": []},
    "CSS": {"apt": ["nodejs", "npm"], "npm": ["web"], "tools": []},
    "JSON": {"apt": ["nodejs", "npm"], "npm": ["web"], "tools": []},
    "YAML": {"apt": ["nodejs", "npm"], "npm": ["yaml"], "tools": []},
    "QML": {"apt": ["qt6-declarative-dev-tools", "qt6-qmlls-plugins"], "tools": ["qml"]},
    "Lua": {"apt": ["lua5.4"], "tools": ["lua5.4"]},
    "SQL": {"apt": ["sqlite3"], "tools": ["sqlite3"]},
    "CMake": {"apt": ["cmake", "ninja-build", "build-essential"], "tools": ["cmake"]},
    "C#": {"apt": ["dotnet-sdk-10.0"], "dotnet": ["csharp-ls"], "tools": ["dotnet"]},     # (csharp-ls: .NET's own tool, into Code's tools folder)
    "GDScript": {"flatpak": ["org.godotengine.Godot"], "tools": []},       # (its helper and its runner are the Godot editor)
    "GLSL": {"apt": ["glslang-tools"], "tools": ["glslangValidator"]},
}
# What a new file in each language starts with (the cursor goes where the first line of real work goes).
TEMPLATES = {
    "Python": 'def main():\n    print("Hello")\n\n\nif __name__ == "__main__":\n    main()\n',
    "C": '#include <stdio.h>\n\nint main(void)\n{\n    printf("Hello\\n");\n    return 0;\n}\n',
    "C++": '#include <iostream>\n\nint main()\n{\n    std::cout << "Hello" << std::endl;\n    return 0;\n}\n',
    "Rust": 'fn main() {\n    println!("Hello");\n}\n',
    "Go": 'package main\n\nimport "fmt"\n\nfunc main() {\n\tfmt.Println("Hello")\n}\n',
    "JavaScript": 'console.log("Hello");\n', "TypeScript": 'const greeting: string = "Hello";\nconsole.log(greeting);\n',
    "Java": 'public class Main {\n    public static void main(String[] args) {\n        System.out.println("Hello");\n    }\n}\n',
    "Shell": '#!/usr/bin/env bash\nset -euo pipefail\n\necho "Hello"\n',
    "HTML": '<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n  <meta name="viewport" content="width=device-width, initial-scale=1">\n  <title>Hello</title>\n</head>\n<body>\n  <h1>Hello</h1>\n</body>\n</html>\n',
    "CSS": 'body {\n  font-family: system-ui, sans-serif;\n  margin: 2rem;\n}\n', "JSON": '{\n  \n}\n',
    "QML": 'import QtQuick\n\nRectangle {\n    width: 400; height: 300\n    Text { anchors.centerIn: parent; text: "Hello" }\n}\n',
    "GDScript": 'extends Node\n\n\nfunc _ready() -> void:\n\tprint("Hello")\n',
    "Godot Shader": "shader_type canvas_item;\n\nvoid fragment() {\n\tCOLOR = texture(TEXTURE, UV);\n}\n",
    "GLSL": "#version 450\n\nlayout(location = 0) in vec2 uv;\nlayout(location = 0) out vec4 colour;\n\nvoid main() {\n    colour = vec4(uv, 0.0, 1.0);\n}\n",
    "HLSL": "float4 PS(float2 uv : TEXCOORD0) : SV_Target\n{\n    return float4(uv, 0, 1);\n}\n",
    "Lua": 'print("Hello")\n', "SQL": "SELECT 'Hello';\n", "Markdown": "# Title\n\n", "YAML": "", "TOML": "", "Text": "",
}
# the first-named file for languages whose files are known by name, not by an ending
NEW_NAMES = {"Make": "Makefile", "CMake": "CMakeLists.txt", "Docker": "Dockerfile", "Java": "Main.java"}


def _install_tool_snapshot(home: Path, name: str, populate, files: tuple) -> None:
    dest = home / name
    if dest.is_dir() and all((dest / path).is_file() for path in files):
        return
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home, prefix=".install-") as tmp:
        stage = Path(tmp) / "tools"
        stage.mkdir()
        populate(stage)
        if not all((stage / path).is_file() for path in files):
            raise OSError("The installer didn't put all the expected tools in place.")
        try:
            stage.rename(dest)
        except OSError:
            if not all((dest / path).is_file() for path in files):
                raise


def _run_tool_install(argv, stage, run, *, env=None):
    done = run(argv, cwd=stage, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800, env=env)
    if done.returncode:
        tail = (done.stderr or done.stdout).strip().splitlines()
        raise OSError("The package manager couldn't install the helper" + (f" ({tail[-1][:120]})" if tail else "") + ".")


def _install_npm_tools(npm: str, home: Path, group: str, run=subprocess.run) -> None:
    data = NPM_LOCK_PATH.read_text(encoding="utf-8")
    if hashlib.sha256(data.encode("utf-8")).hexdigest() != NPM_LOCK_SHA256:
        raise OSError("Forge couldn't verify its language tool lock. No packages were installed.")
    lock = json.loads(data)[group]
    packages = lock["packages"]
    package = {**packages[""], "private": True}
    executables = tuple(exe for name in package["dependencies"] for exe in packages["node_modules/" + name]["bin"])

    def populate(stage):
        (stage / "package.json").write_text(json.dumps(package, indent=2), encoding="utf-8")
        (stage / "package-lock.json").write_text(json.dumps(lock, indent=2), encoding="utf-8")
        _run_tool_install([npm, "ci", "--ignore-scripts", "--include=optional", "--no-audit", "--no-fund", "--registry", NPM_REGISTRY], stage, run)
        (stage / "bin").mkdir()
        for exe in executables:
            (stage / "bin" / exe).symlink_to(Path("..") / "node_modules" / ".bin" / exe)

    _install_tool_snapshot(home / NPM_LOCK_DIR, group, populate, ("package-lock.json", *(f"bin/{exe}" for exe in executables)))


class _NuGetRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.hostname != "api.nuget.org" or target.port not in (None, 443) or target.username is not None:
            raise OSError("The C# helper download left the NuGet registry.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_csharp_ls() -> bytes:
    limit = 24 * 1024 * 1024
    with urllib.request.build_opener(_NuGetRedirect()).open(CSHARP_LS_URL, timeout=120) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise OSError("The C# helper download is too large.")
    return data


def _install_csharp_ls(dotnet: str, home: Path, run=subprocess.run, fetch=_fetch_csharp_ls) -> None:
    def populate(stage):
        data = fetch()
        if base64.b64encode(hashlib.sha512(data).digest()).decode("ascii") != CSHARP_LS_SHA512:
            raise OSError("The C# helper download couldn't be verified.")
        from xml.sax.saxutils import quoteattr
        feed = stage.parent / "feed"
        feed.mkdir()
        (feed / f"csharp-ls.{CSHARP_LS_VERSION}.nupkg").write_bytes(data)
        config = stage.parent / "NuGet.Config"
        config.write_text(f"<configuration><packageSources><clear/><add key=\"verified\" value={quoteattr(str(feed))}/>"
                          "</packageSources></configuration>", encoding="utf-8")
        env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1",
                   NUGET_PACKAGES=str(stage.parent / "packages"))
        _run_tool_install([dotnet, "tool", "install", "csharp-ls", "--tool-path", str(stage), "--version", CSHARP_LS_VERSION,
                           "--configfile", str(config), "--no-cache"], stage, run, env=env)
        (stage / "installed.json").write_text(json.dumps({"csharp-ls": {"version": CSHARP_LS_VERSION, "url": CSHARP_LS_URL,
                                                                        "sha512": CSHARP_LS_SHA512}}, indent=2), encoding="utf-8")

    _install_tool_snapshot(home, CSHARP_DIR, populate, ("installed.json", "csharp-ls"))


def which(program: str):
    """A program on the PATH, or in Code's own tools folder and the places Ubuntu puts some helpers (qmlls, gopls)."""
    return shutil.which(program) or shutil.which(program, path=os.pathsep.join(EXTRA_BIN))


def language_of(path: str, head: str = "") -> str:
    return (vsc.associated(path, ASSOCIATIONS) if ASSOCIATIONS else "") or _language_of(path, head)


def _language_of(path: str, head: str = "") -> str:
    name = Path(path).name
    suffix = Path(path).suffix.lower()
    for lang, (ends, *_rest) in LANGS.items():
        if lang == "Text":                                    # (last: a language a grammar brought, as .tex or .log, comes first)
            continue
        if name in ends or (suffix and suffix in ends) or (name.startswith(".") and name in ends):
            return "C++" if lang == "C" and suffix == ".h" and cpp_header(path, head) else lang
    if name in LANGS["Text"][0] or suffix in LANGS["Text"][0]:
        return "Text"
    if head.startswith("#!"):
        first = head.split("\n", 1)[0]
        for word, lang in SHEBANG.items():
            if re.search(rf"\b{word}[0-9.]*\b", first):
                return lang
    return "Text"


CPP_MARKS = re.compile(r"^\s*(class|namespace|template)\b|\b(UCLASS|USTRUCT|UENUM|UINTERFACE|GENERATED_BODY|constexpr|nullptr|public:|private:|protected:)|#include\s*<[a-z_]+>|std::|::", re.M)


def cpp_header(path: str, head: str = "") -> bool:
    """A .h file is C until it shows otherwise: C++ words in what's read of it, or a .cpp of the same name beside it
    (or in the Private/ folder Unreal keeps its sources in)."""
    if head and CPP_MARKS.search(head):
        return True
    p = Path(path)
    try:
        beside = [p.parent, p.parent.parent / "Private", p.parent.parent / "src", p.parent.parent / "Source"]
        return any((d / (p.stem + ext)).is_file() for d in beside for ext in (".cpp", ".cc", ".cxx"))
    except OSError:
        return False


def fuzzy(query: str, text: str) -> int:
    """A score for `query` as a subsequence of `text` (higher is better), or -1 when it isn't one."""
    q, t = query.lower(), text.lower()
    if not q:
        return 0
    base = t.rsplit("/", 1)[-1]
    score, at, last = 0, 0, -2
    for ch in q:
        found = t.find(ch, at)
        if found < 0:
            return -1
        score += 6 if found == last + 1 else 1
        if found == 0 or t[found - 1] in "/_-. ":
            score += 4
        last, at = found, found + 1
    if q in base:
        score += 25 + (15 if base.startswith(q) else 0)
    return score - len(t) // 12


BORROWED = re.compile(r"(^|/)(addons|ThirdParty|third_party|vendor|external|node_modules)/")    # other people's code, after the project's own


def rank_symbols(query: str, items: list, cap: int = 200) -> list:
    """Symbols that fit what's typed, best first: the name itself, then names starting with it, then names with it
    inside, then its letters in order (pp → physicsProcess). A space or # in the query is ignored."""
    q = query.replace("#", "").strip().replace(" ", "")
    if not q:
        return sorted(items, key=lambda it: (bool(BORROWED.search(it["rel"])), it["name"].lower(), it["rel"]))[:cap]
    ql, scored = q.lower(), []
    for it in items:
        n = it["name"].lower()
        if n == ql:
            s = 1000
        elif n.startswith(ql) or n.lstrip("_").startswith(ql):
            s = 800 - len(n)
        elif ql in n:
            s = 600 - n.index(ql) - len(n) // 4
        else:
            f = fuzzy(q, it["name"])
            if f < 0:
                continue
            s = min(f, 400)
        scored.append((s, it))
    scored.sort(key=lambda x: (-x[0], bool(BORROWED.search(x[1]["rel"])), x[1]["name"].lower(), x[1]["rel"], x[1]["line"]))
    return [it for _s, it in scored[:cap]]
