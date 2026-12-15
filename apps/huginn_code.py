"""Code: Huginn's code editor. A folder is the project: its files down the left, open files as tabs, a terminal
underneath, Git built in, search across the project, and language servers (the same ones VS Code uses) for
completions, live problems and go-to-definition.

Opening a file when Code is already running hands it to the open window (one Code at a time)."""
import base64
import bisect
import fnmatch
import hashlib
import itertools
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import (Property, QFileSystemWatcher, QKeyCombination, QObject, QProcess, QSizeF, QStandardPaths, Qt, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextLayout
from PySide6.QtQuick import QQuickImageProvider

import huginn_build as hb
import huginn_code_ai as hca
import huginn_code_game as hgame
import huginn_shader_preview as hsp
import huginn_code_deck as hdeck
import huginn_code_studio as hstudio
import huginn_budgets as hbud
import huginn_crash as hcrash
import huginn_code_more as more
import huginn_code_tests as ct
import huginn_container as hc
import huginn_debug as hd
import huginn_emmet as emmet
import huginn_extensions as hx
import huginn_store
import huginn_textmate as tmg
import huginn_notebook as nbk
import huginn_remote as hr
import huginn_vcs as vcs
import huginn_vscode as vsc

STATE = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "code.json"
TEXT_LIMIT = 8 * 1024 * 1024
HEAVY = {".git", "node_modules", "__pycache__", ".venv", "venv", "target", "build", "dist", ".mypy_cache", ".pytest_cache", ".tox", ".cache", ".idea", ".gradle",
         # what game engines make and keep: Godot's imports, Unreal's builds and caches
         ".godot", ".import", "build-release", "Intermediate", "Binaries", "DerivedDataCache", "Saved", "Packaged"}
LIST_LIMIT = 30000

# name: (suffixes or file names, line comment, block comment, key words, LSP language id, servers to try)
LANGS = {
    "Python": ((".py", ".pyw", ".pyi"), "#", None, "and as assert async await break class continue def del elif else except finally for from global if import in is lambda match case nonlocal not or pass raise return try while with yield None True False self cls",
               "python", [["pylsp"], ["pyright-langserver", "--stdio"], ["jedi-language-server"]]),
    "C": ((".c", ".h"), "//", ("/*", "*/"), "auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while bool true false NULL",
          "c", [["clangd"]]),
    "C++": ((".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".inl", ".ipp", ".tpp"), "//", ("/*", "*/"), "alignas auto bool break case catch char class const constexpr continue default delete do double else enum explicit export extern false float for friend if inline int long mutable namespace new noexcept nullptr operator override private protected public return short signed sizeof static struct switch template this throw true try typedef typename union unsigned using virtual void volatile while co_await co_return",
            "cpp", [["clangd"]]),
    "Rust": ((".rs",), "//", ("/*", "*/"), "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while",
             "rust", [["rust-analyzer"]]),
    "Go": ((".go",), "//", ("/*", "*/"), "break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var true false nil",
           "go", [["gopls"]]),
    "JavaScript": ((".js", ".mjs", ".cjs", ".jsx"), "//", ("/*", "*/"), "async await break case catch class const continue debugger default delete do else export extends finally for function if import in instanceof let new of return static super switch this throw try typeof var void while yield true false null undefined",
                   "javascript", [["typescript-language-server", "--stdio"]]),
    "TypeScript": ((".ts", ".tsx", ".mts"), "//", ("/*", "*/"), "abstract as async await break case catch class const continue declare default delete do else enum export extends finally for from function if implements import in instanceof interface let namespace new of private protected public readonly return static super switch this throw try type typeof var void while yield true false null undefined",
                   "typescript", [["typescript-language-server", "--stdio"]]),
    "QML": ((".qml",), "//", ("/*", "*/"), "import property signal readonly required alias function var let const if else for while return true false null undefined id component default",
            "qml", [["qmlls"], ["qmlls6"]]),
    "Java": ((".java",), "//", ("/*", "*/"), "abstract boolean break byte case catch char class const continue default do double else enum extends final finally float for if implements import instanceof int interface long new package private protected public return short static super switch this throw throws try void volatile while true false null var record",
             "java", [["jdtls"]]),
    "C#": ((".cs",), "//", ("/*", "*/"), "abstract as base bool break case catch class const continue decimal default do double else enum event false finally float for foreach if in int interface internal is namespace new null object out override private protected public readonly ref return sealed static string struct switch this throw true try using var virtual void while async await",
           "csharp", [["csharp-ls"], ["omnisharp", "-lsp"]]),
    "Shell": ((".sh", ".bash", ".zsh", ".bashrc", ".profile", ".zshrc"), "#", None, "if then else elif fi for while until do done case esac in function return exit export local readonly set unset echo cd source shift",
              "shellscript", [["bash-language-server", "start"]]),
    "JSON": ((".json", ".jsonc", ".hsheet", ".hslides", ".code-workspace", ".uproject", ".uplugin", ".ipynb"), "", None, "true false null", "json", [["vscode-json-languageserver", "--stdio"]]),
    "YAML": ((".yml", ".yaml"), "#", None, "true false null yes no on off", "yaml", [["yaml-language-server", "--stdio"]]),
    "TOML": ((".toml",), "#", None, "true false", "toml", [["taplo", "lsp", "stdio"]]),
    "Settings": ((".conf", ".ini", ".cfg", ".desktop", ".service", ".list", ".env", ".properties", ".gitignore", ".gitattributes", ".editorconfig"), "#", None, "true false yes no on off", "ini", []),
    "Markdown": ((".md", ".markdown"), "", None, "", "markdown", []),
    "HTML": ((".html", ".htm", ".xml", ".svg", ".ui", ".xhtml"), "", ("<!--", "-->"), "", "html", [["vscode-html-language-server", "--stdio"]]),
    "CSS": ((".css", ".scss", ".less"), "", ("/*", "*/"), "important", "css", [["vscode-css-language-server", "--stdio"]]),
    "SQL": ((".sql",), "--", ("/*", "*/"), "select from where insert into values update set delete create table drop alter join left right inner outer on group by order having limit as and or not null primary key", "sql", []),
    # Game engines. GDScript's helper is the Godot editor itself (it answers on a port while the project is open in it:
    # huginn_lsp_tcp.py carries the conversation there); Unreal's C++ goes to clangd like any other.
    "GDScript": ((".gd",), "#", None, "and as assert await break breakpoint class class_name const continue elif else enum extends for func if in is match not or pass preload load return self "
                 "signal static super var void when while yield true false null PI TAU INF NAN export onready tool master puppet remote",
                 "gdscript", [["python3", str(Path(__file__).resolve().with_name("huginn_lsp_tcp.py")), "127.0.0.1", "6005"]]),
    "Godot Resource": ((".tscn", ".tres", ".godot", ".import", ".gdextension", ".escn", ".remap"), ";", None, "true false null", "godot-resource", []),
    "Godot Shader": ((".gdshader", ".gdshaderinc"), "//", ("/*", "*/"), "shader_type render_mode uniform varying const in out inout struct void return if else for while do switch case default break continue discard "
                     "instance global group_uniforms lowp mediump highp flat smooth true false source_color hint_range hint_normal hint_default_white hint_default_black hint_screen_texture "
                     "hint_depth_texture filter_nearest filter_linear repeat_enable repeat_disable spatial canvas_item particles sky fog", "gdshader", []),
    "GLSL": ((".glsl", ".vert", ".frag", ".geom", ".comp", ".tesc", ".tese", ".vsh", ".fsh", ".rgen", ".rchit", ".rmiss"), "//", ("/*", "*/"),
             "attribute const uniform varying buffer shared coherent volatile restrict readonly writeonly layout centroid flat smooth noperspective patch sample break continue do for while "
             "switch case default if else subroutine in out inout true false invariant precise discard return struct precision lowp mediump highp void", "glsl", [["glsl_analyzer"], ["glslls", "--stdin"]]),
    "HLSL": ((".hlsl", ".hlsli", ".fx", ".fxh", ".usf", ".ush", ".cginc", ".compute", ".shader"), "//", ("/*", "*/"),
             "break case cbuffer tbuffer class const continue default discard do else export extern false for if in inline inout interface namespace nointerpolation noperspective out packoffset "
             "precise register return row_major column_major sample shared static struct switch technique pass true typedef uniform volatile while linear centroid groupshared void", "hlsl", []),
    "Lua": ((".lua",), "--", ("--[[", "]]"), "and break do else elseif end false for function if in local nil not or repeat return then true until while", "lua", [["lua-language-server"]]),
    "Make": (("Makefile", "makefile", "GNUmakefile", ".mk"), "#", None, "ifeq ifneq ifdef ifndef else endif include define endef export", "makefile", []),
    "CMake": (("CMakeLists.txt", ".cmake"), "#", None, "if else elseif endif foreach endforeach function endfunction macro endmacro set project add_executable add_library target_link_libraries find_package include", "cmake", []),
    "Docker": (("Dockerfile", "Containerfile"), "#", None, "FROM RUN CMD LABEL EXPOSE ENV ADD COPY ENTRYPOINT VOLUME USER WORKDIR ARG ONBUILD STOPSIGNAL HEALTHCHECK SHELL AS", "dockerfile", []),
    "Diff": ((".diff", ".patch"), "", None, "", "diff", []),
    "Text": ((".txt", ".text", ".log", ".csv", ".tsv", ".rst", ".tex", ".srt"), "", None, "", "plaintext", []),
}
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
SERVER_SETTINGS = {"pylsp": {"plugins": {"pycodestyle": {"enabled": False}, "mccabe": {"enabled": False}, "pyflakes": {"enabled": True}}}}
SHEBANG = {"python": "Python", "bash": "Shell", "sh": "Shell", "zsh": "Shell", "node": "JavaScript", "godot": "GDScript"}
# {f} is the file and {out} a program built from it, both quoted for the shell when filled in (a file may be called
# anything, $(…) and quotes included); what's built goes in a folder only you can read, never a shared /tmp name.
LSP_MAX = 64 * 1024 * 1024                                # the most one language-server message may be
LSP_WAIT_MS = 30_000                                      # how long one question to a helper may go unanswered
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
NPM_LOCK_PATH = Path(__file__).resolve().parent / "data" / "forge-npm-lock.json"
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


ASSOCIATIONS = []          # [(glob, language)] from the open project's files.associations (.vscode/settings.json)


GRAMMAR_LANGS = set()     # languages LANGS has from grammars (VS Code's, extensions'): Forge's own ones knew nothing of them


def grammar_languages(reg) -> None:
    """The languages the grammars bring that Forge doesn't know, added to LANGS: their file endings and names, and
    their comments (from the language's configuration), so such a file opens as its language and is coloured."""
    for name in GRAMMAR_LANGS:
        LANGS.pop(name, None)
    GRAMMAR_LANGS.clear()
    for lid, row in sorted(reg.languages.items()):
        if not row.get("scope") or vsc.language_name(lid, LANGS):
            continue
        name = str((row["aliases"] or [lid])[0]).strip()[:40] or lid
        if name in LANGS or not row["extensions"] + row["filenames"]:
            continue
        conf = vsc.load_jsonc(row["config"]) if row.get("config") else None
        comments = conf.get("comments") if isinstance(conf, dict) and isinstance(conf.get("comments"), dict) else {}
        line = comments.get("lineComment") if isinstance(comments.get("lineComment"), str) else ""
        block = comments.get("blockComment")
        block = tuple(block) if isinstance(block, list) and len(block) == 2 and all(isinstance(x, str) and x for x in block) else None
        ends = tuple(dict.fromkeys([e.lower() for e in row["extensions"] if isinstance(e, str)] + [f for f in row["filenames"] if isinstance(f, str)]))
        LANGS[name] = (ends, line, block, "", lid, [])
        GRAMMAR_LANGS.add(name)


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


# ============================================================================================ colouring
# The language helper's semantic tokens (what each name is: a parameter, a property, a type…) as the styler's kinds.
# Comments, strings, numbers, key words and operators are left to the styler's own reading of the line.
SEM_TYPES = ["namespace", "type", "class", "enum", "interface", "struct", "typeParameter", "parameter", "variable", "property", "enumMember", "event",
             "function", "method", "macro", "keyword", "modifier", "comment", "string", "number", "regexp", "operator", "decorator", "label"]
SEM_MODS = ["declaration", "definition", "readonly", "static", "deprecated", "abstract", "async", "modification", "documentation", "defaultLibrary"]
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


def _rule_settings(rule) -> dict:
    """A theme rule [scope, colour, style] as what it sets: its colour if it has one, its style if it says one ("none"
    takes a style away: a theme's "fontStyle": "")."""
    out = {}
    if rule[1]:
        out["fg"] = rule[1]
    if rule[2]:
        out["style"] = "" if rule[2] == "none" else rule[2]
    return out


class _Formats(dict):
    """A highlighter's formats by kind; a VS Code theme's own colours ("tm:#RRGGBB:italic bold") made when first used."""

    def __missing__(self, key):
        if not isinstance(key, str) or not key.startswith("tm:"):
            raise KeyError(key)
        _, fg, how = key.split(":", 2)
        f = QTextCharFormat()
        if fg:
            f.setForeground(QColor(fg))
        f.setFontItalic("italic" in how)
        if "bold" in how:
            f.setFontWeight(QFont.Weight.Bold)
        f.setFontUnderline("underline" in how)
        f.setFontStrikeOut("strikethrough" in how)
        self[key] = f
        return f


class CodeStyler(QSyntaxHighlighter):
    """Comments (line and block), strings (including Python's triple quotes), numbers, key words, types, function
    names, decorators and preprocessor lines, carried across lines with the block state; brackets by how deep they
    are (the depth carried in the state too: state = what's open % 8 + depth * 8); and, laid over those, what the
    language's helper says each name is (semantic tokens), for lines that still read as they did when it said."""
    BRACKETS = "()[]{}"
    WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    NUMBER = re.compile(r"0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(\.\d+)?([eE][+-]?\d+)?")
    COLON = re.compile(r"\s*:")
    QUOTED = {q: re.compile(r"(?:[^%s\\]|\\.)*" % re.escape(q)) for q in "\"'`"}     # a string's inside, its escapes stepped over
    LONG = 10000              # a line longer than this is coloured only so far (a minified file's one line of megabytes)

    def __init__(self, document, language: str, colours: dict, lazy: bool = False, grammar=None, rules=None):
        super().__init__(None)
        # with a grammar (VS Code's, huginn_textmate): its tokens, coloured by the theme's own rules when a VS Code theme
        # is in use, else by kind (huginn_textmate.KINDS) in Forge's colours. The line state is then a number for each
        # different grammar state and bracket depth there has been (Qt keeps a number for each line)
        self.tm = grammar
        self.tm_theme = tmg.Theme([(r[0], _rule_settings(r)) for r in rules if isinstance(r, (list, tuple)) and len(r) >= 3 and isinstance(r[0], str)]) \
            if rules else tmg.kind_theme()
        self.tm_kinds = not rules
        self.tm_states, self.tm_ids = [], {}
        self.burst_start = self.burst_last = 0.0
        self.cascade = False                                  # (the long pass took over a change's colouring: it may stop early)
        self.frontier = None                                  # where the long pass has got to (None: every line coloured when asked)
        self.lazy = False                                     # (set when the long pass is used: shown first, coloured after)
        _, self.line, self.block, words, *_ = LANGS.get(language, LANGS["Text"])
        self.words = set(words.split())
        self.types = TYPES.get(language, frozenset())
        self.lang = language
        # a run of characters that can't start anything coloured is passed over in one step (the same colours as
        # looking at each, many times faster): not a word's or a number's, a quote, @ $ %, nor a comment's first
        starts = "".join(sorted({c[0] for c in (self.line, *(self.block or ())) if c}))
        self.pairs = bool(colours.get("br0")) and language not in ("Text", "Markdown", "Diff")
        self.plain = re.compile(r"[^\w\"'`@$%%%s%s]+" % (re.escape(starts), re.escape(self.BRACKETS) if self.pairs else ""))
        self.fmt = _Formats()
        for name in ("key", "comment", "string", "number", "type", "func", "deco", "head", "br0", "br1", "br2", "param", "prop", "ns", "enumm", "plain"):
            f = QTextCharFormat()
            f.setForeground(QColor(colours.get(name) or (colours.get("type") if name in ("ns", "enumm") else colours.get("plain") if name in ("param", "prop") else None)
                                   or colours.get("key", "#888888")))
            self.fmt[name] = f
        self.fmt["key"].setFontWeight(QFont.Weight.DemiBold)
        self.fmt["head"].setFontWeight(QFont.Weight.Bold)
        self.fmt["comment"].setFontItalic(True)
        self.fmt["param"].setFontItalic(True)
        for name, how in (("bold", "bold"), ("italic", "italic")):         # (Markdown's **bold** and *italic*: the text's own colour)
            f = QTextCharFormat()
            f.setFontWeight(QFont.Weight.Bold) if how == "bold" else f.setFontItalic(True)
            self.fmt[name] = f
        self.sem = {}                                         # line -> (its text when the helper said, ((start, length, kind)…))
        if document is not None and lazy and (grammar is not None or language not in ("Text", "Markdown", "Diff")):
            self.frontier = 0
            self.lazy = True
            document.contentsChange.connect(self._moved)      # (before the highlighter's own reading of it: it asks where the pass is)
            QTimer.singleShot(0, self._slice)
        elif document is not None and grammar is not None:
            document.contentsChange.connect(self._moved)      # (the pass may take over a long change: it follows the text)
        if document is not None:
            self.setDocument(document)

    def scan(self, text: str, state: int) -> tuple:
        """A line's colours as ([(start, length, kind)…], the state it leaves for the next line), from the state the
        line before left (-1 for none). What colouring a line means, apart from where it goes."""
        out, st = [], -1
        lang = self.lang
        if self.tm is not None:
            if len(text) > LONG_LINE:
                return out, state
            return self._tm_scan(text, state)
        if lang == "Text":
            return out, st
        if lang == "Markdown":
            if text.startswith("#"):
                out.append((0, len(text), "head"))
            elif text.startswith("```"):
                out.append((0, len(text), "comment"))
            elif text.lstrip().startswith(("- ", "* ", "> ", "1. ")):
                out.append((0, len(text) - len(text.lstrip()) + 1, "key"))
            return out, st
        if lang == "Diff":
            if text.startswith("+"):
                out.append((0, len(text), "string"))
            elif text.startswith("-"):
                out.append((0, len(text), "deco"))
            elif text.startswith("@@"):
                out.append((0, len(text), "type"))
            return out, st
        if len(text) > LONG_LINE:                             # (as VS Code: a line this long isn't coloured. Drawn in coloured
            return out, state                                 # pieces, it took seconds a key, the line laid out again for each)
        if len(text) > self.LONG:
            text = text[:self.LONG]
        out, st = self._scan(text, state)
        return out, st

    TM_PLAIN = ("string", "comment", "constant.character", "constant.other.symbol", "markup.raw", "markup.inline.raw")

    def _tm_scan(self, text: str, state: int) -> tuple:
        """A line coloured by its grammar: (spans, the state after it). The spans don't overlap and neighbours that
        look the same are one, as Qt makes them (so a line coloured in the long pass is the same as one coloured
        when shown)."""
        frame, depth = self.tm_states[state] if 0 <= state < len(self.tm_states) else (None, 0)
        tokens, frame = self.tm.line(text, frame, state < 0)
        out, style, kinds, pairs, same = [], self.tm_theme.style, self.tm_kinds, self.pairs, self._same

        def add(a, n, kind):
            if not kind or kind == "plain" or n <= 0:
                return
            if out and out[-1][0] + out[-1][1] == a and (out[-1][2] == kind or same(out[-1][2], kind)):
                out[-1] = (out[-1][0], out[-1][1] + n, out[-1][2])
            else:
                out.append((a, n, kind))
        for a, b, scopes in tokens:
            got = style(scopes)
            if kinds:
                kind = got.get("kind")
            else:
                fg, how = got.get("fg", ""), got.get("style", "")
                kind = f"tm:{fg}:{how}" if fg or how else None
            if pairs and not any(sc.startswith(self.TM_PLAIN) for sc in scopes):
                piece = text[a:b]
                if "(" in piece or ")" in piece or "[" in piece or "]" in piece or "{" in piece or "}" in piece:
                    k0 = a
                    for k, ch in enumerate(piece, a):
                        if ch in "([{":
                            add(k0, k - k0, kind)
                            add(k, 1, f"br{depth % 3}")
                            depth += 1
                            k0 = k + 1
                        elif ch in ")]}":
                            depth = max(0, depth - 1)
                            add(k0, k - k0, kind)
                            add(k, 1, f"br{depth % 3}")
                            k0 = k + 1
                    add(k0, b - k0, kind)
                    continue
            add(a, b - a, kind)
        key = (frame, depth)
        sid = self.tm_ids.get(key)
        if sid is None:
            sid = self.tm_ids[key] = len(self.tm_states)
            self.tm_states.append(key)
        return out, sid

    def _same(self, k1: str, k2: str) -> bool:
        """Whether two kinds look the same here (Qt makes one range of them)."""
        cache = self.__dict__.setdefault("_same_cache", {})
        got = cache.get((k1, k2))
        if got is None:
            got = cache[(k1, k2)] = self.fmt[k1] == self.fmt[k2]
        return got

    def _scan(self, text: str, state: int) -> tuple:
        base, depth = (state % 8, state // 8) if state >= 0 else (-1, 0)
        out, st = self._code(text, base, depth)
        return out, st

    def _code(self, text: str, state: int, depth: int) -> tuple:
        out, lang, pairs = [], self.lang, self.pairs
        i, n = 0, len(text)
        st = 0
        if state == 1 and self.block:                        # inside a block comment
            end = text.find(self.block[1])
            if end < 0:
                out.append((0, n, "comment"))
                st = 1
                return out, st + depth * 8
            out.append((0, end + len(self.block[1]), "comment"))
            i = end + len(self.block[1])
        elif state in (2, 3):                                # inside a Python triple-quoted string
            quote = '"""' if state == 2 else "'''"
            end = text.find(quote)
            if end < 0:
                out.append((0, n, "string"))
                st = (state)
                return out, st + depth * 8
            out.append((0, end + 3, "string"))
            i = end + 3
        if lang in HASH_LINES and text.lstrip().startswith("#"):
            out.append((0, n, "deco"))
            return out, st + depth * 8
        if lang in ("Settings", "Godot Resource"):
            lead = text.lstrip()
            if lang == "Settings" and lead.startswith(";"):            # (Windows-style .ini files, Unreal's among them)
                out.append((0, n, "comment"))
                return out, st + depth * 8
            if lead.startswith("[") and (lang == "Settings" or state != 1):
                end = text.find(" ") if lang == "Godot Resource" and " " in text else n
                out.append((0, end, "head"))               # [Section], or [node …] with its attributes after
                i = end
        plain = self.plain
        while i < n:
            m = plain.match(text, i)
            if m:
                i = m.end()
                if i >= n:
                    break
            ch = text[i]
            if self.block and text.startswith(self.block[0], i):
                end = text.find(self.block[1], i + len(self.block[0]))
                if end < 0:
                    out.append((i, n - i, "comment"))
                    st = (1)
                    return out, st + depth * 8
                out.append((i, end + len(self.block[1]) - i, "comment"))
                i = end + len(self.block[1])
                continue
            if self.line and text.startswith(self.line, i) and (self.line != "#" or lang not in ("C", "C++")):
                if self.line == "#" and lang == "Shell" and i > 0 and text[i - 1] not in " \t;":
                    i += 1
                    continue
                out.append((i, n - i, "comment"))
                return out, st + depth * 8
            if lang in ("Python", "GDScript") and text.startswith(('"""', "'''"), i):
                quote = text[i:i + 3]
                end = text.find(quote, i + 3)
                if end < 0:
                    out.append((i, n - i, "string"))
                    st = (2 if quote == '"""' else 3)
                    return out, st + depth * 8
                out.append((i, end + 3 - i, "string"))
                i = end + 3
                continue
            if ch in "\"'`":
                j = self.QUOTED[ch].match(text, i + 1).end()
                if j < n and text[j] == "\\":                          # a lone \ at the very end: the string runs out with the line
                    j = n + 1
                out.append((i, min(j + 1, n) - i, "string"))
                i = j + 1
                continue
            if ch in "$%" and lang == "GDScript" and i + 1 < n and (text[i + 1].isalpha() or text[i + 1] in '_"'):
                j = i + 1                                              # $Node/Path and %UniqueName: a node in the scene
                if text[j] == '"':
                    j = text.find('"', j + 1)
                    j = n if j < 0 else j + 1
                else:
                    while j < n and (text[j].isalnum() or text[j] in "_/"):
                        j += 1
                out.append((i, j - i, "deco"))
                i = j
                continue
            if ch == "@" and lang in ("Python", "Java", "TypeScript", "C#", "GDScript"):
                m = self.WORD.match(text, i + 1)
                if m:
                    out.append((i, m.end() - i, "deco"))
                    i = m.end()
                    continue
            if pairs and ch in "([{":
                out.append((i, 1, ("br0", "br1", "br2")[depth % 3]))
                depth += 1
                i += 1
                continue
            if pairs and ch in ")]}":
                depth = max(0, depth - 1)
                out.append((i, 1, ("br0", "br1", "br2")[depth % 3]))
                i += 1
                continue
            if ch.isdigit() and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
                m = self.NUMBER.match(text, i)
                if m:
                    out.append((i, m.end() - i, "number"))
                    i = m.end()
                    continue
            m = self.WORD.match(text, i)
            if m:
                word = m.group()
                if word in self.words:
                    out.append((i, len(word), "key"))
                elif word in self.types:
                    out.append((i, len(word), "type"))
                elif m.end() < n and text[m.end()] == "(":
                    out.append((i, len(word), "func"))
                elif word[0].isupper() and len(word) > 1 and lang not in ("Shell", "SQL", "Docker"):
                    out.append((i, len(word), "type"))
                elif lang == "JSON" and m.end() < n and self.COLON.match(text, m.end()):
                    out.append((i, len(word), "type"))
                i = m.end()
                continue
            i += 1
        return out, st + depth * 8

    def highlightBlock(self, text: str) -> None:
        if self.frontier is not None and self.currentBlock().position() >= self.frontier:
            if self.cascade:                                  # (handed to the pass: as it was, so Qt goes no further)
                return
            self.setCurrentBlockState(-1)                     # (its turn in the long pass hasn't come)
            return
        if self.tm is not None:
            # one change can colour every line after it again (a quote opened near the top): past 30 ms of that in
            # one go, the rest is the long pass's, a slice at a time, stopping where lines come out as they were
            now = time.monotonic()
            if now - self.burst_last > 0.005:
                self.burst_start = now
            self.burst_last = now
            if now - self.burst_start > 0.03 and self.document() is not None:
                at = self.currentBlock().position()
                self.frontier = at if self.frontier is None else min(self.frontier, at)
                self.cascade = True
                QTimer.singleShot(0, self._slice)
                return
        spans, st = self.scan(text, self.previousBlockState())
        fmt = self.fmt
        for start, length, kind in spans:
            self.setFormat(start, length, fmt[kind])
        sem = self.sem.get(self.currentBlock().blockNumber()) if self.sem else None
        if sem and sem[0] == text:                            # (a line changed since the helper said waits for it to say again)
            for start, length, kind in sem[1]:
                self.setFormat(start, length, fmt[kind])
        if st != -1 or self.currentBlockState() != -1:
            self.setCurrentBlockState(st)

    # ---- what the language's helper says each name is
    def set_semantic(self, spans: dict, lines: list) -> int:
        """The helper's tokens for the whole text ({line: [(start, length, kind)]}, as `lines` read): the lines whose
        colours change are coloured again, together. Returns how many."""
        new = {ln: (lines[ln], tuple(sp)) for ln, sp in spans.items() if 0 <= ln < len(lines)}
        old, self.sem = self.sem, new
        changed = sorted(ln for ln in set(old) | set(new) if old.get(ln) != new.get(ln))
        self._restyle(changed)
        return len(changed)

    def shift(self, at_line: int, delta: int) -> None:
        """Lines were added (delta > 0) or removed below at_line: what the helper said moves with its lines."""
        if delta and self.sem:
            self.sem = {(ln + delta if ln > at_line else ln): v for ln, v in self.sem.items() if not (delta < 0 and at_line < ln <= at_line - delta)}

    def _restyle(self, lines: list) -> None:
        doc = self.document()
        if doc is None or not lines:
            return
        if len(lines) <= 40:
            for ln in lines:
                b = doc.findBlockByNumber(ln)
                if b.isValid():
                    self.rehighlightBlock(b)
            return
        # many lines: their formats set straight on their layouts and the document laid out once (as the long pass)
        fmt, first, last = self.fmt, None, None
        for ln in lines:
            b = doc.findBlockByNumber(ln)
            if not b.isValid() or (self.frontier is not None and b.position() >= self.frontier):
                continue
            prev = b.previous()
            spans, _st = self.scan(b.text(), prev.userState() if prev.isValid() else -1)
            sem = self.sem.get(ln)
            if sem and sem[0] == b.text():
                spans = spans + list(sem[1])
            ranges = []
            for a, n, kind in spans:
                if n > 0:
                    r = QTextLayout.FormatRange()
                    r.start, r.length, r.format = a, n, fmt[kind]
                    ranges.append(r)
            b.layout().setFormats(ranges)
            first = b.position() if first is None else min(first, b.position())
            last = max(last or 0, b.position() + b.length())
        if first is not None:
            doc.markContentsDirty(first, min(last, doc.characterCount()) - first)

    # A long text is coloured a slice at a time after it's shown, from the top: each slice's lines get their colours
    # and the document lays out that stretch once (line by line, a long file would be laid out thousands of times).
    def _moved(self, at: int, gone: int, came: int) -> None:
        f = self.frontier                                     # (lines from `frontier` on haven't had their turn yet)
        self.typed_at = time.monotonic()
        if f is not None and at < f:
            self.frontier = f + came - gone if at + gone <= f else at
        h = getattr(self, "held_from", None)                  # (coloured, not told yet: told from where it now is)
        if h is not None and at < h:
            self.held_from = max(0, h + came - gone) if at + gone <= h else at

    def _slice(self) -> None:
        doc = self.document()
        if doc is None or self.frontier is None:
            return
        if self.frontier >= doc.characterCount() - 1:
            self.frontier = None
            if getattr(self, "held_from", None) is not None and self.held_from < doc.characterCount() - 1:
                doc.markContentsDirty(self.held_from, doc.characterCount() - 1 - self.held_from)
            self.held_from = None
            return
        if time.monotonic() - getattr(self, "typed_at", 0) < 0.4:     # someone is typing: the pass waits for a pause
            QTimer.singleShot(250, self._slice)
            return
        block = doc.findBlock(self.frontier)
        start, prev = block.position(), block.previous()
        state = prev.userState() if prev.isValid() else -1
        fmt, t0, last = self.fmt, time.perf_counter(), None
        budget = 0.04 if self.tm is not None else 0.02        # (a grammar's lines are slower: more of them a slice)
        stop = False
        while block.isValid() and (last is None or time.perf_counter() - t0 < budget):
            was = block.userState()
            spans, st = self.scan(block.text(), state)
            ranges = []
            for a, n, kind in spans:
                if n <= 0:
                    continue
                r = QTextLayout.FormatRange()
                r.start, r.length, r.format = a, n, fmt[kind]
                ranges.append(r)
            block.layout().setFormats(ranges)
            block.setUserState(st)
            state, last, block = st, block, block.next()
            if self.cascade and st == was and st != -1 and last.position() > start:
                stop = True                                   # (from here on the lines are as they were)
                break
        end = last.position() + last.length()
        self.frontier = end if block.isValid() and not stop else None
        if self.frontier is None:
            self.cascade = False
        # the editor is told what's coloured in batches (each telling costs it a fixed while, besides laying the
        # lines out): at once near the top, where it's seen first, else every quarter second and at the end
        held = getattr(self, "held_from", None)
        held = start if held is None else held
        now = time.monotonic()
        if self.frontier is None or end < 40_000 or now - getattr(self, "told_at", 0.0) > 0.25:
            doc.markContentsDirty(held, min(end, doc.characterCount()) - held)
            self.held_from, self.told_at = None, now
        else:
            self.held_from = held
        if self.frontier is not None:
            QTimer.singleShot(0, self._slice)

# ============================================================================================ language servers
def doc_text(doc) -> str:
    """A helper's documentation (plain text or Markdown) as plain text for beside a suggestion: code fences dropped,
    blank lines kept to one, at most 1,500 characters."""
    text = doc.get("value", "") if isinstance(doc, dict) else doc if isinstance(doc, str) else ""
    text = re.sub(r"^```[^\n]*\n?", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:1500] + ("…" if len(text) > 1500 else "")


class LspClient(QObject):
    """One language server for one project: speaks JSON-RPC over the server's standard input and output."""
    diagnostics = Signal(str, list)          # file uri, [{line, col, endLine, endCol, severity, message, source}]
    applyEdit = Signal(dict)                 # a WorkspaceEdit the server wants made (after a command)
    ready = Signal()
    failed = Signal(str)

    def __init__(self, argv: list, root: Path, lang_id: str, parent=None):
        super().__init__(parent)
        self.argv, self.root, self.lang_id = argv, root, lang_id
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(str(root))
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.errorOccurred.connect(lambda e: self.failed.emit(f"{argv[0]} didn't start") if e == QProcess.FailedToStart else None)
        self.proc.finished.connect(lambda *_: self._gone())
        self._buf, self._next, self._waiting, self._queue = b"", 1, {}, []
        self.up, self.caps, self.alive = False, {}, True
        self.on_edit = None                                   # makes a server's workspace/applyEdit (True: all of it was made); none: refused
        self.proc.start(argv[0], argv[1:])
        self._request("initialize", {
            "processId": os.getpid(), "rootUri": root.as_uri(), "rootPath": str(root), "clientInfo": {"name": "Sunna Code"},
            "workspaceFolders": [{"uri": root.as_uri(), "name": root.name}],
            "capabilities": {"textDocument": {
                "synchronization": {"didSave": True, "dynamicRegistration": False},
                "completion": {"completionItem": {"snippetSupport": True, "documentationFormat": ["plaintext", "markdown"],
                                                  "resolveSupport": {"properties": ["documentation", "detail", "additionalTextEdits"]}}, "contextSupport": True},
                "signatureHelp": {"signatureInformation": {"documentationFormat": ["plaintext", "markdown"], "parameterInformation": {"labelOffsetSupport": True},
                                                           "activeParameterSupport": True}},
                "codeAction": {"codeActionLiteralSupport": {"codeActionKind": {"valueSet": ["", "quickfix", "refactor", "source", "source.organizeImports"]}}},
                "hover": {"contentFormat": ["plaintext", "markdown"]}, "definition": {"linkSupport": True}, "references": {}, "implementation": {"linkSupport": True}, "typeDefinition": {"linkSupport": True},
                "declaration": {"linkSupport": True}, "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
                "documentHighlight": {},
                "rename": {"prepareSupport": False},
                "publishDiagnostics": {"relatedInformation": False}, "formatting": {}, "inlayHint": {},
                "selectionRange": {}, "callHierarchy": {}, "typeHierarchy": {}, "codeLens": {},
                "semanticTokens": {"requests": {"full": True, "range": False}, "tokenTypes": SEM_TYPES, "tokenModifiers": SEM_MODS, "formats": ["relative"],
                                   "multilineTokenSupport": False, "overlappingTokenSupport": False, "augmentsSyntaxTokens": True}},
                "workspace": {"workspaceFolders": True, "configuration": True, "workspaceEdit": {"documentChanges": True}, "applyEdit": True, "executeCommand": {}}}},
            self._started, early=True)

    stopped = Signal()                       # the helper ended (crashed, or was stopped)

    def _gone(self) -> None:
        self.alive, self.up = False, False
        waiting, self._waiting = self._waiting, {}
        for then in waiting.values():                     # every question still open gets an answer: none
            try:
                then(None, {"message": "the helper stopped"})
            except Exception:                             # noqa: BLE001 (one caller's trouble doesn't keep the rest waiting)
                pass
        if not getattr(self, "_planned", False):
            try:
                self.stopped.emit()
            except RuntimeError:                          # (Forge itself going away: nobody to tell)
                pass

    def _expire(self, rid: int) -> None:
        then = self._waiting.pop(rid, None)
        if then:
            try:
                then(None, {"message": "the helper didn't answer in time"})
            except Exception:                             # noqa: BLE001
                pass

    def _started(self, result, error) -> None:
        if error:
            self.failed.emit(str(error.get("message", error)))
            return
        self.caps = (result or {}).get("capabilities", {})
        self.answered = True                              # (it did start: up again goes false when it stops)
        self._send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        self._send({"jsonrpc": "2.0", "method": "workspace/didChangeConfiguration", "params": {"settings": SERVER_SETTINGS}})
        self.up = True
        for msg in self._queue:
            self._send(msg)
        self._queue = []
        self.ready.emit()

    def _send(self, msg: dict) -> None:
        body = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)

    def _post(self, msg: dict, early: bool = False) -> None:
        if self.up or early:
            self._send(msg)
        else:
            self._queue.append(msg)

    def _request(self, method: str, params: dict, then=None, early: bool = False) -> int:
        rid = self._next
        self._next += 1
        if then:
            self._waiting[rid] = then
            if not early:                                 # (a helper that never answers doesn't keep Forge waiting for ever)
                QTimer.singleShot(LSP_WAIT_MS, self, lambda r=rid: self._expire(r))
        self._post({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}, early)
        return rid

    def notify(self, method: str, params: dict) -> None:
        self._post({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict, then) -> int:
        return self._request(method, params, then)

    def _read(self) -> None:
        self._buf += bytes(self.proc.readAllStandardOutput())
        while True:
            head_end = self._buf.find(b"\r\n\r\n")
            if head_end < 0:
                return
            m = re.search(rb"Content-Length:\s*(\d+)", self._buf[:head_end], re.I)
            if not m:
                self._buf = self._buf[head_end + 4:]
                continue
            size = int(m.group(1))
            if size > LSP_MAX:                                 # a helper sending more than any answer needs: it's stopped
                self._buf = b""
                self.proc.kill()
                return
            if len(self._buf) < head_end + 4 + size:
                return
            body, self._buf = self._buf[head_end + 4:head_end + 4 + size], self._buf[head_end + 4 + size:]
            try:
                msg = json.loads(body)
                if isinstance(msg, dict):
                    self._handle(msg)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                continue                                      # (one message the helper got wrong: the next is read)

    def _handle(self, msg: dict) -> None:
        if "id" in msg and ("result" in msg or "error" in msg) and "method" not in msg:
            then = self._waiting.pop(msg["id"], None)
            if then:
                then(msg.get("result"), msg.get("error"))
            return
        method = msg.get("method", "")
        if method == "textDocument/publishDiagnostics":
            p = msg.get("params", {})
            out = []
            for d in p.get("diagnostics", []) if isinstance(p, dict) and isinstance(p.get("diagnostics"), list) else []:
                if not isinstance(d, dict) or not isinstance(d.get("range", {}), dict):
                    continue
                r = d.get("range", {})
                out.append({"line": r.get("start", {}).get("line", 0), "col": r.get("start", {}).get("character", 0),
                            "endLine": r.get("end", {}).get("line", 0), "endCol": r.get("end", {}).get("character", 0),
                            "severity": d.get("severity", 1), "message": d.get("message", ""), "source": d.get("source", "")})
            self.diagnostics.emit(p.get("uri", ""), out)
        elif "id" in msg:                                     # a request from the server: answer politely
            result = None
            if method == "workspace/configuration":
                result = [SERVER_SETTINGS.get((it.get("section") or "").split(".")[0]) for it in msg.get("params", {}).get("items", [])]
            elif method == "workspace/workspaceFolders":
                result = [{"uri": self.root.as_uri(), "name": self.root.name}]
            elif method == "workspace/applyEdit":
                # Made only by Code's own check (inside the project, nothing changed on disk meanwhile, nothing written
                # without asking), and answered truthfully: anything less than all of it is "not applied".
                p = msg.get("params")
                edit = p.get("edit") if isinstance(p, dict) else None
                applied = False
                if isinstance(edit, dict) and self.on_edit is not None:
                    try:
                        applied = bool(self.on_edit(edit))
                    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError):
                        applied = False
                result = {"applied": True} if applied else {"applied": False, "failureReason": "Sunna Code didn't make this change: it reaches outside "
                                                            "the project, a file changed on disk, or it couldn't be made safely."}
            self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})

    def stop(self) -> None:
        self._planned = True                              # (stopped on purpose: not a crash to start again from)
        if self.alive and self.proc.state() != QProcess.NotRunning:
            if self.up:
                self._send({"jsonrpc": "2.0", "id": self._next, "method": "shutdown", "params": None})
                self._send({"jsonrpc": "2.0", "method": "exit", "params": None})
                self.proc.waitForFinished(800)
            if self.proc.state() != QProcess.NotRunning:
                self.proc.kill()
                self.proc.waitForFinished(500)


# ============================================================================================ one open file
class Doc:
    def __init__(self, path: str):
        self.path, self.text, self.saved = path, "", ""
        self.encoding, self.bom, self.crlf, self.mtime = "utf-8", False, False, 0.0
        self.read_only, self.why, self.lang, self.version = False, "", "Text", 1
        self.guard, self.guard_who, self.claiming = "", "", False      # Perforce / Git LFS: to check out or lock before it can be saved
        self.problems, self.marks, self.binary = [], {}, False
        self.wide = b""                                       # a UTF-16 file's byte-order mark
        self.head = None                                      # its text at the last commit (None: not committed, or not asked yet)
        self.stashed = None                                   # the unsaved text last put by in UNSAVED
        self.found = (None, [])                               # what differs from `head`, for the text it was worked out from
        self.qdoc = None                                      # the editor's own document, once it has one: `text` follows it
        self.astral = False                                   # characters past U+FFFF in it (Qt counts those as two)

    @property
    def dirty(self) -> bool:
        return self.text != self.saved

    @property
    def uri(self) -> str:
        return Path(self.path).as_uri()

    def load(self) -> None:
        p = Path(self.path)
        import stat as _stat
        if not _stat.S_ISREG(p.stat().st_mode):               # a pipe, a device, a socket: reading one can wait for ever, or never end
            self.binary, self.why, self.read_only = True, "This isn't an ordinary file, so Forge can't open it.", True
            return
        with open(p, "rb") as f:
            data = f.read(TEXT_LIMIT + 1)                     # (never more than this, whatever the file says its size is)
        if len(data) > TEXT_LIMIT:
            self.binary, self.why, self.read_only = True, "This file is too large to edit here (over 8 MB).", True
            return
        self.wide = data[:2] if data[:2] in (b"\xff\xfe", b"\xfe\xff") and len(data) % 2 == 0 else b""    # UTF-16, as Windows writes it
        if self.wide:
            try:
                text, self.encoding = data[2:].decode("utf-16-le" if self.wide == b"\xff\xfe" else "utf-16-be"), ("utf-16-le" if self.wide == b"\xff\xfe" else "utf-16-be")
            except UnicodeDecodeError:
                self.wide = b""
        if not self.wide and b"\0" in data[:8192]:
            self.binary, self.why, self.read_only = True, "This file isn't text, so Forge can't show it.", True
            return
        self.bom = data.startswith(b"\xef\xbb\xbf")
        if not self.wide:
            try:
                text = data[3 if self.bom else 0:].decode("utf-8")
                self.encoding = "utf-8"
            except UnicodeDecodeError:
                text, self.encoding = data.decode("latin-1"), "latin-1"
        pairs = text.count("\r\n")
        self.crlf = pairs > 0 and pairs >= text.count("\n") - pairs     # the file's own line endings: what most of its lines have
        alone = text.count("\r") - pairs                               # a bare carriage return: the editor shows it as a line end too
        self.mixed = (pairs > 0 and pairs != text.count("\n")) or alone > 0   # (some of each: left as they are until something is changed)
        self.text = self.saved = text.replace("\r\n", "\n").replace("\r", "\n") if (pairs or alone) else text
        # a line of tens of thousands of characters (a minified .json or .js) takes the editor seconds to lay out, and
        # as long again for each key typed in it: such a file is shown with its long lines cut, read-only, until asked
        self.longest = max((len(x) for x in self.text.split("\n")), default=0) if len(self.text) > LONG_LINE else 0
        self.cut = self.longest > LONG_LINE
        self.mtime = p.stat().st_mtime
        self.lang = language_of(self.path, text[:200])
        if not os.access(p, os.W_OK):
            self.read_only, self.why = True, "You don't have permission to change this file."

    def save(self, force: bool = False) -> str:
        target = Path(os.path.realpath(self.path))
        if not force and target.exists() and self.mtime and abs(target.stat().st_mtime - self.mtime) > 0.001:
            return "changed"
        if (self.text == self.saved and getattr(self, "mixed", False) and target.exists()
                and self.mtime and abs(target.stat().st_mtime - self.mtime) <= 0.001):
            return ""                                         # nothing was changed: its mixed line endings stay exactly as they were
        self.mixed = False
        text = self.text.replace("\n", "\r\n") if self.crlf else self.text
        try:
            data = (self.wide or (b"\xef\xbb\xbf" if self.bom else b"")) + text.encode(self.encoding)
        except UnicodeEncodeError:
            self.encoding, self.wide = "utf-8", b""
            data = text.encode("utf-8")
        try:
            import huginn_store
            huginn_store.write_bytes(target, data, mode=None, preserve_mode=True)
        except PermissionError:                               # a file you may change in a folder you may not: written in place
            self._in_place(target, data)
        self.saved = self.text
        try:
            self.mtime = target.stat().st_mtime
        except OSError:
            self.mtime = 0.0
        return ""

    def _in_place(self, target: Path, data: bytes) -> None:
        """Keep a byte-for-byte recovery copy before changing a file in place."""
        import huginn_store

        try:
            file = target.open("r+b", buffering=0)
        except FileNotFoundError as err:
            raise OSError("The file is gone and can't be created in this folder. Save to another location.") from err
        with file as f:
            before = os.fstat(f.fileno())
            old = f.read(TEXT_LIMIT + 1)
            if before.st_size > TEXT_LIMIT or len(old) > TEXT_LIMIT:
                raise OSError("A full backup could not be kept because the file is over 8 MB. Save to another location.")
            if len(old) != before.st_size:
                raise OSError("A full backup could not be kept because the file changed while it was read. Try saving again.")

            def write(contents):
                f.seek(0)
                if f.write(contents) != len(contents):
                    raise OSError("The file write was incomplete.")
                f.truncate()
                os.fsync(f.fileno())

            backup_dir = None
            keep_backup = False
            try:
                try:
                    UNSAVED.mkdir(mode=0o700, parents=True, exist_ok=True)
                    backup_dir = Path(tempfile.mkdtemp(prefix="save-", dir=UNSAVED))
                    backup = backup_dir / target.name
                    huginn_store.write_bytes(backup, old, mode=0o600)
                except OSError as err:
                    raise OSError(f"A full backup could not be kept. Save to another location. ({err})") from err
                if len(old) <= more.HISTORY_MAX:
                    more.history_keep(str(target), old.decode("utf-8", "replace"))
                current = target.stat()
                if (not os.path.samestat(before, current) or current.st_size != before.st_size
                        or current.st_mtime_ns != before.st_mtime_ns or current.st_ctime_ns != before.st_ctime_ns):
                    raise OSError("The file changed while its backup was saved. Review the changes on disk and try again.")

                keep_backup = True
                try:
                    write(data)
                except OSError as err:
                    try:
                        write(old)
                    except OSError as restore:
                        raise OSError(f"Couldn't restore the original file. Recovery copy: {backup} ({restore})") from err
                    raise OSError(f"The original file was restored. Recovery copy: {backup} ({err})") from err
                keep_backup = False
            finally:
                if backup_dir is not None and not keep_backup:
                    shutil.rmtree(backup_dir, ignore_errors=True)


LONG_LINE = 20_000                                          # characters: a line longer than this is shown cut (see Doc.load)
SHOWN_OF_LONG = 4_000                                       # …at this many


def cut_long(text: str) -> str:
    """The text as shown while its long lines are cut: each cut at SHOWN_OF_LONG characters, with how much more there is."""
    return "\n".join(x if len(x) <= LONG_LINE else f"{x[:SHOWN_OF_LONG]}  … {len(x) - SHOWN_OF_LONG:,} more characters on this line"
                     for x in text.split("\n"))


def indent_of(text: str) -> str:
    """The file's own indentation: a tab, or 2 or 4 (or 8) spaces."""
    counts = {}
    for line in text.split("\n", 2000)[:2000]:
        if line.startswith("\t"):
            counts["\t"] = counts.get("\t", 0) + 1
        else:
            m = re.match(r"^( +)\S", line)
            if m:
                n = len(m.group(1))
                for size in (2, 4, 8):
                    if n % size == 0:
                        counts[size] = counts.get(size, 0) + (1 if size == 4 else 0.9 if size == 2 else 0.5)
    if not counts:
        return "    "
    best = max(counts, key=counts.get)
    return "\t" if best == "\t" else " " * best


def git(root: Path, *args, timeout: int = 20, env=None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", **(env or {})))


def parse_status(out: str) -> tuple:
    """`git status --porcelain=v1 -b -z` -> (branch line, [{path, x, y, kind}])."""
    parts, branch, changes, i = out.split("\0"), "", [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if not entry:
            continue
        if entry.startswith("## "):
            branch = entry[3:]
            continue
        x, y, path = entry[0], entry[1], entry[3:]
        if x in "RC":
            i += 1                                            # the old name follows
        kind = "new" if (x, y) == ("?", "?") else "added" if x == "A" else "deleted" if "D" in (x, y) else "renamed" if x == "R" else "conflict" if "U" in (x, y) or (x, y) in (("A", "A"), ("D", "D")) else "changed"
        changes.append({"path": path, "x": x, "y": y, "kind": kind, "staged": x not in " ?", "unstaged": y != " "})
    return branch, changes


def parse_hunks(diff: str) -> dict:
    """`git diff -U0` -> {line (0-based): "add" | "mod" | "del"} for the gutter."""
    marks = {}
    for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        old_n = int(m.group(2)) if m.group(2) is not None else 1
        start, new_n = int(m.group(3)), int(m.group(4)) if m.group(4) is not None else 1
        if new_n == 0:
            marks[max(0, start - 1)] = "del"
        else:
            for k in range(new_n):
                marks[start - 1 + k] = "add" if old_n == 0 else "mod"
    return marks


def diff_rows(diff: str) -> list:
    """A unified diff as rows for the window: {text, kind: add/del/hunk/head/same, old, new}."""
    rows, old, new = [], 0, 0
    for line in diff.split("\n"):
        if line.startswith(("diff --git", "index ", "--- ", "+++ ", "new file", "deleted file", "similarity", "rename ")):
            continue
        m = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)", line)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            rows.append({"text": m.group(3).strip() or "…", "kind": "hunk", "old": "", "new": ""})
        elif line.startswith("+"):
            rows.append({"text": line[1:], "kind": "add", "old": "", "new": str(new)})
            new += 1
        elif line.startswith("-"):
            rows.append({"text": line[1:], "kind": "del", "old": str(old), "new": ""})
            old += 1
        elif line.startswith(" "):
            rows.append({"text": line[1:], "kind": "same", "old": str(old), "new": str(new)})
            old += 1
            new += 1
    return rows


# ------------------------------------------------------------------------------------------- who wrote what, and when
def ago(ts: float, now: float = None) -> str:
    d = max(0, (now or time.time()) - ts)
    for size, unit in ((31536000, "year"), (2592000, "month"), (604800, "week"), (86400, "day"), (3600, "hour"), (60, "minute")):
        if d >= size:
            n = int(d // size)
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    return "just now"


def parse_blame(porcelain: str) -> list:
    """`git blame --porcelain` -> one entry a line: {sha, author, time, summary}."""
    commits, lines, cur = {}, [], None
    for raw in porcelain.split("\n"):
        if not raw:
            continue
        if raw.startswith("\t"):
            if cur:
                lines.append(cur)
            continue
        parts = raw.split(" ")
        if len(parts[0]) == 40 and all(c in "0123456789abcdef" for c in parts[0]) and len(parts) >= 3:
            sha = parts[0]
            info = commits.setdefault(sha, {"sha": sha, "author": "", "time": 0, "summary": ""})
            cur = info
        elif cur is not None:
            key, _, val = raw.partition(" ")
            if key == "author":
                cur["author"] = val
            elif key == "author-time":
                cur["time"] = as_int(val)
            elif key == "summary":
                cur["summary"] = val
    return lines


def lane_graph(commits: list) -> list:
    """Lanes for a commit graph (newest first): each commit gets its lane and the lines to draw to the next row."""
    lanes = []
    out = []
    for c in commits:
        sha, parents = c["sha"], c.get("parents") or []
        if sha in lanes:
            lane = lanes.index(sha)
        else:
            lanes.append(sha)
            lane = len(lanes) - 1
        before = list(lanes)
        lanes[lane] = parents[0] if parents else None
        for p in parents[1:]:
            if p not in lanes:
                lanes.append(p)
        # two lanes waiting for the same commit join
        seen = {}
        for k, x in enumerate(lanes):
            if x is None:
                continue
            if x in seen:
                lanes[k] = None
            else:
                seen[x] = k
        while lanes and lanes[-1] is None:
            lanes.pop()
        down = []                                              # from this row's lanes to the next row's
        for k, x in enumerate(before):
            if x is None:
                continue
            if k == lane:
                for p in parents:
                    if p in lanes:
                        down.append([k, lanes.index(p)])
            elif x in lanes:
                down.append([k, lanes.index(x)])
        out.append(dict(c, lane=lane, width=max(len(before), len(lanes), 1), down=down))
    return out


def parse_log(out: str) -> list:
    commits = []
    for line in out.split("\n"):
        f = line.split("\x1f")
        if len(f) >= 7:
            commits.append({"sha": f[0], "short": f[1], "author": f[2], "time": as_int(f[3]), "subject": f[4], "parents": f[5].split(), "refs": f[6].strip()})
    return commits


def show_rows(text: str) -> list:
    """`git show` of a commit: a heading row for each file, then its changes."""
    rows = []
    for chunk in re.split(r"^(?=diff --git )", text, flags=re.M):
        m = re.match(r"diff --git a/(.+?) b/(.+)", chunk)
        if not m:
            continue
        rows.append({"text": m.group(2), "kind": "file", "old": "", "new": ""})
        rows += diff_rows(chunk)
    return rows


# ------------------------------------------------------------------------------------------- tests
def test_frameworks(root: Path) -> list:
    """Every kind of test the project has that can be run here, in the order they're shown."""
    if root is None:
        return []
    kinds = []
    if (root / "project.godot").is_file() and hb.godot_command(root):
        if (root / "addons/gut/gut_cmdln.gd").is_file():
            kinds.append("gut")
        if (root / "addons/gdUnit4/bin/GdUnitCmdTool.gd").is_file():
            kinds.append("gdunit")
    if shutil.which("dotnet") and ct.dotnet_projects(root):
        kinds.append("dotnet")
    if (root / "Cargo.toml").exists() and shutil.which("cargo"):
        kinds.append("cargo")
    if (root / "go.mod").exists() and shutil.which("go"):
        kinds.append("go")
    py_tests = any(root.glob("test_*.py")) or any(root.glob("tests/**/test_*.py")) or any(root.glob("**/*_test.py"))
    if py_tests or (root / "pytest.ini").exists() or "[tool.pytest" in _read(root / "pyproject.toml"):
        kinds.append("pytest")
    if shutil.which("ctest") and ct.uses_ctest(root):
        kinds.append("ctest")
    if (root / hbud.FILE).is_file() and (root / "project.godot").is_file() and hb.godot_command(root):
        kinds.append("budgets")
    return kinds


def budget_results(text: str) -> dict:
    """huginn_budgets.py's results file → {id: a test result, with the numbers the Tests panel draws}."""
    try:
        rows = json.loads(text or "[]")
    except ValueError:
        return {}
    out = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("id"):
            out[r["id"]] = {"status": r.get("status", "failed"), "message": r.get("message", ""), "seconds": r.get("seconds", 0), "detail": r.get("detail", ""),
                            "graph": r.get("graph", []), "budgetMs": r.get("budgetMs", 0), "culprits": [
                                dict(c, rel=c["file"][6:] if str(c.get("file", "")).startswith("res://") else "") for c in r.get("culprits", [])]}
    return out


def test_framework(root: Path) -> str:
    kinds = test_frameworks(root)
    return kinds[0] if kinds else ""


def test_wants(root: Path) -> list:
    """Tests the project has that can't be run yet, and what they need."""
    if root is None:
        return []
    out = []
    godot = (root / "project.godot").is_file() and bool(hb.godot_command(root))
    for addon, name in (("addons/gut/gut_cmdln.gd", "GUT"), ("addons/gdUnit4/bin/GdUnitCmdTool.gd", "gdUnit4")):
        if (root / addon).is_file() and not godot:
            out.append(f"{name} tests need Godot: add it under Build.")
    if not shutil.which("dotnet") and (any(root.glob("*.sln")) or any(root.glob("*.csproj")) or any(root.glob("*/*.csproj"))) and ct.dotnet_projects(root):
        out.append("C# tests need .NET: Languages › C# adds it.")
    return out


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def test_line(root: Path, file: str, name: str) -> int:
    base = name.split("[")[0].split("::")[-1]
    text = _read(root / file)
    m = re.search(rf"^[ \t]*(?:async[ \t]+)?(?:def|fn|func)[ \t]+{re.escape(base)}\b", text, re.M)
    return text[:m.start()].count("\n") if m else 0


def parse_pytest_collect(out: str, root: Path) -> list:
    tests = []
    for line in out.splitlines():
        line = line.strip()
        if "::" not in line or line.startswith(("=", "<")) or " " in line.split("::")[0]:
            continue
        file = line.split("::")[0]
        name = line.split("::", 1)[1]
        tests.append({"id": line, "name": name.replace("::", " › "), "file": file, "line": test_line(root, file, name), "group": file})
    return tests


def parse_junit(xml: str) -> dict:
    """pytest's JUnit XML -> {test id: {status, message, seconds}}."""
    import xml.etree.ElementTree as ET
    out = {}
    try:
        tree = ET.fromstring(xml)
    except ET.ParseError:
        return out
    for case in tree.iter("testcase"):
        cls, name = case.get("classname", ""), case.get("name", "")
        status, msg = "passed", ""
        for child in case:
            if child.tag in ("failure", "error"):
                status, msg = "failed", (child.get("message") or "") + "\n" + (child.text or "")
            elif child.tag == "skipped":
                status, msg = "skipped", child.get("message") or ""
        out[(cls, name)] = {"status": status, "message": msg.strip()[:4000], "seconds": as_float(case.get("time"))}
    return out


def junit_for(results: dict, test_id: str) -> dict:
    """Find a pytest id (path/to/test_x.py::Class::test_y) among JUnit results keyed (classname, name)."""
    file, _, rest = test_id.partition("::")
    mod = file[:-3].replace("/", ".") if file.endswith(".py") else file
    parts = rest.split("::")
    name = parts[-1]
    cls = ".".join([mod] + parts[:-1])
    return results.get((cls, name)) or next((v for (c, n), v in results.items() if n == name and c.endswith(".".join(parts[:-1]) if parts[:-1] else mod.split(".")[-1])), None)


def parse_cargo(out: str) -> dict:
    res = {}
    for m in re.finditer(r"^test (\S+) \.\.\. (ok|FAILED|ignored)", out, re.M):
        res[m.group(1)] = {"status": {"ok": "passed", "FAILED": "failed", "ignored": "skipped"}[m.group(2)], "message": "", "seconds": 0.0}
    for m in re.finditer(r"^---- (\S+) stdout ----\n(.*?)(?=^---- |\Z|^failures:)", out, re.M | re.S):
        if m.group(1) in res:
            res[m.group(1)]["message"] = m.group(2).strip()[:4000]
    return res


def parse_go(out: str) -> dict:
    res = {}
    last = {}
    for line in out.splitlines():
        m = re.match(r"\s*--- (PASS|FAIL|SKIP): (\S+) \(([\d.]+)s\)", line)
        if m:
            res[m.group(2)] = {"status": {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}[m.group(1)], "message": "\n".join(last.get(m.group(2), []))[:4000], "seconds": float(m.group(3))}
            continue
        m = re.match(r"=== RUN\s+(\S+)", line)
        if m:
            cur = m.group(1)
            last[cur] = []
        elif last:
            last[list(last)[-1]].append(line.strip())
    return res


def make_new(folder: Path, first: str, text: str = "", pattern: str = "{stem}-{n}{ext}") -> Path:
    """A new file that wasn't there: made with O_EXCL, so a file that appears meanwhile is never written over; the
    next free name (stem-2.ext …) if it's taken."""
    stem, ext = (first, "") if "." not in first else (first.rsplit(".", 1)[0], "." + first.rsplit(".", 1)[1])
    for n in range(1, 1000):
        path = folder / (first if n == 1 else pattern.format(stem=stem, n=n, ext=ext))
        try:
            with open(path, "x", encoding="utf-8") as f:
                f.write(text)
            return path
        except FileExistsError:
            continue
    raise FileExistsError(f"no free name for {first}")


def as_float(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def as_int(v, default: int = 0) -> int:
    """A number git printed, or the default when what came isn't one (a damaged repository, a stand-in git)."""
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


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


def run_command(root: Path, doc_path: str, lang: str, *, tsx: str = "tsx") -> str:
    """What Run does: the project's own way if it has one, otherwise run the file in front."""
    if root:
        try:
            own = (root / ".huginn-run").read_text(encoding="utf-8", errors="replace").strip() if (root / ".huginn-run").is_file() else ""
        except OSError:
            own = ""
        if own:
            return own
        if (root / "project.godot").is_file() and hb.godot_command(root):
            return f"{hb.godot_command(root)} --path ."
        if hb.uproject_of(root) and hb.unreal_root(hb.uproject_of(root)):
            return f"{shlex.quote(hb.unreal_root(hb.uproject_of(root)) + '/Engine/Binaries/Linux/UnrealEditor')} {shlex.quote(str(hb.uproject_of(root)))}"
        if (root / "Cargo.toml").is_file():
            return "cargo run"
        if (root / "go.mod").is_file():
            return "go run ."
        pkg = root / "package.json"
        if pkg.is_file():
            try:
                scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
            except (OSError, ValueError):
                scripts = {}
            for name in ("dev", "start"):
                if name in scripts:
                    return f"npm run {name}"
        if (root / "CMakeLists.txt").is_file():
            return "cmake -S . -B build && cmake --build build"
        if (root / "Makefile").is_file() or (root / "makefile").is_file():
            return "make"
        if (root / "manage.py").is_file():
            return "python3 manage.py runserver"
    if doc_path and lang in RUNNERS:
        out = built_program(doc_path) if "{out}" in RUNNERS[lang] else ""
        return RUNNERS[lang].format(f=shlex.quote(doc_path), out=shlex.quote(out), tsx=shlex.quote(tsx))
    return ""


def list_files(root: Path) -> list:
    """Every file in the project, relative paths: Git's own list (which honours .gitignore) when it's a repository."""
    if (root / ".git").exists() and shutil.which("git"):
        try:
            out = git(root, "ls-files", "-co", "--exclude-standard", "-z", timeout=20)
            if out.returncode == 0:                         # a file in conflict is listed once for each side: once is enough
                return list(dict.fromkeys(p for p in out.stdout.split("\0") if p))[:LIST_LIMIT]
        except (OSError, subprocess.SubprocessError):
            pass
    found = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in HEAVY)
        rel = os.path.relpath(dirpath, root)
        for f in sorted(files):
            found.append(f if rel == "." else f"{rel}/{f}")
            if len(found) >= LIST_LIMIT:
                return found
    return found


def _braces(p: str) -> list:
    """*.{gd,tscn} as *.gd and *.tscn (one level of braces, as people write them)."""
    m = re.search(r"\{([^{}]*)\}", p)
    if not m:
        return [p]
    return [x for alt in m.group(1).split(",") for x in _braces(p[:m.start()] + alt + p[m.end():])]


def scope_globs(text: str) -> list:
    """Search's "files to include" or "to exclude", as VS Code reads them: comma-separated patterns; a bare name
    (levels, *.gd) matches anywhere, ./levels only at the top; a name without a dot or a wildcard is a folder (all of
    it); {a,b} for either."""
    parts, depth, cur = [], 0, ""
    for ch in text or "":                                  # (commas inside braces don't separate)
        depth += ch == "{"
        depth -= ch == "}"
        if ch == "," and depth <= 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    out = []
    for raw in parts:
        for p in _braces(raw.strip().replace("\\", "/")):
            p = p.strip()
            if not p:
                continue
            rooted = p.startswith(("./", "/"))
            p = p[2:] if p.startswith("./") else p.lstrip("/")
            if not p:
                continue
            if p.endswith("/"):
                p += "**"
            elif not any(c in p for c in "*?[") and "." not in p.rsplit("/", 1)[-1]:
                p += "/**"
            if not rooted and not p.startswith("**/"):
                p = "**/" + p
            out.append(p)
    return out[:40]


def in_scope(rel: str, include: list, exclude: list) -> bool:
    return (not include or vsc.is_excluded(rel, include)) and not (exclude and vsc.is_excluded(rel, exclude))


def search_text(text: str, rel: str, pattern, word: bool, cap: int = 2000) -> list:
    """The matches of a compiled pattern in one file's text, as search results."""
    hits = []
    for n, line in enumerate(text.split("\n")):
        for m in pattern.finditer(line):
            if m.end() == m.start():
                continue
            if word and ((m.start() > 0 and (line[m.start() - 1].isalnum() or line[m.start() - 1] == "_")) or (m.end() < len(line) and (line[m.end()].isalnum() or line[m.end()] == "_"))):
                continue
            hits.append({"path": rel, "line": n, "col": m.start(), "length": m.end() - m.start(), "text": line[:400]})
            if len(hits) >= cap:
                return hits
    return hits


def same_case(found: str, new: str) -> str:
    """Preserve Case: the replacement written as the match was (ENEMY → BOSS, Enemy → Boss, enemy → boss)."""
    letters = [c for c in found if c.isalpha()]
    if not letters or not new:
        return new
    if all(c.isupper() for c in letters) and len(letters) > 1:
        return new.upper()
    if all(c.islower() for c in letters):
        return new.lower()
    if letters[0].isupper() and all(c.islower() for c in letters[1:]):
        return new[:1].upper() + new[1:]
    return new


def search_files(root: Path, query: str, case: bool, regex: bool, word: bool, cap: int = 2000, include: list = (), exclude: list = ()) -> list:
    """Every line in the project matching `query`: [{path, line, col, length, text}]. Uses ripgrep when it's there.
    `include` and `exclude`: glob patterns (scope_globs) the files must and mustn't match."""
    if not query:
        return []
    hits = []
    if shutil.which("rg"):
        args = ["rg", "--json", "--max-columns", "400", "--max-columns-preview", "--max-filesize", "4M"]
        args += ["-s" if case else "-i"]
        if not regex:
            args.append("-F")
        if word:
            args.append("-w")
        for g in include:
            args += ["-g", g]
        for g in exclude:
            args += ["-g", "!" + g]
        args += ["-g", "!.git", "--", query, "."]
        proc = None
        try:
            proc = subprocess.Popen(args, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
            for raw in proc.stdout:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if msg.get("type") != "match":
                    continue
                data = msg["data"]
                text = data["lines"].get("text", "").rstrip("\n")
                rel = data["path"]["text"].removeprefix("./")
                if (include or exclude) and not in_scope(rel, list(include), list(exclude)):
                    continue                                  # (ripgrep's globs and VS Code's differ at the edges: VS Code's decide)
                for sub in data.get("submatches", [])[:20]:
                    col = len(data["lines"].get("text", "").encode("utf-8")[:sub["start"]].decode("utf-8", "ignore"))
                    length = len(sub["match"].get("text", ""))
                    hits.append({"path": rel, "line": data["line_number"] - 1, "col": col, "length": length, "text": text})
                if len(hits) >= cap:
                    break
            return hits[:cap]
        except (OSError, subprocess.SubprocessError, KeyError, TypeError):
            hits = []
        finally:                                              # (rg never left running, whatever happened)
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.SubprocessError:
                    pass
                if proc.stdout:
                    proc.stdout.close()
    flags = 0 if case else re.I
    try:
        pattern = re.compile(query if regex else re.escape(query), flags)
    except re.error:
        return []
    for rel in list_files(root):
        if (include or exclude) and not in_scope(rel, list(include), list(exclude)):
            continue
        p = root / rel
        try:
            if p.stat().st_size > 4 * 1024 * 1024:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        hits += search_text(data.decode("utf-8", "replace"), rel, pattern, word, cap - len(hits))
        if len(hits) >= cap:
            return hits[:cap]
    return hits


# -------------------------------------------------------------------------------- replacing in a file that isn't open
CHANGED_SINCE = "It changed on disk after it was searched. Search again to see it as it is now."


class LeftAlone(Exception):
    """Why a file was deliberately not touched, in words for the person."""


def file_stamp(st: os.stat_result) -> tuple:
    return st.st_mtime_ns, st.st_ctime_ns, st.st_size


def replace_in_file(path: str, stamp: tuple, edits_of, write: bool) -> int:
    """Make `edits_of(text)` ([[start, end, text]]) in a file, whole or not at all, and return how many. Every byte outside
    the edits stays as it was: the encoding, the byte-order mark and each line's own ending. Raises LeftAlone when it
    shouldn't be touched (it isn't as `stamp` says any more, say) and OSError when it couldn't be saved. `write` False: only
    look, with the same checks. `path` has no links in it (Path.resolve), so one put there since shows as a change."""
    def same() -> None:
        try:
            now = os.lstat(path)
        except FileNotFoundError as err:
            raise LeftAlone("It isn't there any more.") from err
        if file_stamp(now) != stamp:
            raise LeftAlone(CHANGED_SINCE)
    same()
    if os.lstat(path).st_nlink > 1:
        raise LeftAlone("It's a hard link: the same file under another name too. Open it to change it.")
    d = Doc(path)
    d.load()
    if d.binary or d.read_only:
        raise LeftAlone(d.why)
    data = Path(path).read_bytes()
    mark = d.wide or (b"\xef\xbb\xbf" if d.bom else b"")
    try:
        raw = data[len(mark):].decode(d.encoding)
    except UnicodeDecodeError as err:                         # (not what was read a moment ago)
        raise LeftAlone(CHANGED_SINCE) from err
    same()
    edits = edits_of(d.text)
    if not edits:
        raise LeftAlone("There's nothing to replace in it.")
    ends = [m.start() - k for k, m in enumerate(re.finditer("\r\n", raw))]     # where d.text has one letter for the file's two
    out, at = [], 0
    for a, b, t in edits:
        out += [raw[at:a + bisect.bisect_left(ends, a)], t.replace("\n", "\r\n") if d.crlf else t]
        at = b + bisect.bisect_left(ends, b)
    try:
        data = mark + "".join(out + [raw[at:]]).encode(d.encoding)
    except UnicodeEncodeError as err:
        raise LeftAlone(f"The new text has letters this file's encoding ({d.encoding}) can't hold.") from err
    if write:
        if not more.history_kept(path, d.text):
            raise LeftAlone("What it holds now couldn't be kept in its earlier versions first (it's over 2 MB, or there's no room).")
        same()
        huginn_store.write_bytes(path, data, mode=None, preserve_mode=True)
    return len(edits)


# ============================================================================================ the app
VCS_EMPTY = {"lfs": {}, "locks": {}, "lockWhy": "", "p4": None, "p4files": [], "p4changes": [], "p4why": "", "busy": ""}


class Code(QObject):
    changed = Signal()            # tabs, status, problems, git
    treeChanged = Signal()
    textLoaded = Signal(int)      # the editor for tab n must take the file's text again
    jump = Signal(int, int, int)  # tab, line, column: move the cursor there
    completions = Signal(int, "QVariantList")   # tab, items
    completionInfo = Signal(int, str, str, str)  # tab, a suggestion's key, what it is (detail), its documentation
    highlighted = Signal(int, int, "QVariantList")  # tab, the asking's number, [[offset, length]…]: each use of the name at the cursor
    hoverText = Signal(int, str)
    searchDone = Signal()
    replaceChanged = Signal()     # how far a Replace All in the project is
    replaceReady = Signal("QVariantMap")          # what it would do, for the window to ask first
    replaceDone = Signal("QVariantMap")           # what it did: {title, text, rows: [{group, name, note}]}
    said = Signal(str, bool)
    shown = Signal()
    _back = Signal(object)
    signature = Signal(int, str, int, int, str)   # tab, the call's label, the argument being typed (from, to), its notes
    fixesFound = Signal(int, "QVariantList")      # tab, [{title}]
    _vcs_done = Signal(object)                    # (root, what Git LFS or Perforce says), from a worker thread
    vcsChanged = Signal()                         # what Git LFS / Perforce says (and with every `changed`): the window's tabs aren't stirred by it

    def __init__(self, demo: bool = False, target: str = "", shell_class=None, settings=None, trash=None):
        super().__init__()
        self._back.connect(lambda fn: fn())
        self._lang_done.connect(self._language_added)
        self._tools_done.connect(self._tools_added)
        self._demo, self._shell_class, self._settings, self._trash = demo, shell_class, settings, trash
        self._root, self._docs, self._at = None, [], -1
        self._open_dirs, self._tree, self._files_cache = set(), [], None
        self._recent, self._size, self._wrap = [], 14, False
        self._user, self._proj, self._hide, self._launch_list, self._theme = {}, {}, [], [], {}
        self._places, self._closed = {}, []                      # where the cursor was in each file; the tabs closed, latest last
        self._results, self._searching, self._query = [], False, ""
        self._searched = {}                                      # {a file the search found: its stamp then, or None if it was changing}
        self._asked = ()
        self._rep = {"phase": "", "done": 0, "total": 0, "name": ""}      # Replace All: "looking", then (once agreed to) "working"
        self._rep_plan, self._rep_thread, self._rep_stop, self._rep_told = None, None, threading.Event(), None
        self._branch, self._changes, self._git = "", [], False
        self._servers, self._server_note = {}, {}
        self._lsp_trust_wait = None
        self._terms, self._term_at, self._busy = [], 0, ""    # the terminals below (tabs), and which is in front
        self._results_title = ""
        self._remote_poll = QTimer(self, interval=1000)
        self._remote_poll.timeout.connect(self._remote_check)
        self._box, self._box_cfg, self._box_tries, self._home_there = None, None, 0, {}
        self._roots, self._shut_roots, self._space_file = [], set(), ""      # a workspace's folders (the first is where it is remembered), the ones folded shut, its .code-workspace file
        self._kernels = {}                                           # {a notebook's path: the Python running its cells}
        self._nb_later = QTimer(self, interval=400, singleShot=True)
        self._nb_later.timeout.connect(self._nb_flush_all)
        self._nb_tell = QTimer(self, interval=60, singleShot=True)   # (a cell printing fast doesn't redraw the window per line)
        self._nb_tell.timeout.connect(self._nb_told)
        self._nb_dirty_tabs = set()
        self._box_poll = QTimer(self, interval=1500)
        self._box_poll.timeout.connect(self._box_check)
        self._auto_save = QTimer(self, interval=1000, singleShot=True)
        self._auto_save.timeout.connect(lambda: self.autoSave("delay"))
        self._game = hgame.GameSide(self, self)               # the game Forge runs (Godot 4): stutters, errors, live changes
        self._game.said.connect(self.said)
        self._bugs = hgame.BugReports(self, self)             # Documents › Bug Reports, beside the code
        self._shader = hsp.ShaderPreview(self, self)          # a Godot shader drawn beside its code
        self._scenes = hgame.SceneSide(self, self)            # Godot's scenes: changes in words, merges, paths
        self._decks = hdeck.DeckSide(self, self)              # Steam Decks on the network that games are sent to
        self._decks.said.connect(self.said)
        self._studio = hstudio.StudioSetup(self, self)        # a studio's first day: engine, Git, project, Deck, frame budget
        self._studio.said.connect(self.said)
        self._decks.changed.connect(self._studio.changed)
        self.testsChanged.connect(self._studio.changed)
        if not self._demo:
            self._studio.refresh()
        self._look_tick = QTimer(self, interval=1500, singleShot=True)
        self._look_tick.timeout.connect(self._scenes.look)
        self._build = hb.Builder(self, save_all=lambda: self._save_first(), trust=lambda what, cmd, retry: self._trusted(what, cmd, retry), env_path=EXTRA_BIN, known=lambda: self._vs_vars(), remote=lambda: self._place(),
                                 decorate=lambda command: self._game.decorate(command))
        self._build.goTo.connect(lambda path, line, col: self.openFile(path, True, line, col))
        self._build.said.connect(self.said.emit)
        self._build.finished.connect(self._built)
        self._build.wantsTools.connect(self._tools_wanted)
        self._dbg = hd.Debugger(self)
        self._dbg.hovered.connect(self._hovered)
        self._project = hca.ProjectAI(self)                      # Huginn AI across the project (the AI panel)
        self._vcs = dict(VCS_EMPTY)                                 # Git LFS and its locks, or Perforce: what's known of the project
        self._vcs_seq, self._vcs_shown, self._locks_shown = 0, 0, 0  # each asking numbered: an older answer never covers a newer one
        self._vcs_done.connect(self._vcs_after)
        self.changed.connect(self._tabs_stale)              # (and after: for anything that announces it without _changed)
        self.changed.connect(self.vcsChanged)
        self._dbg.landed.connect(self._landed)
        self._dbg.said.connect(self.said.emit)
        self._dbg.changed.connect(self._dbg_changed)
        self._watch = QFileSystemWatcher(self)
        self._watch.directoryChanged.connect(lambda _p: self._soon.start())
        self._watch.fileChanged.connect(lambda _p: self._soon.start())         # an open file changed on disk
        self._soon = QTimer(self, singleShot=True, interval=400)
        self._soon.timeout.connect(self._refresh)
        self._far_done.connect(self._far_back)
        self.textLoaded.connect(self._out_of_step)                # (before the window hears it and takes the text)
        self._lint = QTimer(self, singleShot=True, interval=500)
        self._lint.timeout.connect(self._push_changes)
        self._live = QTimer(self, singleShot=True, interval=600)      # the gutter's change marks follow your typing
        self._live.timeout.connect(self._live_marks)
        self._stash = QTimer(self, singleShot=True, interval=2000)    # and unsaved work is put by, a moment after each change
        self._stash.timeout.connect(self._stash_now)
        self._brought = []
        self._tell = QTimer(self, singleShot=True, interval=1500)
        self._tell.timeout.connect(self._tell_brought)
        from PySide6.QtCore import QCoreApplication
        if QCoreApplication.instance():
            QCoreApplication.instance().aboutToQuit.connect(self._nb_quit)
            QCoreApplication.instance().aboutToQuit.connect(self._stash_now)
            QCoreApplication.instance().aboutToQuit.connect(self._keep)        # (where the cursor was in each file goes with it)
        self._load_state()
        if demo:
            self._demo_fill()
        elif target:
            t = Path(target).expanduser()
            if t.is_dir():
                self.openFolder(str(t))
            elif t.exists():
                self._restore_last(keep_docs=False)
                self.openFile(str(t))
        else:
            self._restore_last()
        self._bring_back()
        told = self._state.pop("replaced", None)                 # a Replace All that Forge closing stopped: what it did
        if isinstance(told, dict) and not self._demo:
            QTimer.singleShot(1500, self, lambda: self.replaceDone.emit(told))

    # ---------------------------------------------------------------- remembering
    def _load_state(self) -> None:
        try:
            data = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self._state = data if isinstance(data, dict) else {}
        self._recent = [r for r in self._state.get("recent", []) if isinstance(r, str)][:10]
        self._user = vsc.load_user()
        if not vsc.SETTINGS_FILE.exists():                         # what Code kept in its state before it had settings
            old = {"editor.formatOnSave": "formatOnSave", "files.trimTrailingWhitespace": "trimOnSave", "files.insertFinalNewline": "trimOnSave",
                   "editor.guides.indentation": "guides", "editor.occurrencesHighlight": "occurrences", "editor.minimap.enabled": "minimap", "editor.fontSize": "size"}
            self._user.update({k: self._state[v] for k, v in old.items() if v in self._state and vsc.clean(k, self._state[v]) is not None})
            if "wrap" in self._state:
                self._user["editor.wordWrap"] = "on" if self._state["wrap"] else "off"
        self._theme = self._state.get("theme") if isinstance(self._state.get("theme"), dict) else {}
        self._extension_recovery = ""
        if not self._demo:
            try:
                hx.recover()
            except OSError as err:
                self._extension_recovery = f"Couldn't recover an interrupted extension update. {err}"
        self._apply_settings()
        problem = self._extension_problem
        if problem and not self._demo:
            QTimer.singleShot(0, lambda: self.said.emit(problem, True))

    # ---------------------------------------------------------------- settings (VS Code's names; the project's lie over the user's)
    def setting(self, key: str, d=None):
        return vsc.value(key, self._user, self._proj, vsc.vs_ids_for(d.lang, LANGS) if d is not None and d.lang else ())

    def _apply_settings(self) -> None:
        """What a few settings are also kept as, for the window's own properties."""
        self._cfg_gen = getattr(self, "_cfg_gen", 0) + 1         # (each file's rules are worked out again when next asked)
        self._size = self.setting("editor.fontSize")
        self._wrap = self.setting("editor.wordWrap") == "on"
        self._minimap = bool(self.setting("editor.minimap.enabled"))
        self._hide = [k for k, v in self.setting("files.exclude").items() if v] + [p for p in vsc.excluded(self._proj) if p not in self.setting("files.exclude")]
        if self.setting("huginn.editor.grammars"):
            self._grammars()                                  # (the languages they bring, before files are told apart by them)
        ASSOCIATIONS[:] = vsc.associations(dict(self._user, **self._proj), LANGS) + list(self._ext_data()["types"])      # (your own come first)

    def _set_user(self, key: str, value) -> None:
        value = vsc.clean(key, value)
        if value is None:
            return
        if value == vsc.DEFAULTS.get(key):
            self._user.pop(key, None)                               # (the file holds only what differs from the defaults)
        else:
            self._user[key] = value
        if not self._demo:
            vsc.save_user(self._user)
        self._apply_settings()

    @Slot(str, "QVariant")
    def setSetting(self, key: str, value) -> None:
        """Change one of Code's own settings (the Settings page, and the commands that toggle one)."""
        if hasattr(value, "toVariant"):
            value = value.toVariant()
        if key not in vsc.KINDS:
            return
        if vsc.KINDS[key] == "numbers" and isinstance(value, str):
            value = [int(n) for n in re.findall(r"\d+", value)]
        if vsc.KINDS[key] == "globs" and isinstance(value, str):
            value = {line.strip(): True for line in value.splitlines() if line.strip()}
        if vsc.KINDS[key] == "int" and isinstance(value, str) and value.strip().lstrip("-").isdigit():
            value = int(value)
        self._set_user(key, value)
        self._files_cache = None
        if key == "files.exclude":
            self._soon.start()
        if key == "huginn.keymap":
            self.keysChanged.emit()
        self._changed()

    @Slot(str)
    def resetSetting(self, key: str) -> None:
        if key in vsc.DEFAULTS:
            self.setSetting(key, vsc.DEFAULTS[key])

    def _get_settings(self) -> list:
        rows = []
        for key, group, kind, default, title, about, choices in vsc.SCHEMA:
            now = vsc.value(key, self._user, self._proj)
            shown = ", ".join(str(n) for n in now) if kind == "numbers" else "\n".join(k for k, v in now.items() if v) if kind == "globs" else now
            rows.append({"key": key, "group": group, "kind": kind, "title": title, "about": about, "value": shown, "choices": list(choices) if kind == "choice" else [],
                         "choiceLabels": vsc.CHOICE_LABELS.get(key, {}),
                         "low": choices[0] if kind == "int" else 0, "high": choices[1] if kind == "int" else 0, "where": vsc.where_set(key, self._user, self._proj),
                         "changed": key in self._user})
        return rows
    settingsList = Property("QVariantList", _get_settings, notify=changed)

    # ---------------------------------------------------------------- a VS Code colour theme, and what VS Code kept in the home
    theme = Property("QVariantMap", lambda self: self._theme or {}, notify=changed)

    @Slot(str, result=str)
    def importTheme(self, path: str) -> str:
        """Use a VS Code colour theme file (.json). Returns "" when it's in use, else why not."""
        path = path.replace("file://", "").strip()
        data = vsc.load_jsonc(path)
        if data is None:
            return "That file isn't there, or isn't a theme Code can read (a VS Code colour theme is a .json file)."
        got = vsc.theme(data, Path(path).stem)
        if not got:
            return "That file has no editor colours in it, so it isn't a colour theme."
        self._theme = got
        self._set_user("workbench.colorTheme", got["name"])
        self._keep()
        self._changed()
        return ""

    @Slot()
    def clearTheme(self) -> None:
        self._theme = {}
        self._set_user("workbench.colorTheme", "")
        self._keep()
        self._changed()

    # ---------------------------------------------------------------- extensions (huginn_extensions.py says what they can be)
    def _ext_data(self) -> dict:
        if getattr(self, "_ext", None) is None:
            errors = []
            self._ext = hx.gather(LANGS, errors=errors)
            self._extension_problem = "\n".join(filter(None, [self._extension_recovery, *errors]))
        return self._ext

    def _ext_changed(self) -> None:
        self._ext = None
        self._tm = None                                       # (their grammars too)
        self._apply_settings()
        self._read_project()
        self.keysChanged.emit()
        self._changed()

    # ---------------------------------------------------------------- colouring with VS Code's grammars (huginn_textmate.py)
    def _grammars(self):
        """The grammars there are: VS Code's own (that come with Forge), then those of the extensions switched on (a
        later one wins). Their languages Forge didn't know are added to LANGS."""
        if getattr(self, "_tm", None) is None:
            reg = tmg.Registry(read_json=lambda p: vsc.load_jsonc(p) or {})
            for row in hx.installed():
                if row["on"] and isinstance(row.get("manifest"), dict):
                    reg.add_extension(Path(row["folder"]), row["manifest"])
            grammar_languages(reg)
            self._tm = reg
            self._tm_gen = getattr(self, "_tm_gen", 0) + 1
        return self._tm

    def _tm_scope(self, lang: str, path: str = "", head: str = "") -> str:
        """The grammar to colour a file with ("" for Forge's own colouring): the one VS Code would pick for the
        file's name when that's the language it's open as (.tsx as TypeScript React), else the language's own."""
        if not self.setting("huginn.editor.grammars") or tmg.regex is None:
            return ""
        reg = self._grammars()
        lid = reg.language_for(path, head.split("\n", 1)[0]) if path and not path.startswith("untitled:") else ""
        if lid and (lang in ("Text", "") or vsc.language_name(lid, LANGS) == lang or (LANGS.get(lang) or ("",) * 5)[4] == lid):
            scope = reg.scope_for(lid)
            if scope:
                return scope
        info = LANGS.get(lang)
        for vid in ([info[4]] if info and len(info) > 4 and info[4] else []) + vsc.vs_ids_for(lang, LANGS):
            scope = reg.scope_for(vid)
            if scope:
                return scope
        return ""

    def _tm_rules(self):
        """A VS Code theme's own token rules, when one is in use (None: Forge's colours, by kind)."""
        t = self._theme or {}
        return t.get("rules") if t.get("name") and t.get("rules") else None

    extensions = Property("QVariantList", lambda self: [{k: v for k, v in row.items() if k != "manifest"} for row in hx.installed()], notify=changed)
    extensionProblem = Property(str, lambda self: self._extension_problem, notify=changed)
    extensionThemes = Property("QVariantList", lambda self: list(self._ext_data()["themes"]), notify=changed)
    extensionCommands = Property("QVariantList", lambda self: list(self._ext_data()["commands"]), notify=changed)
    extensionsFound = Signal("QVariantList", str)            # what the registry answered, or why it didn't
    extensionInstalled = Signal()

    @staticmethod
    def _installed_extension_message(row: dict) -> str:
        return f"Installed “{row['name']}”: {row['takes']}." + (f" Left out: {row['leaves']}." if row["leaves"] else "")

    @Slot(str, result=str)
    def installExtension(self, path: str) -> str:
        """Install a .vsix file (or an extension's folder). Returns what happened, in words; "" for nothing typed."""
        if not path.strip():
            return ""
        try:
            row = hx.install(path)
        except (ValueError, OSError) as err:
            return str(err)
        self._ext_changed()
        return self._installed_extension_message(row)

    @Slot(str)
    def installExtensionInBackground(self, path: str) -> None:
        if not path.strip():
            return

        def go():
            try:
                row = hx.install(path)
            except (ValueError, OSError) as err:
                self._back.emit(lambda text=str(err): self.said.emit(text, True))
                return

            def done():
                self._ext_changed()
                self.extensionInstalled.emit()
                self.said.emit(self._installed_extension_message(row), False)

            self._back.emit(done)

        threading.Thread(target=go, daemon=True).start()

    @Slot(str)
    def removeExtension(self, ident: str) -> None:
        try:
            removed = hx.remove(ident)
        except (huginn_store.Damaged, OSError) as err:
            self.said.emit(f"Couldn't finish removing the extension. {err}", True)
            self._ext_changed()
            return
        if removed:
            if self._theme.get("ext") == ident:
                self.clearTheme()
            self._ext_changed()

    @Slot(str, bool)
    def setExtensionOn(self, ident: str, on: bool) -> None:
        if any(row["id"] == ident for row in hx.installed()):
            try:
                hx.set_on(ident, on)
            except (huginn_store.Damaged, OSError) as err:
                self.said.emit(f"Couldn't save the extension setting. {err}", True)
            self._ext_changed()

    @Slot(str, str, result=str)
    def useExtensionTheme(self, ident: str, label: str) -> str:
        row = next((t for t in self._ext_data()["themes"] if t["ext"] == ident and t["label"] == label), None)
        if row is None:
            return "That theme isn't installed any more."
        why = self.importTheme(row["path"])
        if not why:
            self._theme = dict(self._theme, name=label, ext=ident)
            self._set_user("workbench.colorTheme", label)
            self._keep()
            self._changed()
        return why

    @Slot(int)
    def runExtensionCommand(self, index: int) -> None:
        """An extension's own command: its line, with ${file} and the rest filled in, typed into the terminal."""
        rows = self._ext_data()["commands"]
        if 0 <= index < len(rows):
            missing = []
            known = {k: shlex.quote(str(v)) for k, v in self._vs_vars().items()}       # (a file's name is one word to the shell, whatever is in it)
            line = vsc.substitute(rows[index]["run"], known, None, missing)
            if missing:
                self.said.emit(f"“{rows[index]['title']}” asks for {missing[0]}, which Forge can't answer.", True)
                return
            if not self._trusted(f"The extension command “{rows[index]['title']}”", rows[index]["run"], lambda: self.runExtensionCommand(index)):
                return
            self.run(line)

    @Slot(str)
    def searchExtensions(self, query: str) -> None:
        """Ask the Open VSX registry; the answer comes back as extensionsFound."""
        if self._demo:
            self.extensionsFound.emit([], "")
            return

        def go():
            try:
                rows, why = hx.search(query), ""
            except ValueError as err:
                rows, why = [], str(err)
            self._back.emit(lambda: self.extensionsFound.emit(rows, why))
        threading.Thread(target=go, daemon=True).start()

    @Slot(str, str)
    def fetchExtension(self, namespace: str, name: str) -> None:
        """Fetch an extension from Open VSX and install its data part."""
        if self._demo:
            self.said.emit(f"Would fetch {namespace}.{name} from Open VSX.", False)
            return
        self.said.emit(f"Fetching {namespace}.{name}…", False)

        def go():
            try:
                row = hx.fetch(namespace, name)
                text, bad = self._installed_extension_message(row), False
            except ValueError as err:
                text, bad = str(err), True
            except (OSError, KeyError, TypeError) as err:          # (never a thread dying with "Fetching…" left up)
                text, bad = f"That extension couldn't be installed: {err}", True
            self._back.emit(lambda: (None if bad else self._ext_changed(), self.said.emit(text, bad)))
        threading.Thread(target=go, daemon=True).start()

    vscodeFolder = Property(str, lambda self: str(vsc.user_dir() or ""), notify=changed)

    @Slot(result=str)
    def importFromVSCode(self) -> str:
        """Bring the user's snippets, editor settings and key bindings over from VS Code's own folder. Returns what
        came, in words."""
        got = vsc.user_import(LANGS)
        if not got["found"]:
            return "VS Code's settings weren't found on this computer (they live in ~/.config/Code/User)."
        cfg = vsc.load_jsonc(Path(got["found"]) / "settings.json")
        took = 0
        for key in vsc.KINDS:
            if isinstance(cfg, dict) and key in cfg and key not in ("workbench.colorTheme", "huginn.keymap") and vsc.clean(key, cfg[key]) is not None:
                self._user[key] = vsc.clean(key, cfg[key])
                took += 1
        for block, rows in (cfg.items() if isinstance(cfg, dict) else ()):
            if block.startswith("[") and isinstance(rows, dict):
                keep = {k: v for k, v in rows.items() if k in vsc.KINDS and vsc.clean(k, v) is not None}
                if keep:
                    self._user[block] = keep
        if got["keys"]:
            self._user["huginn.keys"] = dict(self._user.get("huginn.keys") or {}, **got["keys"])
        if not self._demo:
            vsc.save_user(self._user)
        self._state["snippets"] = {lang: {k: list(v) for k, v in rows.items()} for lang, rows in got["snippets"].items()}
        count = sum(len(rows) for rows in got["snippets"].values())
        self._apply_settings()
        self._read_project()
        self._keep()
        self.keysChanged.emit()
        self._changed()
        parts = [f"{took} setting{'' if took == 1 else 's'}", f"{count} snippet{'' if count == 1 else 's'}", f"{len(got['keys'])} key binding{'' if len(got['keys']) == 1 else 's'}"]
        note = f" Its colour theme, {got['theme']}, lives inside an extension: import the theme's .json file to use it." if got["theme"] else ""
        return "Brought from VS Code: " + ", ".join(parts) + "." + note
    settingsPath = Property(str, lambda self: str(vsc.SETTINGS_FILE), constant=True)
    keysChanged = Signal()

    # ---------------------------------------------------------------- keyboard shortcuts you choose
    def _get_keys(self) -> dict:
        """{command name: key sequence} for the commands whose shortcut isn't Code's own: VS Code's, when that keymap is
        chosen, and over those the ones you set yourself ("" takes a command's shortcut away)."""
        preset = dict(vsc.VSCODE_KEYMAP) if self.setting("huginn.keymap") == "VS Code" else {}
        preset.update(self._ext_data()["keys"])                    # (an extension's key bindings; your own lie over them)
        own = self._user.get("huginn.keys")
        preset.update({str(k): str(v) for k, v in own.items() if isinstance(v, str)} if isinstance(own, dict) else {})
        return preset
    keys = Property("QVariantMap", _get_keys, notify=keysChanged)
    ownKeys = Property("QVariantMap", lambda self: dict(self._user.get("huginn.keys") or {}) if isinstance(self._user.get("huginn.keys"), dict) else {}, notify=keysChanged)

    @Slot(str, str)
    def setKey(self, command: str, sequence: str) -> None:
        """Give a command a shortcut of your own ("" for none)."""
        command, sequence = command.strip()[:120], sequence.strip()[:60]
        if not command:
            return
        if sequence and QKeySequence(sequence).isEmpty():
            return
        own = dict(self._user.get("huginn.keys") or {}) if isinstance(self._user.get("huginn.keys"), dict) else {}
        own[command] = QKeySequence(sequence).toString() if sequence else ""
        self._user["huginn.keys"] = own
        if not self._demo:
            vsc.save_user(self._user)
        self.keysChanged.emit()

    @Slot(str)
    def resetKey(self, command: str) -> None:
        own = dict(self._user.get("huginn.keys") or {}) if isinstance(self._user.get("huginn.keys"), dict) else {}
        if own.pop(command, None) is not None:
            if own:
                self._user["huginn.keys"] = own
            else:
                self._user.pop("huginn.keys", None)
            if not self._demo:
                vsc.save_user(self._user)
            self.keysChanged.emit()

    @Slot()
    def resetKeys(self) -> None:
        if self._user.pop("huginn.keys", None) is not None and not self._demo:
            vsc.save_user(self._user)
        self.keysChanged.emit()

    @Slot(int, int, result=str)
    def keyName(self, key: int, modifiers: int) -> str:
        """What a key press is called ("Ctrl+Shift+K"); "" for a modifier on its own."""
        idle = (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr, Qt.Key.Key_unknown, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R)
        if key <= 0 or key in tuple(k.value for k in idle):
            return ""
        all_mods = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
        try:
            return QKeySequence(QKeyCombination(Qt.KeyboardModifier(modifiers & all_mods.value), Qt.Key(key))).toString()
        except (ValueError, TypeError):
            return ""

    @Slot()
    def openSettingsFile(self) -> None:
        """Code's own settings.json, to edit by hand (made with what's set now if it isn't there yet)."""
        if not vsc.SETTINGS_FILE.exists() and not self._demo:
            vsc.save_user(self._user)
        self.openFile(str(vsc.SETTINGS_FILE), True)

    def _keep(self) -> None:
        if self._demo:
            return
        first = self._roots[0] if self._roots else self._root       # (a workspace is remembered under its first folder)
        if first:
            inside = tuple(str(r) for r in (self._roots or [first]))
            self._state.setdefault("projects", {})[str(first)] = {"open": [d.path for d in self._docs], "at": self._at, "dirs": sorted(self._open_dirs)[:200],
                                                                 "places": {p: a for p, a in self._places.items() if p.startswith(inside)},
                                                                 "breakpoints": {k: v for k, v in self._dbg.all_breakpoints().items() if k.startswith(inside)},
                                                                 "debug": self._dbg.saved()}
            spaces = self._state.setdefault("spaces", {}) if isinstance(self._state.get("spaces", {}), dict) else {}
            if len(self._roots) > 1:
                spaces[str(first)] = [str(r) for r in self._roots[1:]]
            else:
                spaces.pop(str(first), None)
        self._state.update(recent=self._recent, size=self._size, wrap=self._wrap, minimap=self._minimap, last=(self._space_file if self._space_file and Path(self._space_file).is_file() else str(first)) if first else "", theme=self._theme)
        try:
            import huginn_store
            huginn_store.write_json(STATE, self._state, mode=None)
        except OSError:
            pass

    def _restore_last(self, keep_docs: bool = True) -> None:
        last = self._state.get("last")
        if last and (Path(last).is_dir() or (last.endswith(".code-workspace") and Path(last).is_file())):
            self.openFolder(last, restore=keep_docs)

    def _demo_fill(self) -> None:
        # one per person (/tmp is shared: another account's demo folder there can't be cleared or written into)
        demo = Path(QStandardPaths.writableLocation(QStandardPaths.TempLocation)) / f"huginn-code-demo-{os.getuid()}" / "aurora-watch"
        shutil.rmtree(demo, ignore_errors=True)
        (demo / "aurora").mkdir(parents=True)
        (demo / "tests").mkdir()
        (demo / "README.md").write_text("# Aurora Watch\n\nTells you when the northern lights are worth going out for.\n\n```\npython3 -m aurora --city Tromsø\n```\n", encoding="utf-8")
        (demo / "aurora" / "__init__.py").write_text('"""Aurora Watch."""\n__version__ = "0.3.0"\n', encoding="utf-8")
        (demo / "aurora" / "forecast.py").write_text('''"""Is tonight worth it? A score from the Kp index, the clouds and how dark it is."""
from dataclasses import dataclass

DARK_HOURS = range(20, 24)


@dataclass
class Sky:
    kp: float          # geomagnetic activity, 0 to 9
    clouds: int        # percent
    hour: int


def score(sky: Sky) -> int:
    """0 to 100: how likely you'll see it."""
    if sky.hour not in DARK_HOURS:
        return 0
    base = min(sky.kp / 6, 1.0) * 100
    return round(base * (1 - sky.clouds / 100))


def advice(sky: Sky) -> str:
    s = score(sky)
    if s > 60:
        return f"Go now: {s}% chance"
    return "Stay in tonight" if s < 20 else f"Maybe later ({s}%)"
''', encoding="utf-8")
        (demo / "tests" / "test_forecast.py").write_text("from aurora.forecast import Sky, score\n\n\ndef test_cloudy():\n    assert score(Sky(kp=5, clouds=100, hour=22)) == 0\n", encoding="utf-8")
        (demo / "pyproject.toml").write_text('[project]\nname = "aurora-watch"\nversion = "0.3.0"\n', encoding="utf-8")
        self.openFolder(str(demo), restore=False)
        self._open_dirs.update({str(demo / "aurora"), str(demo / "tests")})
        self._build_tree()
        self.openFile(str(demo / "aurora" / "forecast.py"))
        self.openFile(str(demo / "README.md"))
        self.select(0)
        self._branch, self._git = "main", True
        self._changes = [{"path": "aurora/forecast.py", "x": " ", "y": "M", "kind": "changed", "staged": False, "unstaged": True},
                         {"path": "tests/test_forecast.py", "x": "?", "y": "?", "kind": "new", "staged": False, "unstaged": True}]
        d = self._docs[0]
        d.marks = {14: "mod", 15: "mod", 22: "add", 23: "add"}
        d.problems = [{"line": 17, "col": 11, "endLine": 17, "endCol": 15, "severity": 2, "message": "'base' could be negative when kp is below zero", "source": "demo"}]
        d.text = d.text.replace("    s = score(sky)", "    s = score(sky)  # one number for the window")
        self._changed()

    # ---------------------------------------------------------------- the project
    @Slot(str)
    def openFolder(self, path: str, restore: bool = True) -> None:
        try:                                                       # read before opening: opening saves the state again
            kept = (self._state.get("projects") or {}).get(str(Path(path.replace("file://", "")).expanduser().resolve())) or {}
            saved, saved_debug = kept.get("breakpoints") or {}, kept.get("debug") or {}
        except (OSError, RuntimeError, AttributeError):
            saved, saved_debug = {}, {}
        self._open_folder(path, restore)
        self._studio.changed.emit()
        if not self._demo:
            self._studio.refresh()
        self._vcs = dict(VCS_EMPTY)
        self._vcs_refresh(network=True)                            # Git LFS and its locks, or Perforce
        if self._root:                                             # the project's breakpoints come back with it
            self._dbg.set_all(saved)
            self._dbg.restore(saved_debug)
            self._keep()
            self._changed()

    def _open_folder(self, path: str, restore: bool = True) -> None:
        if not path.strip():                                  # (no path isn't "the folder Code happened to start in")
            return
        try:
            root = Path(path.replace("file://", "")).expanduser().resolve()
        except (OSError, RuntimeError):
            self.said.emit("That folder's path loops back on itself, so it can't be opened.", True)
            return
        space = {}
        if root.is_file() and root.suffix == ".code-workspace":     # VS Code's workspace file: its (first) folder, with its settings
            folders, space = vsc.workspace_settings(root)
            if not folders:
                self.said.emit("That workspace file names no folder.", True)
                return
            there = [f for f in folders if Path(f).is_dir()]
            if not there:
                self.said.emit("None of that workspace's folders are there any more.", True)
                return
            if len(there) < len(folders):
                self.said.emit(f"{len(folders) - len(there)} of that workspace's folders {'is' if len(folders) - len(there) == 1 else 'are'}n't there any more, and left out.", False)
            extra, space_file = [Path(f) for f in there[1:]], str(root)
            root = Path(there[0])
        else:
            extra, space_file = None, ""
        if not root.is_dir():
            self.said.emit("That folder isn't there any more.", True)
            return
        if extra is None and root in self._roots and len(self._roots) > 1:      # one of the open workspace's own folders: work in it
            self._set_active(root)
            return
        if extra is None:                                          # a folder that was a workspace when it was last open is one again
            kept = (self._state.get("spaces") or {}).get(str(root)) if isinstance(self._state.get("spaces"), dict) else None
            extra = [Path(f) for f in (kept if isinstance(kept, list) and restore else []) if isinstance(f, str) and Path(f).is_dir() and Path(f) != root][:15]
        if self._root and root != self._root:
            if any(d.dirty for d in self._docs):
                self.said.emit("Save or close your changed files first.", True)
                return
            self._keep()                                           # (the folder being left: its tabs and where the cursor was in each)
            self._close_all()
        self._root = root
        self._roots = [root] + [f for f in dict.fromkeys(extra) if f != root]
        self._shut_roots, self._space_file = set(), space_file
        self._space = space
        self._read_project()
        self._box_found()
        self._recent = [str(root)] + [r for r in self._recent if r != str(root)]
        del self._recent[10:]
        saved = self._state.get("projects", {}).get(str(root), {}) if restore else {}
        places = saved.get("places") if isinstance(saved.get("places"), dict) else {}
        self._places = {p: a for p, a in list(places.items())[-400:] if isinstance(p, str) and isinstance(a, int) and a >= 0}
        self._closed = []
        self._open_dirs = {d for d in saved.get("dirs", []) if isinstance(d, str) and Path(d).is_dir()} if isinstance(saved.get("dirs"), list) else set()
        self._files_cache = None
        self._build_tree()
        for p in [x for x in saved.get("open", []) if isinstance(x, str)] if isinstance(saved.get("open"), list) else []:
            if Path(p).is_file():
                self.openFile(p, focus=False)
        if restore:
            self._bring_back()
        if self._docs:
            self.select(max(0, min(saved.get("at", 0), len(self._docs) - 1)))
        self.refreshGit()
        self._build.set_root(root)
        self._game.set_root(root)
        self._scenes.look()
        self._keep()
        self._changed()

    def _close_all(self) -> None:
        self._nb_flush_all()
        self._stash_now()
        for d in self._docs:
            self._lsp_close(d)
            self._nb_end(d.path)
        self._docs, self._at = [], -1
        for s in list(self._servers.values()):          # (a helper stopping takes itself off the list)
            if s:                                             # (None: a language whose server wouldn't start)
                s.stop()
        self._servers = {}

    @Slot()
    def closeFolder(self) -> None:
        if any(d.dirty for d in self._docs):
            self.said.emit("Save or close your changed files first.", True)
            return
        self._close_all()
        self._root, self._tree, self._branch, self._changes, self._git = None, [], "", [], False
        self._roots, self._shut_roots, self._space_file = [], set(), ""
        self._box = None
        self._space = {}
        self._read_project()
        self._build.set_root(None)
        self._game.set_root(None)
        self._scenes.look()
        self._keep()
        self.treeChanged.emit()
        self._changed()

    def _build_tree(self) -> None:
        rows = []
        if self._root:
            def marks(changes: list) -> dict:
                status = {}
                for c in changes:
                    status[c["path"]] = c["kind"]
                    parts = c["path"].split("/")
                    for k in range(1, len(parts)):
                        status.setdefault("/".join(parts[:k]) + "/", "inside")
                return status
            by_top = {str(self._root): marks(self._changes)}          # (every folder of a workspace has its Git's marks)
            for r in getattr(self, "_repos", []):
                if r["path"] != str(self._root) and r.get("changes"):
                    by_top[r["path"]] = marks(r["changes"])

            def walk(folder: Path, depth: int, top: Path) -> None:
                try:
                    entries = sorted(os.scandir(folder), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
                except OSError:
                    return
                status = by_top.get(str(top), {})
                for e in entries:
                    if e.name == ".git" or (self._hide and vsc.is_excluded(os.path.relpath(e.path, top), self._hide)):
                        continue
                    try:
                        is_dir = e.is_dir()
                    except OSError:                           # a link that leads nowhere sensible (through a file, round in a ring)
                        is_dir = False
                    rel = os.path.relpath(e.path, top)
                    open_ = is_dir and e.path in self._open_dirs
                    rows.append({"path": e.path, "name": e.name, "depth": depth, "dir": is_dir, "open": open_, "rel": rel,
                                 "git": status.get(rel + "/" if is_dir else rel, ""), "dim": e.name.startswith(".") or e.name in HEAVY,
                                 "lang": "" if is_dir else language_of(e.name)})
                    if open_:
                        walk(Path(e.path), depth + 1, top)
            many = len(self._roots) > 1
            names = self._root_names()
            for top in (self._roots if many else [self._root]):
                if many:                                          # a workspace: each folder under its own heading
                    shut = str(top) in self._shut_roots
                    rows.append({"path": str(top), "name": next((n for n, r in names.items() if r == top), top.name), "depth": 0, "dir": True, "open": not shut, "rel": "", "git": "",
                                 "dim": False, "lang": "", "root": True, "active": top == self._root})
                    if shut:
                        continue
                walk(top, 1 if many else 0, top)
            tops = [str(r) for r in (self._roots if many else [self._root])]
            dirs = tops + sorted(d for d in self._open_dirs if d.startswith(tuple(tops)))
            old = set(self._watch.directories()) | set(self._watch.files())
            if old:
                self._watch.removePaths(list(old))
            self._watch.addPaths([d for d in dirs if Path(d).is_dir()][:300] + [d.path for d in self._docs if Path(d.path).is_file()][:200])
        self._tree = rows
        self.treeChanged.emit()

    def _refresh(self) -> None:
        self._files_cache = None
        self._cfg_gen = getattr(self, "_cfg_gen", 0) + 1         # (an .editorconfig may have changed on disk)
        self._stamps.clear()
        if self._root:
            self._build_tree()
        else:
            missing = [d.path for d in self._docs if d.path not in self._watch.files() and Path(d.path).is_file()]
            if missing:
                self._watch.addPaths(missing)
        self._git_far()
        for i, d in enumerate(self._docs):                   # a file changed by something else, with nothing typed here: take it
            try:
                m = Path(d.path).stat().st_mtime
            except OSError:
                continue
            if d.mtime and abs(m - d.mtime) > 0.001 and not d.dirty:
                self.reload(i)                                 # (its language helper hears the new text too; a file gone meanwhile is skipped)

    @Slot(str)
    def toggle(self, path: str) -> None:
        if len(self._roots) > 1 and any(str(r) == path for r in self._roots):      # a workspace folder's heading folds it
            self._shut_roots ^= {path}
            self._build_tree()
            return
        if path in self._open_dirs:
            self._open_dirs = {d for d in self._open_dirs if not (d == path or d.startswith(path + os.sep))}
        else:
            self._open_dirs.add(path)
        self._build_tree()
        self._keep()

    @Slot(str, str, bool, result=str)
    def create(self, folder: str, name: str, is_dir: bool) -> str:
        name = name.strip()
        if not name:
            return "Type a name."
        if name in (".", "..") or "\0" in name or ".." in name.split("/") or any(len(part.encode("utf-8", "replace")) > 255 for part in name.split("/")):
            return "That name can't be used."
        if name.startswith("/") or name.startswith("~"):
            return "Give a name, not a whole path."
        base = Path(folder or self._root or Path.home())
        try:
            base_real = base.resolve()
            target = (base / name).resolve()
        except (OSError, RuntimeError):
            return "That name can't be used."
        if not (str(target) + os.sep).startswith(str(base_real) + os.sep) and target != base_real:
            return "That would be outside the folder."
        if self._root and not (str(target) + os.sep).startswith(str(self._root) + os.sep):
            return "That would be outside the project."
        if target.exists():
            return "Something with that name is already there."
        try:
            if is_dir:
                target.mkdir(parents=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "x", encoding="utf-8"):
                    pass
        except FileExistsError:
            return "Something with that name is already there."
        except OSError as e:
            return f"Couldn't make it: {e.strerror or e}"
        self._open_dirs.add(str(target.parent))
        self._files_cache = None
        self._build_tree()
        if not is_dir:
            self.openFile(str(target))
        return ""

    def _not_ours(self, path: str) -> str:
        """Why Code won't rename or remove `path` ("" if it may): only what's inside the open folder (or, with none open,
        a file open in a tab), never the folder itself, your home folder or anything above them."""
        if not path or not os.path.lexists(path):
            return "That isn't there any more."
        here = os.path.abspath(path)
        if here in (os.path.abspath(os.sep), str(Path.home())) or (self._root and here == str(self._root)):
            return "That can't be renamed or removed from here."
        if self._root:
            if not here.startswith(str(self._root) + os.sep):
                return "That's outside this project."
        elif not any(d.path == here for d in self._docs):
            return "That's outside what's open here."
        return ""

    @Slot(str, str, result=str)
    def rename(self, path: str, name: str) -> str:
        name = name.strip()
        if not name or "/" in name or name in (".", ".."):
            return "Type a new name (without slashes)."
        if "\0" in name or len(name.encode("utf-8", "replace")) > 255:
            return "That name can't be used."
        why = self._not_ours(path)
        if why:
            return why
        return self._relocate(Path(path), Path(path).with_name(name), "rename")

    @Slot(str, str, result=str)
    def moveTo(self, path: str, folder: str) -> str:
        """The Files list's Move To…: into another folder of the project (a Godot project's paths follow it)."""
        why = self._not_ours(path)
        if why:
            return why
        src = Path(path)
        try:                                                  # (the real folder: a link inside the project can point anywhere)
            there, root = Path(folder or ".").resolve(), self._root.resolve() if self._root else None
        except (OSError, RuntimeError):
            return "That folder isn't there."
        if not root or not (there == root or str(there).startswith(str(root) + os.sep)):
            return "That folder is outside this project."
        if not there.is_dir():
            return "That folder isn't there."
        if there == src.parent:
            return ""
        real_src = Path(os.path.realpath(src)) if src.is_dir() and not src.is_symlink() else src
        if src.is_dir() and (there == real_src or str(there).startswith(str(real_src) + os.sep)):
            return "A folder can't go inside itself."
        return self._relocate(src, there / src.name, "move")

    @Slot(result="QVariantList")
    def moveTargets(self) -> list:
        """The project's folders, empty ones too, for Move To… ([{path, rel}]); not Git's, Godot's own or other tools'."""
        if not self._root:
            return []
        root, out = str(self._root), [{"path": str(self._root), "rel": self._root.name + " (the top)"}]
        for here, dirs, _files in os.walk(root):
            dirs[:] = sorted((x for x in dirs if x not in HEAVY and not x.startswith(".")), key=str.lower)
            for x in dirs:
                full = os.path.join(here, x)
                out.append({"path": full, "rel": os.path.relpath(full, root).replace(os.sep, "/")})
            if len(out) >= 2000:
                break
        return out[:1] + sorted(out[1:2000], key=lambda x: x["rel"].lower())

    def _abs_path(self, rel: str) -> str:
        if len(self._roots) >= 2:
            head, _, rest = rel.partition("/")
            r = self._root_names().get(head)
            if r is not None:
                return str(Path(r) / rest) if rest else str(r)
        return str(self._root / rel)

    def _relocate(self, src: Path, dst: Path, how: str) -> str:
        if dst.exists() or dst.is_symlink():
            return "Something with that name is already there."
        try:
            src.rename(dst)
        except OSError as e:
            return f"Couldn't {how} it: {e.strerror or e}"
        if dst.is_file():                                     # what Godot keeps beside a file (its .uid, its .import) goes with it
            for side in hgame.gs.sidecars(src):
                there = dst.with_name(dst.name + side.name[len(src.name):])
                if there.exists():                            # (one already there is never written over)
                    self.said.emit(f"{there.name} was there already, so {side.name} stayed where it was.", True)
                    continue
                try:
                    side.rename(there)
                except OSError:
                    pass
        for i, d in enumerate(self._docs):
            if d.path == str(src) or d.path.startswith(str(src) + os.sep):
                self._lsp_close(d)
                d.path = str(dst) + d.path[len(str(src)):]
                d.lang = language_of(d.path, d.text[:200])
                self._lsp_open(d)
        self._open_dirs = {str(dst) + p[len(str(src)):] if p == str(src) or p.startswith(str(src) + os.sep) else p for p in self._open_dirs}
        self._files_cache = None
        self._build_tree()
        n, files = self._scenes.relocated(src, dst)
        if n:
            self.said.emit(f"{'Renamed' if how == 'rename' else 'Moved'}; {n} res:// path{'s' if n != 1 else ''} in {files} file{'s' if files != 1 else ''} "
                           f"now name{'' if n != 1 else 's'} it (open files are changed but not saved).", False)
        self._changed()
        return ""

    @Slot(str, result=str)
    def remove(self, path: str) -> str:
        """To the Trash, never deleted outright."""
        why = self._not_ours(path)
        if why:
            return why
        if any(d.dirty and (d.path == path or d.path.startswith(path + os.sep)) for d in self._docs):
            return "It has unsaved changes open; save or close them first."
        try:
            if self._trash:
                self._trash(path)
            else:
                subprocess.run(["gio", "trash", path], check=True, capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError) as e:
            return f"Couldn't move it to the Trash: {e}"
        for i in reversed(range(len(self._docs))):
            d = self._docs[i]
            if d.path == path or d.path.startswith(path + os.sep):
                self._lsp_close(d)
                del self._docs[i]
        self._at = min(self._at, len(self._docs) - 1)
        self._files_cache = None
        self._build_tree()
        self.refreshGit()
        self._changed()
        return ""

    @Slot(str)
    def reveal(self, path: str) -> None:
        import sys
        QProcess.startDetached(sys.executable, [str(Path(__file__).with_name("huginn_app.py")), "files", str(Path(path).parent if Path(path).is_file() else path)])

    # ---------------------------------------------------------------- open files
    @Slot(str)
    def openFile(self, path: str, focus: bool = True, line: int = -1, col: int = 0) -> None:
        try:
            path = str(Path(path.replace("file://", "")).expanduser().resolve())
        except (OSError, RuntimeError):                       # (a link that loops back on itself)
            self.said.emit("That path loops back on itself, so it can't be opened.", True)
            return
        for i, d in enumerate(self._docs):
            if d.path == path:
                if focus:
                    self.select(i)
                if line >= 0:
                    self.jump.emit(i, line, col)
                return
        d = Doc(path)
        try:
            d.load()
        except OSError as e:
            self.said.emit(f"Couldn't open {Path(path).name}: {e.strerror or e}", True)
            return
        if not d.text and not d.binary:                        # an empty file has no line endings of its own yet: the project's
            eol = self._config(d).get("end_of_line")
            if eol in ("crlf", "lf"):
                d.crlf = eol == "crlf"
        self._guard(d)                                         # checked in to Perforce, or a lockable LFS file
        self._stash_apply(d)
        self._docs.append(d)
        idx = len(self._docs) - 1
        if d.path not in self._watch.files():
            self._watch.addPath(d.path)
        self._marks(d)
        self._lsp_open(d)
        self._lint_python(d)
        if focus:
            self._at = idx
            self._follow(d.path)
        elif self._at < 0:
            self._at = 0
        self._changed()
        self.textLoaded.emit(idx)
        if line >= 0:
            self.jump.emit(idx, line, col)
        self._keep()

    @Slot(int)
    def select(self, i: int) -> None:
        if 0 <= i < len(self._docs):
            self._at = i
            self._follow(self._docs[i].path)
            self._changed()
            self._keep()

    @Slot(int, bool, result=str)
    def close(self, i: int, force: bool = False) -> str:
        """"" when closed, "dirty" when it has unsaved changes (ask, then call again with force)."""
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        self._nb_flush(d)
        if d.dirty and not force:
            return "dirty"
        self._nb_end(d.path)
        self._lsp_close(d)
        self._stash_drop(d)                                   # closed without saving: you said to let it go
        if not d.path.startswith("untitled:"):
            self._closed = [p for p in self._closed if p != d.path][-19:] + [d.path]
        del self._docs[i]
        if not self._docs:
            self._at = -1
        elif self._at > i:
            self._at -= 1
        elif self._at == i:
            self._at = min(i, len(self._docs) - 1)
        self._changed()
        self._keep()
        return ""

    canReopen = Property(bool, lambda self: bool(self._closed), notify=changed)

    @Slot(str, result=bool)
    def fileThere(self, path: str) -> bool:
        try:
            return any(d.path == path for d in self._docs) or Path(path).is_file()
        except (OSError, ValueError):
            return False

    @Slot()
    def reopenClosed(self) -> None:
        """Open the tab closed last again (and the one before it, asked again), where the cursor was."""
        while self._closed:
            p = self._closed.pop()
            if Path(p).is_file() and not any(d.path == p for d in self._docs):
                self.openFile(p)
                return
        self.said.emit("No closed file to open again.", False)
        self._changed()

    @Slot(int, result=int)
    def placeOf(self, i: int) -> int:
        """Where the cursor was in this file the last time it was open (0: never, or not known)."""
        if not 0 <= i < len(self._docs):
            return 0
        at = self._places.get(self._docs[i].path, 0)
        return at if isinstance(at, int) and 0 <= at <= len(self._docs[i].text) else 0

    @Slot(int, int)
    def setPlace(self, i: int, at: int) -> None:
        if 0 <= i < len(self._docs) and isinstance(at, int) and 0 <= at <= 50_000_000 and not self._docs[i].path.startswith("untitled:"):
            self._places.pop(self._docs[i].path, None)         # (the latest goes to the end: the oldest are the ones dropped)
            self._places[self._docs[i].path] = at
            while len(self._places) > 400:
                self._places.pop(next(iter(self._places)))

    @Slot(int, int)
    def move(self, i: int, to: int) -> None:
        if 0 <= i < len(self._docs) and 0 <= to < len(self._docs) and i != to:
            d = self._docs.pop(i)
            self._docs.insert(to, d)
            self._at = to
            self._changed()

    # ---------------------------------------------------------------- the editor's document, followed as it changes
    typed = Signal(int)                                       # tab: its text was changed in the editor (not merely coloured)
    ASTRAL = re.compile("[\U00010000-\U0010FFFF]")

    def _track(self, d: Doc, qdoc) -> None:
        """From now on `d.text` follows the editor's own document by what changed in it: a letter typed costs a letter,
        not a copy of the whole file passed from the window (and compared, and counted) for every key."""
        if d.qdoc is qdoc:
            return
        if d.qdoc is not None:
            try:
                d.qdoc.contentsChange.disconnect(d.on_change)
            except (RuntimeError, TypeError):
                pass
        d.qdoc = qdoc
        d.on_change = lambda at, gone, came, d=d: self._doc_changed(d, at, gone, came)
        qdoc.contentsChange.connect(d.on_change)
        d.astral = bool(self.ASTRAL.search(d.text))
        d.unsynced = True                                     # (the editor takes its text after this: until it has, nothing it says is typing)

    @staticmethod
    def _doc_text(qdoc) -> str:
        return qdoc.toRawText().replace("\u2029", "\n")       # (the document's own characters: a no-break space stays one)

    @staticmethod
    def _span(old: str, new: str) -> tuple:
        """Where two texts differ: (start, what was there, what is there now), the same start and end left out."""
        n = min(len(old), len(new))
        lo, hi = 0, n
        while lo < hi:                                        # (halving: a few big comparisons, not one per character)
            mid = (lo + hi + 1) // 2
            if old[:mid] == new[:mid]:
                lo = mid
            else:
                hi = mid - 1
        at = lo
        lo, hi = 0, n - at
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if old[len(old) - mid:] == new[len(new) - mid:]:
                lo = mid
            else:
                hi = mid - 1
        return at, old[at:len(old) - lo], new[at:len(new) - lo]

    def _doc_changed(self, d: Doc, at: int, gone: int, came: int) -> None:
        """The editor's document changed (typing, pasting, Undo, an edit Code made in it). Colouring doesn't come here:
        only the text does."""
        q = d.qdoc
        if q is None or d not in self._docs or getattr(d, "cut", False):   # (shown cut, read-only: what it shows isn't the text)
            return
        old = d.text
        try:
            if getattr(d, "unsynced", False):                 # the editor hasn't taken the text yet (or again): wait till it has
                if self._doc_text(q) == old:
                    d.unsynced = False
                return
            whole = d.astral or gone < 0 or gone + came > 20000 or (at == 0 and gone >= len(old))
            if not whole:
                cur = QTextCursor(q)
                cur.setPosition(at)
                cur.setPosition(min(at + came, q.characterCount() - 1), QTextCursor.MoveMode.KeepAnchor)
                seg = cur.selectedText().replace("\u2029", "\n")
                was = old[at:at + gone]
                if seg == was:
                    return
                new = old[:at] + seg + old[at + gone:]
                if len(new) != q.characterCount() - 1 or self.ASTRAL.search(seg):
                    whole = True
            if whole:
                new = self._doc_text(q)
                if new == old:
                    return
                d.astral = bool(self.ASTRAL.search(new))
                at, was, seg = self._span(old, new)
        except RuntimeError:                                  # (the editor has gone)
            d.qdoc = None
            return
        self._took(d, new, at, was, seg)

    def _took(self, d: Doc, new: str, at: int, was: str, seg: str) -> None:
        """d's text is now `new`: `was` at `at` became `seg`."""
        i = self._docs.index(d)
        if self.setting("files.autoSave") == "afterDelay":
            self._auto_save.start()
        delta = seg.count("\n") - was.count("\n")
        styler = getattr(d, "styler", None)
        if delta and (self._dbg.lines_for(d.path) or (styler is not None and styler.sem)):
            # breakpoints and the helper's colours below an added or removed line move with their code. Lines after
            # the change's first line move; that line itself too when whole lines went in or out before it (Enter at
            # its start, or lines cut from there): it used to stay put when Enter was pressed at the end of the line
            # above it, and move when pressed in the middle of it
            first = new.count("\n", 0, at)
            col = at - (new.rfind("\n", 0, at) + 1)
            at_line = first - 1 if col == 0 and (seg.endswith("\n") or was.endswith("\n")) else first
            self._dbg.shift(d.path, at_line, delta)
            if styler is not None:
                styler.shift(at_line, delta)
        was_dirty = d.dirty
        d.text = new
        d.version += 1
        d.changed_at = time.monotonic()
        self._pending = getattr(self, "_pending", set()) | {i}
        self._lint.start()
        self._live.start()
        self._stash.start()
        if d.dirty != was_dirty:
            self._changed()
        if d.guard and not d.claiming:                        # a checked-in or lockable file: yours first
            self._claim_soon(d)
        self.typed.emit(i)

    @Slot(int, str)
    def edit(self, i: int, text: str) -> None:
        """Tab i's whole text, from somewhere that has only that (the editor itself says what changed instead)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        if "\r" in text:                                      # (the editor never holds one; text from elsewhere might)
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        if text == d.text:
            return
        at, was, seg = self._span(d.text, text)
        if d.qdoc is not None:
            d.unsynced = True                                  # (the editor's document hasn't this yet: it takes the whole again, soon)
        self._took(d, text, at, was, seg)

    # where things are, asked of the editor's document (no line list rebuilt from the whole text)
    def _qdoc(self, i: int):
        d = self._docs[i] if 0 <= i < len(self._docs) else None
        if d is None or d.qdoc is None:
            return None, d
        try:
            d.qdoc.characterCount()
        except RuntimeError:
            d.qdoc = None
        return d.qdoc, d

    @Slot(int, int, result="QVariantList")
    def lineColOf(self, i: int, at: int) -> list:
        """[line, column] of a place in tab i (as the editor counts)."""
        q, d = self._qdoc(i)
        if q is not None:
            b = q.findBlock(max(0, min(at, q.characterCount() - 1)))
            return [b.blockNumber(), at - b.position()]
        t = d.text if d else ""
        at = max(0, min(at, len(t)))
        return [t.count("\n", 0, at), at - t.rfind("\n", 0, at) - 1]

    @Slot(int, int, int, result=int)
    def posOf(self, i: int, line: int, col: int) -> int:
        """The place of a line and column in tab i (a column past the line's end runs on, as before)."""
        q, d = self._qdoc(i)
        if q is not None:
            b = q.findBlockByNumber(max(0, min(line, q.blockCount() - 1)))
            return max(0, min(q.characterCount() - 1, b.position() + col))
        t = d.text if d else ""
        starts = [0] + [m.end() for m in re.finditer("\n", t)]
        return max(0, min(len(t), starts[max(0, min(line, len(starts) - 1))] + col))

    @Slot(int, int, result="QVariantList")
    def lineSpan(self, i: int, at: int) -> list:
        """[start, end] of the line a place is on (the end before its line break)."""
        q, d = self._qdoc(i)
        if q is not None:
            b = q.findBlock(max(0, min(at, q.characterCount() - 1)))
            return [b.position(), b.position() + b.length() - 1]
        t = d.text if d else ""
        at = max(0, min(at, len(t)))
        end = t.find("\n", at)
        return [t.rfind("\n", 0, at) + 1, end if end >= 0 else len(t)]

    @Slot(int, result=bool)
    def inStep(self, i: int) -> bool:
        """Whether tab i's editor already holds its text (so taking it again would only lay it out again)."""
        q, d = self._qdoc(i)                                  # (compared, not assumed: the text may have just been replaced here)
        return q is not None and not getattr(d, "unsynced", True) and self._doc_text(q) == d.text

    def _out_of_step(self, i: int) -> None:
        """Tab i's text was replaced here (read again from disk, a replacement made in it, …): until its editor has
        taken it, nothing the editor says is typing."""
        q, d = self._qdoc(i)
        if q is not None and self._doc_text(q) != d.text:
            d.unsynced = True

    @Slot(int, result=str)
    def textOf(self, i: int) -> str:
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        return cut_long(d.text) if getattr(d, "cut", False) else d.text

    @Slot(int)
    def showWhole(self, i: int) -> None:
        """A file shown with its long lines cut: show and edit all of it (slowly: each key typed in such a line takes
        the editor a second or more)."""
        if 0 <= i < len(self._docs) and getattr(self._docs[i], "cut", False):
            d = self._docs[i]
            d.cut, d.unsynced = False, True
            self.textLoaded.emit(i)
            self._changed()

    @Slot(int, result=str)
    def formatLong(self, i: int) -> str:
        """A one-line JSON file laid out a value to a line, as a change not yet saved: "" when done, or why not."""
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        try:
            data = json.loads(d.text)
        except (ValueError, RecursionError) as err:
            return f"It isn't JSON Forge can read ({err}), so it can't be laid out. Open It Whole shows it as it is."
        cfg = self._config(d)
        size = str(cfg.get("indent_size", ""))
        indent = "\t" if cfg.get("indent_style") == "tab" else int(size) if size.isdigit() and 0 < int(size) <= 8 else 2
        d.cut = False
        self.edit(i, json.dumps(data, indent=indent, ensure_ascii=False) + "\n")
        self.textLoaded.emit(i)
        self._changed()
        return ""

    @Slot(int, bool, result=str)
    def save(self, i: int, force: bool = False) -> str:
        """"" saved, "changed" (the file changed on disk since: ask, then force), "failed"."""
        if not 0 <= i < len(self._docs):
            return "failed"
        d = self._docs[i]
        self._stamps.clear()                                  # (saving follows the .editorconfig as it is this moment)
        self._nb_flush(d)
        if d.guard and not d.read_only:                       # checked in, or lockable: checked out or locked before it's written
            why = self._claim_now(d)
            if why:
                self.said.emit(f"{Path(d.path).name} wasn't saved: {why}", True)
                return "failed"
        if d.read_only:
            self.said.emit(d.why or "This file is read only.", True)
            return "failed"
        if self._config(d).get("format_on_save") == "true" and not getattr(self, "_formatting", False):
            c = self._client_for(d, start=False)
            if c and c.up and c.caps.get("documentFormattingProvider"):   # formatted first, then saved (when the formatter answers)
                self._formatting = True

                def after():
                    try:
                        if d in self._docs and self.save(self._docs.index(d), force) == "changed":
                            self.said.emit(f"{Path(d.path).name} changed on disk: save again to replace it.", True)
                    finally:
                        self._formatting = False
                self.format(i, then=after)
                return ""
        self._tidy_before_save(i)
        keep = self.setting("huginn.localHistory") and not self._demo and not d.path.startswith("untitled:")
        if keep and d.saved and d.saved != d.text and not more.history_list(d.path):
            more.history_keep(d.path, d.saved, time.time() - 1)     # (what the file held before Code first changed it)
        try:
            got = d.save(force)
        except OSError as e:
            self.said.emit(f"Couldn't save: {e.strerror or e}", True)
            return "failed"
        if got:
            return got
        client = self._client_for(d, start=False)
        if client:
            client.notify("textDocument/didSave", {"textDocument": {"uri": d.uri}, "text": d.text})
        self._marks(d)
        self._saved_file(d)
        self.refreshGit()
        self._changed()
        return ""

    def _saved_file(self, d: Doc) -> None:
        """A file has just been saved: a copy for its history, and the project's own rules read again if it is one."""
        p = Path(d.path)
        self._game.saved(d.path)                              # (the running game picks it up)
        if p.suffix in hgame.gs.TEXT_SUFFIXES or p.name == "project.godot":
            self._look_tick.start()                           # (a res:// path may have been fixed, or broken)
        if self.setting("huginn.localHistory") and not self._demo:
            more.history_keep(d.path, d.text)
        if self._root and (p.parent.name == ".vscode" or p.name in (".editorconfig", ".huginn-tasks.json") or p.suffix == ".code-workspace"):
            self._read_project()
            self._build.refresh()
        if p == vsc.SETTINGS_FILE:
            self._user = vsc.load_user()
            self._apply_settings()
            self.keysChanged.emit()

    @Slot(str)
    def autoSave(self, why: str) -> None:
        """Save what's changed, when the setting says to: "delay" (a second after typing stops) or "focus" (on going
        to another tab or app). A file with no name yet, or one that changed on disk meanwhile, is left for you."""
        mode = self.setting("files.autoSave")
        if self._demo or not ((why == "delay" and mode == "afterDelay") or (why == "focus" and mode in ("onFocusChange", "afterDelay"))):
            return
        for i, d in enumerate(self._docs):
            if d.dirty and not d.read_only and not d.path.startswith("untitled:"):
                try:
                    if Path(d.path).is_file() and abs(Path(d.path).stat().st_mtime - (d.mtime or 0)) > 0.001:
                        continue                                    # changed on disk: that question is asked when you save
                except OSError:
                    continue
                self.save(i, False)

    @Slot(result=int)
    def _save_first(self) -> bool:
        """Before Run, Debug, a build or tests: everything saved, or say what wasn't (so what runs is what's on screen)."""
        self.saveAll()
        left = [Path(d.path).name for d in self._docs if d.dirty and not d.path.startswith("untitled:")]
        if left:
            self.said.emit(f"Not started: {', '.join(left[:3])}{'…' if len(left) > 3 else ''} couldn't be saved "
                           "(changed on disk, or can't be written). Save it first, so what runs is what you see.", True)
            return False
        return True

    def saveAll(self) -> int:
        n = 0
        for i, d in enumerate(self._docs):
            if d.dirty and self.save(i, False) == "":
                n += 1
        return n

    @Slot(int)
    def reload(self, i: int) -> None:
        """Read tab i again from disk. Unsaved work in it is kept in the file's earlier versions first (so it can be
        had back), and the language server hears the new text."""
        if 0 <= i < len(self._docs):
            d = self._docs[i]
            if d.dirty and not d.path.startswith("untitled:"):
                more.history_keep(d.path, d.text)
            d.nb_stale = False                                     # (a notebook's cells are read again from what is on disk)
            try:
                d.load()
            except (OSError, RuntimeError):
                return
            d.version += 1
            self._pending = getattr(self, "_pending", set()) | {i}
            self._lint.start()
            self._marks(d)
            self.textLoaded.emit(i)
            self._changed()

    def _unsaved_in(self, paths) -> str:
        """The name of an open tab among these files with changes not saved, or ""."""
        want = {str(Path(p).resolve()) for p in paths}
        d = next((d for d in self._docs if d.dirty and d.path in want), None)
        return Path(d.path).name if d else ""

    @Slot(str)
    def newFileIn(self, lang: str) -> None:
        """A new file in a language: named for it, started with a few lines of it (TEMPLATES), in the open folder
        (or Documents), and opened."""
        info = LANGS.get(lang)
        if not info:
            self.newUntitled()
            return
        folder = self._root or Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home())
        first = NEW_NAMES.get(lang) or ("untitled" + next((e for e in info[0] if e.startswith(".")), ".txt"))
        try:
            path = make_new(Path(folder), first, TEMPLATES.get(lang, ""))
        except OSError as e:
            self.said.emit(f"Couldn't make a file: {e.strerror or e}", True)
            return
        self._files_cache = None
        self._build_tree()
        self.openFile(str(path))

    def _get_languages(self) -> list:
        out = []
        for name, info in LANGS.items():
            if name in ("Diff", "Settings"):
                continue
            pack = LANG_PACKS.get(name, {})
            helper = next((a[0] for a in info[5] if which(a[0])), "") if info[5] else ""
            tools = all(which(t) for t in pack.get("tools", [])) if pack else True
            if name == "GDScript":                                     # Godot is both: there, or not
                helper = "Godot" if hb.godot_command() else ""
                tools = bool(helper)
            out.append({"name": name, "ext": next((e for e in info[0] if e.startswith(".")), info[0][0] if info[0] else ""),
                        "helper": helper, "hasHelper": bool(info[5]), "tools": tools, "canAdd": bool(pack) and (not tools or (bool(info[5]) and not helper)),
                        "adding": name in getattr(self, "_adding", set())})
        return out
    languages = Property("QVariantList", lambda self: self._get_languages(), notify=changed)

    @Slot(str)
    def addLanguage(self, lang: str) -> None:
        """Put in what a language needs (LANG_PACKS): Ubuntu's packages through the system's password prompt, then
        npm's helpers into Code's own tools folder. Its helper starts on the next file opened in it."""
        pack = LANG_PACKS.get(lang)
        if not pack or self._demo or lang in getattr(self, "_adding", set()):
            return
        self._adding = getattr(self, "_adding", set()) | {lang}
        self._changed()
        self.said.emit(f"Adding {lang}…" + (" The system may ask for your password." if pack.get("apt") else " This comes from Flathub and can take a few minutes."), False)

        def work():
            import sys as _sys
            _sys.path.insert(0, str(Path(__file__).resolve().parent))
            why = hb.install_pack(pack, self._installed)
            if not why and pack.get("npm"):
                npm = shutil.which("npm")
                if not npm:
                    why = "npm isn't there, so the helper couldn't be fetched."
                else:
                    try:
                        for group in pack["npm"]:
                            _install_npm_tools(npm, TOOLS_HOME, group)
                    except (OSError, subprocess.TimeoutExpired) as e:
                        why = f"The helper wasn't fetched ({e})."
            if not why and pack.get("dotnet"):              # .NET tools (csharp-ls) into Code's own tools folder, no password
                dotnet = shutil.which("dotnet")
                if not dotnet:
                    why = ".NET isn't there, so the helper couldn't be fetched."
                else:
                    try:
                        _install_csharp_ls(dotnet, TOOLS_HOME)
                    except (OSError, subprocess.TimeoutExpired) as e:
                        why = f"The helper wasn't fetched ({e})."
            self._lang_done.emit(lang, why)
        threading.Thread(target=work, daemon=True).start()

    _lang_done = Signal(str, str)

    def _language_added(self, lang: str, why: str) -> None:
        self._adding = getattr(self, "_adding", set()) - {lang}
        aliases = ("JavaScript", "TypeScript") if lang in ("JavaScript", "TypeScript") else ("HTML", "CSS", "JSON") if lang in ("HTML", "CSS", "JSON") else ()
        self._servers = {k: v for k, v in self._servers.items() if v is not None or k[1] not in (lang, *aliases)}
        self._changed()
        self.said.emit(why or f"{lang} is ready: suggestions, problems and go-to-definition work in its files now.", bool(why))
        if not why:
            for d in self._docs:
                if d.lang == lang:
                    self._lsp_open(d)

    @staticmethod
    def _installed(package: str) -> bool:
        try:
            done = subprocess.run(["dpkg-query", "-W", "-f=${Status}", package], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
            return "install ok installed" in done.stdout
        except (OSError, subprocess.TimeoutExpired):
            return False

    @Slot()
    def newUntitled(self) -> None:
        folder = self._root or Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home())
        try:
            path = make_new(Path(folder), "untitled.txt")
        except OSError as e:
            self.said.emit(f"Couldn't make a file: {e.strerror or e}", True)
            return
        self._files_cache = None
        self._build_tree()
        self.openFile(str(path))

    # ---------------------------------------------------------------- what QML sees
    def _tab(self, d: Doc) -> dict:
        cut = getattr(d, "cut", False)
        return {"path": d.path, "name": Path(d.path).name, "dirty": d.dirty, "lang": d.lang, "readOnly": d.read_only or cut, "why": d.why,
                "cut": cut, "longest": getattr(d, "longest", 0),
                "rel": os.path.relpath(d.path, self._root) if self._root and d.path.startswith(str(self._root)) else d.path, "vcs": self._vcs_note(d),
                "errors": sum(1 for p in d.problems if p["severity"] == 1), "binary": d.binary, "notebook": d.path.lower().endswith(".ipynb") and not d.binary}

    def _get_status(self) -> dict:
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        if not d:
            return {}
        ind, cfg = self._unit(d), self._config(d)
        server = self._server_note.get(d.lang, "")
        return {"lang": d.lang, "encoding": ("UTF-8" if d.encoding == "utf-8" else "UTF-16" if d.encoding.startswith("utf-16") else "Latin-1") + (" with BOM" if d.bom else ""),
                "eol": "CRLF" if d.crlf else "LF", "indent": "Tab" if ind == "\t" else f"Spaces: {len(ind)}", "indentText": ind,
                "tabWidth": self._tab_width(d), "config": bool(cfg.get("_file")),
                "server": server, "comment": LANGS.get(d.lang, LANGS["Text"])[1], "block": list(LANGS.get(d.lang, LANGS["Text"])[2] or [])}

    def _get_problems(self) -> list:
        out = []
        for i, d in enumerate(self._docs):
            for p in d.problems:
                out.append(dict(p, tab=i, name=Path(d.path).name, path=d.path))
        return sorted(out, key=lambda p: (p["severity"], p["name"], p["line"]))

    def _get_tabs(self) -> list:
        """The open tabs, worked out once each time something changes, not once for each place the window reads them."""
        if getattr(self, "_tabs_were", None) is None or self._tabs_were[0] != len(self._docs):
            self._tabs_were = (len(self._docs), [self._tab(d) for d in self._docs])
        return self._tabs_were[1]

    def _tabs_stale(self) -> None:
        self._tabs_were = None

    def _changed(self) -> None:
        """`changed`, with the tabs worked out again (the window reads them as it hears it: before any slot of ours)."""
        self._tabs_were = None
        self.changed.emit()

    tabs = Property("QVariantList", _get_tabs, notify=changed)
    current = Property(int, lambda self: self._at, notify=changed)
    tree = Property("QVariantList", lambda self: self._tree, notify=treeChanged)
    root = Property(str, lambda self: str(self._root) if self._root else "", notify=changed)
    rootName = Property(str, lambda self: self._root.name if self._root else "", notify=changed)
    recent = Property("QVariantList", lambda self: [{"path": r, "name": Path(r).name, "where": str(Path(r).parent).replace(str(Path.home()), "~")} for r in self._recent if Path(r).is_dir()], notify=changed)
    status = Property("QVariantMap", _get_status, notify=changed)
    problems = Property("QVariantList", _get_problems, notify=changed)
    branch = Property(str, lambda self: self._branch, notify=changed)
    isGit = Property(bool, lambda self: self._git, notify=changed)
    changes = Property("QVariantList", lambda self: self._changes, notify=changed)
    results = Property("QVariantList", lambda self: self._results, notify=searchDone)
    searching = Property(bool, lambda self: self._searching, notify=searchDone)
    replacing = Property("QVariantMap", lambda self: self._rep, notify=replaceChanged)
    size = Property(int, lambda self: self._size, notify=changed)
    wrap = Property(bool, lambda self: self._wrap, notify=changed)
    busy = Property(str, lambda self: self._busy, notify=changed)
    home = Property(str, lambda self: str(Path.home()), constant=True)
    debug = Property(QObject, lambda self: self._dbg, constant=True)
    build = Property(QObject, lambda self: self._build, constant=True)
    game = Property(QObject, lambda self: self._game, constant=True)
    decks = Property(QObject, lambda self: self._decks, constant=True)
    studio = Property(QObject, lambda self: self._studio, constant=True)
    bugs = Property(QObject, lambda self: self._bugs, constant=True)
    shader = Property(QObject, lambda self: self._shader, constant=True)
    scenes = Property(QObject, lambda self: self._scenes, constant=True)

    def _get_ship(self):
        """Shipping (huginn_shipping.py): the Ship sheet's side, made the first time it's opened."""
        if getattr(self, "_ship", None) is None:
            import huginn_shipping
            self._ship = huginn_shipping.Shipping(lambda: str(self._root) if self._root else "", self._demo, self)
        return self._ship

    ship = Property(QObject, _get_ship, constant=True)
    project = Property(QObject, lambda self: self._project, constant=True)

    # ---------------------------------------------------------------- build tasks and the tools they need
    askUnreal = Signal()                     # a task needs to know where Unreal Engine is: the window asks for its folder
    askShip = Signal()                       # "Ship to Steam or itch.io…": the window opens its Ship sheet (ShipSheet.qml)
    askDeck = Signal()                       # "Steam Deck…": the window opens its Steam Deck sheet
    askStudio = Signal()                     # "Studio Setup…": the window shows the studio's checklist
    _tools_done = Signal(str, str)

    def _built(self, tid: str, code: int) -> None:
        """A task finished: what it made may be new files, and a fresh compile_commands.json is what clangd reads."""
        self._files_cache = None
        self._soon.start()
        if code != 0 and self._build.task_group() == "run" and not self._build.was_stopped():
            self.crashCheck(self._build.output())             # the game crashed: a crash report, and Forge at its line
        waiting, self._after_build = getattr(self, "_after_build", None), None
        if waiting and waiting[0] == tid:
            if code == 0:
                self._launch(waiting[1])
            else:
                self.said.emit("The task before debugging failed, so the debugger wasn't started.", True)
        if code == 0 and tid in ("ue:clangd", "cmake:configure", "cmake:build") and self._root:
            made = next((p for p in (self._root / "compile_commands.json", self._root / "build" / "compile_commands.json") if p.is_file()), None)
            link = self._root / "compile_commands.json"
            if made and made != link and not link.exists():
                try:
                    link.symlink_to(made.relative_to(self._root))        # (clangd looks beside the sources)
                except OSError:
                    pass
            for lang in ("C", "C++"):
                c = self._servers.pop((self._root, lang), None)          # start clangd again so it reads the new list
                if c and c.alive:
                    c.proc.kill()
            for d in self._docs:
                if d.lang in ("C", "C++"):
                    self._lsp_open(d)

    def _tools_wanted(self, what: str) -> None:
        if what == "unreal":
            self.askUnreal.emit()
        elif what == "ship":
            self._get_ship().refresh()
            self.askShip.emit()
        elif what == "deck":
            self._decks.checkAll()
            self.askDeck.emit()
        elif what == "studio":
            self._studio.reopen()
            self.askStudio.emit()
        else:
            self.addTools(what)

    @Slot(str)
    def addTools(self, name: str) -> None:
        """Put in one of the tool packs a game project needs (huginn_build.TOOL_PACKS)."""
        pack = hb.TOOL_PACKS.get(name)
        adding = getattr(self, "_adding", set())
        if not pack or self._demo or name in adding:
            return
        self._adding = adding | {name}
        self._changed()
        self.said.emit(f"Adding {name}…" + (" The system may ask for your password." if pack.get("apt") else " This comes from Flathub and can take a few minutes."), False)

        def work():
            self._tools_done.emit(name, hb.install_pack(pack, self._installed))
        threading.Thread(target=work, daemon=True).start()

    def _tools_added(self, name: str, why: str) -> None:
        self._adding = getattr(self, "_adding", set()) - {name}
        self._servers = {k: v for k, v in self._servers.items() if v is not None}        # helpers that weren't there may be now
        self._build.refresh()
        self._changed()
        self.said.emit(why or f"{name} is ready.", bool(why))

    addingTools = Property("QVariantList", lambda self: sorted(getattr(self, "_adding", set())), notify=changed)
    minimap = Property(bool, lambda self: self._minimap, notify=changed)
    resultsTitle = Property(str, lambda self: self._results_title, notify=searchDone)

    @Slot(int, result="QVariantMap")
    def marksOf(self, i: int) -> dict:
        if not 0 <= i < len(self._docs):
            return {}
        return {str(k): v for k, v in self._docs[i].marks.items()}

    @Slot(int, result="QVariantList")
    def problemsOf(self, i: int) -> list:
        return self._docs[i].problems if 0 <= i < len(self._docs) else []

    @Slot(int)
    def setSize(self, n: int) -> None:
        self._set_user("editor.fontSize", max(9, min(32, n)))
        self._keep()
        self._changed()

    @Slot(bool)
    def setWrap(self, on: bool) -> None:
        self._set_user("editor.wordWrap", "on" if on else "off")
        self._keep()
        self._changed()

    @Slot(int, "QVariantMap")
    def style(self, i: int, payload) -> None:
        """Called by tab i's editor: colour its text as its language, in the theme's colours."""
        payload = dict(payload)
        doc_obj, colours = payload.get("doc"), dict(payload.get("colours") or {})
        if not 0 <= i < len(self._docs) or doc_obj is None:
            return
        d = self._docs[i]
        qdoc = doc_obj.textDocument()
        old = getattr(d, "styler", None)
        scope, rules = self._tm_scope(d.lang, d.path, d.text[:400]), self._tm_rules()
        look = (d.lang, scope, getattr(self, "_tm_gen", 0), id(rules), tuple(sorted((str(k), str(v)) for k, v in colours.items())))
        if old is not None and getattr(d, "styled", None) == look and d.qdoc is qdoc:
            try:
                if old.document() is not None:                # coloured so already: doing it again would lay a long file out again
                    return
            except RuntimeError:
                pass
        if old is not None:
            old.setDocument(None)
        d.styled = look
        d.qdoc_owner = doc_obj                                # (kept: Python's handle on the document lasts only as long as this one)
        # Colouring a line tells the document's layout, which then goes over every line after it: line by line through
        # a long file that's many seconds (20,000 lines: a minute). So the layout waits while all of it is coloured,
        # then lays the whole text out once. (Text set after this is coloured as it arrives, in one go.)
        # A long file is shown at once and coloured a slice at a time after, from the top (colouring 100,000 lines first
        # would hold the window for seconds more).
        grammar = self._grammars().tokenizer(scope) if scope else None
        # (a grammar colours some 5,000 lines a second: past a screenful or two the rest comes a slice at a time)
        lazy = len(d.text) > (60_000 if grammar else self.LAZY) or d.text.count("\n") > (1500 if grammar else 8000)
        paused = qdoc.blockCount() > 200
        if paused:
            size = qdoc.pageSize()
            qdoc.setPageSize(QSizeF(0, 0))
        d.styler = CodeStyler(qdoc, d.lang, colours, lazy=lazy, grammar=grammar, rules=rules)
        if paused:
            d.styler.rehighlight()
            qdoc.setPageSize(size)
        self._track(d, qdoc)

    LAZY = 400_000                                            # characters (or 8,000 lines): coloured after it's shown, a slice at a time

    @Slot("QVariantMap")
    def styleCell(self, payload) -> None:
        """Colour a notebook cell's text (its own small document) as a language."""
        payload = dict(payload)
        doc_obj, colours, lang = payload.get("doc"), dict(payload.get("colours") or {}), str(payload.get("lang") or "Python")
        if doc_obj is None or lang not in LANGS:
            return
        td = doc_obj.textDocument()
        key = id(td)
        stylers = self.__dict__.setdefault("_cell_stylers", {})
        old = stylers.pop(key, None)
        if old is not None:
            try:
                old.setDocument(None)
            except RuntimeError:
                pass
        scope = self._tm_scope(lang)
        stylers[key] = CodeStyler(td, lang, colours, grammar=self._grammars().tokenizer(scope) if scope else None, rules=self._tm_rules())
        td.destroyed.connect(lambda *_a, k=key: stylers.pop(k, None))

    # ---------------------------------------------------------------- finding things
    def _files_of(self, root) -> list:
        found = list_files(root) if root else []
        return [f for f in found if not vsc.is_excluded(f, self._hide)] if self._hide else found

    def _active_files(self) -> list:
        """The working folder's files, each named from the folder."""
        if self._files_cache is None:
            self._files_cache = self._files_of(self._root)
        return self._files_cache

    def _all_files(self) -> list:
        """Every file quick open and search can name: the folder's, or in a workspace each folder's under its name
        ("engine/src/a.c")."""
        if len(self._roots) < 2:
            return self._active_files()
        if getattr(self, "_space_cache", None) is None or self._files_cache is None:
            self._space_cache = [f"{name}/{f}" for name, root in self._root_names().items() for f in (self._active_files() if root == self._root else self._files_of(root))]
        return self._space_cache

    # ---------------------------------------------------------------- a workspace: several folders open at once
    # One of them is the working folder: Git, Build, Run, the debugger, tasks and the project's settings are its.
    # It follows the file you are in. The Files list shows them all; quick open and search look in them all.
    def _root_names(self) -> dict:
        """{the name a folder goes by: the folder}; two folders of one name get their parent's name too."""
        out = {}
        for r in self._roots:
            name = r.name or str(r)
            if name in out or sum(1 for x in self._roots if x.name == r.name) > 1:
                name = f"{r.parent.name}-{r.name}" if r.parent.name else name
            while name in out:
                name += "-"
            out[name] = r
        return out

    def _abs(self, rel: str) -> Path:
        """A file as quick open and search name it, as a full path."""
        if len(self._roots) > 1:
            head, _, rest = rel.partition("/")
            root = self._root_names().get(head)
            if root is not None:
                return root / rest
        return self._root / rel

    def _name_of(self, path: str) -> str:
        """A full path as quick open and search name it."""
        if len(self._roots) > 1:
            for name, root in self._root_names().items():
                if path.startswith(str(root) + os.sep):
                    return f"{name}/{os.path.relpath(path, root)}"
        return os.path.relpath(path, self._root) if self._root else path

    def _follow(self, path: str) -> None:
        """Make the workspace folder a file lives in the working folder (the deepest one, if they nest)."""
        if len(self._roots) > 1:
            inside = [r for r in self._roots if path.startswith(str(r) + os.sep)]
            if inside:
                self._set_active(max(inside, key=lambda r: len(str(r))))

    def _set_active(self, root: Path) -> None:
        if root == self._root or root not in self._roots:
            return
        if self._dbg.active or self._build.running:                # (what is running belongs to the folder it was started in)
            return
        self._root = root
        if not self._demo:
            self._studio.refresh()
        self._files_cache = None
        self._read_project()
        self._box_found()
        self._build_tree()
        self.refreshGit()
        self._build.set_root(root)
        self._game.set_root(root)
        self._scenes.look()
        self._changed()

    def _get_folders(self) -> list:
        names = self._root_names()
        return [{"path": str(r), "name": n, "active": r == self._root} for n, r in names.items()] if len(self._roots) > 1 else []
    folders = Property("QVariantList", _get_folders, notify=changed)
    workspaceFile = Property(str, lambda self: self._space_file, notify=changed)

    @Slot(str, result=str)
    def addFolder(self, path: str) -> str:
        """Add a folder beside the open one: the two (or more) are a workspace. "" when added, else why not."""
        if not path.strip():
            return ""
        folder = Path(path)                                   # (exactly as chosen: a name can end in a space)
        try:
            folder = folder.resolve()
        except (OSError, RuntimeError):
            return "That folder isn't there."
        if not folder.is_dir():
            return "That folder isn't there."
        if not self._root:
            self.openFolder(str(folder))
            return ""
        if self._remote_of()[0] or self._remote_of(folder)[0]:
            return "A folder on another computer is opened on its own."
        if folder in self._roots:
            return "That folder is already in the workspace."
        if len(self._roots) >= 16:
            return "A workspace holds up to 16 folders."
        self._roots = (self._roots or [self._root]) + [folder]
        self._space_cache = None
        self._build_tree()
        self._keep()
        self._changed()
        return ""

    @Slot(str, result=str)
    def removeFolder(self, path: str) -> str:
        """Take a folder out of the workspace (its files stay where they are). "" when done, else why not."""
        folder = next((r for r in self._roots if str(r) == path), None)
        if folder is None or len(self._roots) < 2:
            return "That folder isn't one of the workspace's."
        others = [r for r in self._roots if r != folder]
        own = lambda d: d.path.startswith(str(folder) + os.sep) and not any(d.path.startswith(str(o) + os.sep) and len(str(o)) > len(str(folder)) for o in others)      # noqa: E731
        if any(d.dirty for d in self._docs if own(d)):
            return "Save or close its changed files first."
        if (self._dbg.active or self._build.running) and folder == self._root:
            return "Something is running in that folder. Stop it first."
        was_first = folder == self._roots[0]
        for i in reversed([i for i, d in enumerate(self._docs) if own(d)]):
            self.close(i, True)
        if was_first and isinstance(self._state.get("spaces"), dict):
            self._state["spaces"].pop(str(folder), None)
        self._roots = others
        self._shut_roots.discard(path)
        self._space_cache = None
        if folder == self._root:
            self._set_active(others[0])
        self._build_tree()
        self._keep()
        self._changed()
        return ""

    @Slot(str, result=str)
    def saveWorkspace(self, path: str) -> str:
        """Write the workspace as a .code-workspace file (VS Code's own), folders named from where the file is when
        they are beside or under it. "" when written, else why not. The path is the Save window's: that very file was
        asked about, so a name Forge couldn't open again is refused, never changed into another file's."""
        if len(self._roots) < 2:
            return "One folder isn't a workspace: add another first."
        target = Path(path)
        if target.suffix != ".code-workspace":
            return "A workspace file's name ends in .code-workspace. Save it again with that ending."
        rows = []
        for r in self._roots:
            try:
                rel = os.path.relpath(r, target.parent)
            except ValueError:
                rel = str(r)
            rows.append({"path": rel if not rel.startswith(".." + os.sep + "..") else str(r)})
        old = vsc.load_jsonc(target) if target.is_file() else None
        data = dict(old if isinstance(old, dict) else {}, folders=rows)
        data.setdefault("settings", dict(self._space) if self._space else {})
        try:
            import huginn_store
            huginn_store.write_json(target, data, mode=None, indent=4, trailing_newline=True, preserve_mode=True)
        except OSError as err:
            return f"Couldn't write {target.name}: {err.strerror or err}"
        self._space_file = str(target)
        self._changed()
        return ""

    # ---------------------------------------------------------------- another computer, over SSH
    def _remote_of(self, root=None) -> tuple:
        """(the remote, its mount) when this folder is one mounted from another computer, else (None, None)."""
        root = root if root is not None else self._root
        known = self._state.get("remotes") if isinstance(self._state.get("remotes"), dict) else {}
        if root:
            for mount, remote in known.items():
                if isinstance(remote, dict) and (str(root) == mount or str(root).startswith(mount + "/")):
                    return remote, mount
        return None, None

    def _get_remote(self) -> dict:
        remote, mount = self._remote_of()
        return dict(remote, mount=mount, connected=hr.is_mounted(mount)) if remote else {}
    remote = Property("QVariantMap", _get_remote, notify=changed)

    def _get_remote_hosts(self) -> list:
        known = self._state.get("remotes") if isinstance(self._state.get("remotes"), dict) else {}
        recent = [r["label"] for r in known.values() if isinstance(r, dict) and r.get("label")]
        return recent[-8:][::-1] + [h for h in hr.config_hosts() if h not in recent]
    remoteHosts = Property("QVariantList", _get_remote_hosts, notify=changed)

    @Slot(str, result=str)
    def remoteConnect(self, target: str) -> str:
        """Open a folder on another computer. Returns "" when it's under way (or already open), else why not. The
        mount line is typed into the terminal, where ssh asks for whatever it needs; Code opens the folder when it
        appears."""
        try:
            remote = hr.parse_target(target)
        except ValueError as err:
            return str(err)
        missing = hr.tools_missing()
        if missing:
            return f"This needs {' and '.join(missing)} (the {'openssh-client and sshfs' if len(missing) > 1 else 'sshfs' if missing == ['sshfs'] else 'openssh-client'} package)."
        if any(d.dirty for d in self._docs):
            return "Save or close your changed files first."
        mount = hr.mount_point(remote)
        self._state.setdefault("remotes", {})[str(mount)] = remote
        self._keep()
        if hr.is_mounted(mount):
            self.openFolder(str(mount))
            return ""
        if self._demo:
            self.said.emit(f"Would connect to {remote['label']}.", False)
            return ""
        term = self._get_term()
        if term is None:
            return "The terminal couldn't be opened, and that is where the connection is made."
        getattr(term, "type_when_ready", term._send)((hr.mount_command(remote, mount) + "\r").encode())
        self._remote_wait, self._remote_tries = str(mount), 0
        self._remote_poll.start()
        self.said.emit(f"Connecting to {remote['spec']}… Answer in the terminal if it asks for a password.", False)
        return ""

    def _remote_check(self) -> None:
        mount = getattr(self, "_remote_wait", "")
        self._remote_tries = getattr(self, "_remote_tries", 0) + 1
        if mount and hr.is_mounted(mount):
            self._remote_poll.stop()
            self._remote_wait = ""
            self.openFolder(mount)
            self.said.emit("Connected. Run and Build happen on that computer; the terminal here is still this one.", False)
        elif not mount or self._remote_tries > 180:
            self._remote_poll.stop()
            if mount:
                self.said.emit("The connection wasn't made. The terminal shows what ssh said.", True)

    @Slot()
    def remoteDisconnect(self) -> None:
        remote, mount = self._remote_of()
        if not remote:
            return
        if any(d.dirty for d in self._docs):
            self.said.emit("Save or close your changed files first.", True)
            return
        self.closeFolder()
        try:
            done = subprocess.run(hr.unmount_command(mount), capture_output=True, text=True, timeout=20)
            self.said.emit(f"Disconnected from {remote['spec']}." if done.returncode == 0 else f"Couldn't disconnect: {(done.stderr or '').strip()[:160]}", done.returncode != 0)
        except (OSError, subprocess.SubprocessError) as err:
            self.said.emit(f"Couldn't disconnect: {err}", True)

    @Slot()
    def remoteShell(self) -> None:
        """A shell on the other computer, in the project's folder, in the terminal below."""
        remote, _ = self._remote_of()
        term = self._get_term() if remote else None
        if term is not None:
            getattr(term, "type_when_ready", term._send)((hr.shell_command(remote) + "\r").encode())

    # ---------------------------------------------------------------- notebooks (.ipynb): cells over the file's own text
    # The file's text stays what is saved, undone-to and compared; the cells are a way to see and change it. A change
    # to a cell is kept in the cells first and written into the text a moment later (and always before a save).
    nbChanged = Signal(int)

    def _nb(self, i: int) -> tuple:
        """(the document, its cells) for a notebook tab; the cells are None when the text isn't a notebook."""
        if not 0 <= i < len(self._docs) or not self._docs[i].path.lower().endswith(".ipynb"):
            return None, None
        d = self._docs[i]
        if getattr(d, "nb_stale", False) or (getattr(d, "nb", None) is not None and getattr(d, "nb_text", None) == d.text):
            return d, d.nb
        try:
            d.nb, d.nb_why = nbk.parse(d.text), ""
        except ValueError as err:
            d.nb, d.nb_why = None, str(err)
        d.nb_text, d.nb_stale = d.text, False
        return d, d.nb

    def _nb_flush(self, d) -> None:
        """Write the cells into the document's text, if they have changed since."""
        if getattr(d, "nb_stale", False) and getattr(d, "nb", None) is not None and d in self._docs:
            d.nb_stale = False
            text = nbk.dump(d.nb)
            d.nb_text = text
            self.edit(self._docs.index(d), text)
            d.nb_text = d.text

    def _nb_flush_all(self) -> None:
        for d in list(self._docs):
            self._nb_flush(d)

    def _nb_touch(self, d, tell: bool = True) -> None:
        d.nb_stale = True
        self._nb_later.start()
        if tell:
            self._nb_dirty_tabs.add(d.path)
            self._nb_tell.start()

    def _nb_told(self) -> None:
        paths, self._nb_dirty_tabs = self._nb_dirty_tabs, set()
        for i, d in enumerate(self._docs):
            if d.path in paths:
                self.nbChanged.emit(i)

    def _nb_end(self, path: str) -> None:
        k = self._kernels.pop(path, None)
        if k is not None:
            k.stop()
            k.deleteLater()

    def _nb_quit(self) -> None:
        self._nb_flush_all()
        for path in list(self._kernels):
            self._nb_end(path)

    def _nb_cell(self, d, cell_id: str):
        return next((c for c in d.nb["cells"] if c["id"] == cell_id), None) if getattr(d, "nb", None) else None

    @Slot(int, result="QVariantMap")
    def notebook(self, i: int) -> dict:
        """What the window draws for a notebook tab."""
        d, nb = self._nb(i)
        if d is None:
            return {"ok": False, "why": "", "cells": []}
        if nb is None:
            return {"ok": False, "why": d.nb_why, "cells": []}
        k = self._kernels.get(d.path)
        running, queued = (k.running, k.queued) if k else ("", [])
        return {"ok": True, "why": "", "busy": bool(running), "alive": bool(k and k.alive), "python": (k.about.get("python", "") if k else ""),
                "cells": [{"id": c["id"], "kind": c["kind"], "source": c["source"], "count": c["count"] or 0, "outputs": nbk.shown(c["outputs"]),
                           "state": "running" if c["id"] == running else "queued" if c["id"] in queued else ""} for c in nb["cells"]]}

    @Slot(int)
    def nbFlush(self, i: int) -> None:
        if 0 <= i < len(self._docs):
            self._nb_flush(self._docs[i])

    @Slot(int, str, str)
    def nbSetSource(self, i: int, cell_id: str, text: str) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and c["source"] != text:
            c["source"] = text.replace("\r\n", "\n").replace("\r", "\n")
            self._nb_touch(d, tell=False)                          # (the window already shows what was typed)

    @Slot(int, int, str, result=str)
    def nbAdd(self, i: int, at: int, kind: str) -> str:
        """A new cell at a place (past the end: last). Returns its id."""
        d, nb = self._nb(i)
        if not nb or d.read_only:
            return ""
        c = nbk.new_cell(kind)
        nb["cells"].insert(max(0, min(at, len(nb["cells"]))), c)
        self._nb_touch(d)
        return c["id"]

    @Slot(int, str)
    def nbRemove(self, i: int, cell_id: str) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and not d.read_only:
            nb["cells"].remove(c)
            if not nb["cells"]:
                nb["cells"].append(nbk.new_cell())
            self._nb_touch(d)

    @Slot(int, str, int)
    def nbMove(self, i: int, cell_id: str, by: int) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and not d.read_only:
            at = nb["cells"].index(c)
            to = max(0, min(len(nb["cells"]) - 1, at + by))
            if to != at:
                nb["cells"].insert(to, nb["cells"].pop(at))
                self._nb_touch(d)

    @Slot(int, str, str)
    def nbKind(self, i: int, cell_id: str, kind: str) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and kind in nbk.KINDS and c["kind"] != kind and not d.read_only:
            c.update(kind=kind, outputs=[], count=None)
            self._nb_touch(d)

    def _nb_kernel(self, d):
        k = self._kernels.get(d.path)
        if k is None:
            folder = str(Path(d.path).parent) if not d.path.startswith("untitled:") else str(self._root or Path.home())
            k = self._kernels[d.path] = nbk.Kernel(folder, parent=self)
            k.said.connect(lambda msg, path=d.path: self._nb_said(path, msg))
            k.idle.connect(lambda path=d.path: self._nb_dirty_tabs.add(path) or self._nb_tell.start())
            k.gone.connect(lambda why, path=d.path: (self._nb_dirty_tabs.add(path), self._nb_tell.start(), self.said.emit(why, True) if why and "couldn't be started" in why else None))
        return k

    def _nb_said(self, path: str, msg: dict) -> None:
        d = next((x for x in self._docs if x.path == path), None)
        c = self._nb_cell(d, str(msg.get("id", ""))) if d is not None else None
        if c is None:
            return
        if msg.get("type") == "done":
            if msg.get("count"):
                c["count"] = msg["count"]
        else:
            nbk.add_output(c, msg)
        self._nb_touch(d)

    @Slot(int, str)
    def nbRun(self, i: int, cell_id: str) -> None:
        """Run a cell: its old output goes, and what it prints, its last line's value and its figures come under it."""
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is None or c["kind"] != "code" or self._demo:
            return
        k = self._nb_kernel(d)
        if c["id"] == k.running or c["id"] in k.queued:
            return
        c["outputs"], c["count"] = [], None
        why = nbk.not_python(c["source"])
        if why:
            nbk.add_output(c, {"type": "error", "ename": "NotPython", "evalue": why, "traceback": [why]})
        elif c["source"].strip():
            k.run(c["id"], c["source"])
        self._nb_touch(d)

    @Slot(int)
    def nbRunAll(self, i: int) -> None:
        d, nb = self._nb(i)
        for c in (nb["cells"] if nb else []):
            if c["kind"] == "code":
                self.nbRun(i, c["id"])

    @Slot(int)
    def nbInterrupt(self, i: int) -> None:
        d, _nb = self._nb(i)
        if d is not None and d.path in self._kernels:
            self._kernels[d.path].interrupt()
            self._nb_touch(d)

    @Slot(int)
    def nbRestart(self, i: int) -> None:
        """End the notebook's Python: every name is forgotten; the outputs stay until cells are run again."""
        d, _nb = self._nb(i)
        if d is not None:
            self._nb_end(d.path)
            self._nb_dirty_tabs.add(d.path)
            self._nb_tell.start()

    @Slot(int)
    def nbClear(self, i: int) -> None:
        d, nb = self._nb(i)
        if nb and not d.read_only:
            for c in nb["cells"]:
                c["outputs"], c["count"] = [], None
            self._nb_touch(d)

    # ---------------------------------------------------------------- a dev container (.devcontainer/devcontainer.json)
    def _place(self) -> tuple:
        """(the door, what is behind it, the folder here) when the project runs somewhere else: huginn_remote and a
        computer reached over SSH, or huginn_container and a started dev container. Else (None, None, None)."""
        remote, mount = self._remote_of()
        if remote:
            return hr, remote, mount
        if self._box and self._root and self._box.get("root") == str(self._root):
            return hc, self._box, str(self._root)
        return None, None, None

    def _place_paths(self) -> tuple:
        """Two functions for the debugger: a file's path here as it is there, and back."""
        door, what, mount = self._place()
        if not what:
            return None
        home = ""
        if door is hr and not hr.remote_root(what).startswith("/"):  # the folder there is named from the home folder: ask once where that is
            key = what["spec"]
            if key not in self._home_there:
                code, out = hr.probe(what, "pwd")
                self._home_there[key] = out.splitlines()[-1] if code == 0 and out.startswith("/") else ""
            home = self._home_there[key]

        def there(path: str) -> str:
            p = door.to_remote(what, mount, path)
            if home and p != path and not p.startswith("/"):
                return home if p == "." else f"{home}/{p}"
            return p

        def here(path: str) -> str:
            if home and (path == home or path.startswith(home + "/")):
                return door.to_local(what, mount, path[len(home) + 1:]) if path != home else mount
            return door.to_local(what, mount, path)
        return there, here

    def _get_container(self) -> dict:
        root = self._root
        path = hc.find_config(root) if root and not self._remote_of()[0] else None
        if path is None:
            return {"has": False}
        try:
            stamp = (str(path), path.stat().st_mtime_ns)
        except OSError:
            return {"has": False}
        if getattr(self, "_box_seen", (None,))[0] != stamp:              # (read again only when the file changes: this is asked for often)
            seen = {"has": True, "file": str(path), "engine": hc.engine(), "title": "", "asks": [], "problem": ""}
            try:
                cfg = hc.read(root)
                seen.update(title=cfg["title"], asks=hc.asks(cfg), workspace=cfg["workspace"], compose=cfg["kind"] == "compose", features=len(cfg["features"]))
                if cfg["kind"] == "compose" and seen["engine"] and not hc.compose_argv(seen["engine"]):
                    seen["problem"] = ("This project's container is started with Docker Compose, which isn't installed for " + seen["engine"].title()
                                       + (": the docker-compose-v2 package (in App Store) adds it." if seen["engine"] == "docker" else ": the podman-compose package (in App Store) adds it."))
            except ValueError as err:
                seen["problem"] = str(err)
            if not seen["engine"] and not seen["problem"]:
                seen["problem"] = "Containers need Docker or Podman. Podman is the simple one (the podman package, in App Store): it needs no background service."
            self._box_seen = (stamp, seen)
        return dict(self._box_seen[1], running=bool(self._box and self._box.get("root") == str(root)), starting=self._box_poll.isActive())
    container = Property("QVariantMap", _get_container, notify=changed)

    def _box_found(self) -> None:
        """When a folder opens: is its container already running (started earlier, or by another program)?"""
        self._box = None
        root, eng = self._root, hc.engine()
        if not root or not eng or self._demo or hc.find_config(root) is None or self._remote_of()[0]:
            return
        try:
            cfg = hc.read(root)
        except ValueError:
            return
        box = hc.where(eng, cfg)
        if hc.state(box) == "running":
            self._box = box

    @Slot(result=str)
    def containerOpen(self) -> str:
        """Start the project's container (building its image first when it has a Dockerfile) and work inside it.
        The lines are typed into the terminal, where the engine shows what it is doing. "" when under way."""
        root = self._root
        if not root:
            return "Open the project's folder first."
        try:
            cfg = hc.read(root)
        except ValueError as err:
            return str(err)
        eng = hc.engine()
        if not eng:
            return "Containers need Docker or Podman (the podman package is the simple one)."
        if self._demo:
            self.said.emit(f"Would start the container “{cfg['title']}” with {eng}.", False)
            return ""
        box = hc.where(eng, cfg)
        now = hc.state(box)
        if now == "running":
            self._box = box
            self._changed()
            return ""
        term = self._get_term()
        if term is None:
            return "The terminal couldn't be opened, and that is where the container is started."
        send = getattr(term, "type_when_ready", term._send)
        status = hc.status_file(root)
        try:
            status.parent.mkdir(parents=True, exist_ok=True)
            status.unlink(missing_ok=True)
        except OSError:
            status = None
        for line in hc.start_lines(eng, cfg, exists=now == "stopped", status=status):
            send((line + "\r").encode())
        self._box_cfg, self._box_tries, self._box_status = box, 0, status
        self._box_poll.start()
        self._changed()
        return ""

    def _box_check(self) -> None:
        box = self._box_cfg
        self._box_tries += 1
        ended = None
        try:
            status = getattr(self, "_box_status", None)
            ended = int(status.read_text().strip() or "1") if status is not None and status.is_file() else None
        except (OSError, ValueError):
            ended = 1
        if box and ended not in (None, 0):                           # the build or the start failed: say so now, not after a long wait
            self._box_poll.stop()
            self._box_cfg = None
            self._changed()
            self.said.emit("The container didn't start. The terminal shows what the engine said.", True)
            return
        if box and ended is None and self._box_tries % 4:           # (still building: the engine is asked only now and then)
            return
        if box and hc.state(box) == "running":
            self._box_poll.stop()
            self._box, self._box_cfg = box, None
            self._changed()
            self.said.emit(f"Working in the container “{box['label']}”. Run, Build and the debugger happen inside it; the terminal here is still this computer (Container: Open a Shell for one inside).", False)
        elif not box or self._box_tries > 1200:                      # (a first image can take a long while to fetch)
            self._box_poll.stop()
            self._box_cfg = None
            self._changed()

    @Slot(bool)
    def containerStop(self, remove: bool = False) -> None:
        """Stop the container (its files are the project's own and stay). With `remove`, it is thrown away too, so
        the next start builds it afresh."""
        box = self._box or self._box_cfg
        self._box_poll.stop()
        if box is None and self._root and hc.engine():
            try:
                box = hc.where(hc.engine(), hc.read(self._root))
            except ValueError:
                box = None
        self._box = self._box_cfg = None
        self._changed()
        if box is None or self._demo:
            return
        if self._dbg.active:
            self._dbg.stop()
        proc = QProcess(self)
        proc.finished.connect(lambda code, _s, b=box, p=proc: (self.said.emit((f"The container “{b['label']}” was removed." if remove else f"The container “{b['label']}” was stopped.") if code == 0
                                                                                     else "The engine couldn't stop the container.", code != 0), p.deleteLater()))
        proc.errorOccurred.connect(lambda _e, p=proc: p.deleteLater())
        cmd = hc.stop_command(box, remove)
        proc.start(cmd[0], cmd[1:])

    @Slot()
    def containerShell(self) -> None:
        """A shell inside the container, in the terminal below."""
        term = self._get_term() if self._box else None
        if term is not None:
            getattr(term, "type_when_ready", term._send)((hc.shell_command(self._box) + "\r").encode())

    # ---------------------------------------------------------------- what Visual Studio Code left in the project
    def _read_project(self) -> None:
        """.vscode/settings.json (a .code-workspace file's settings under it), the project's snippets and its debug
        configurations. Read when the folder opens and again when one of those files is saved."""
        root = self._root
        self._proj = dict(getattr(self, "_space", None) or {}, **vsc.settings(root)) if root else {}
        self._apply_settings()
        more.EXTRA_SNIPPETS.clear()
        for layer in (self._ext_data()["snippets"], self._state.get("snippets") if isinstance(self._state.get("snippets"), dict) else {}, vsc.project_snippets(root, LANGS) if root else {}):
            for lang, rows in layer.items():
                if isinstance(rows, dict):
                    more.EXTRA_SNIPPETS.setdefault(lang, {}).update({k: tuple(v) for k, v in rows.items() if isinstance(v, (list, tuple)) and len(v) == 2})
        self._launch_list = vsc.launches(root, self._vs_vars()) if root else []
        self._files_cache = None

    def _vs_vars(self) -> dict:
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        return vsc.variables(self._root or Path.home(), d.path if d else "", 0)

    def _get_launches(self) -> list:
        chosen = (self._state.get("launch") or {}).get(str(self._root), "") if self._root else ""
        first = next((c["name"] for c in self._launch_list if c["name"] == chosen and c["kind"]), "") or next((c["name"] for c in self._launch_list if c["kind"]), "")
        return [{"name": c["name"], "ok": bool(c["kind"]), "why": c["why"], "chosen": c["name"] == first} for c in self._launch_list]
    launches = Property("QVariantList", _get_launches, notify=changed)

    @Slot(str)
    def startLaunch(self, name: str) -> None:
        """Debug with one of the project's .vscode/launch.json configurations (and make it the one F5 uses)."""
        if self._dbg.active or not self._root:
            return
        self._launch_list = vsc.launches(self._root, self._vs_vars())      # ${file} is the file in front now
        cfg = next((c for c in self._launch_list if c["name"] == name), None)
        if cfg is None:
            return
        if not cfg["kind"]:
            self.said.emit(f"“{name}” can't be started here: {cfg['why']}.", True)
            return
        lc = cfg.get("launch") or {}
        shown = " ".join([str(lc.get("program") or lc.get("module") or lc.get("pid") or cfg.get("kind"))] + [shlex.quote(str(a)) for a in lc.get("args") or []])
        if lc.get("env"):
            shown += "   (with " + ", ".join(f"{k}={v}" for k, v in list(lc["env"].items())[:6]) + ")"
        if not self._trusted(f"This project's launch entry “{name}” (.vscode/launch.json)", shown, lambda: self.startLaunch(name)):
            return
        self._state.setdefault("launch", {})[str(self._root)] = name
        self._keep()
        if not self._save_first():
            return
        before = cfg["before"] and next((t for t in self._build.tasks if t["name"] == cfg["before"] and t["command"]), None)
        if before and not self._demo:
            self._after_build = (before["id"], cfg)                        # (its preLaunchTask first; debugging follows if it works)
            self._build.run(before["id"])
            self.said.emit(f"Running “{before['name']}” first…", False)
            return
        self._launch(cfg)

    # ---------------------------------------------------------------- attaching to a running program
    askAttach = Signal(str)                              # the window shows the list of running programs (for this launch.json entry, or "")

    @Slot(str, result="QVariantList")
    def runningPrograms(self, like: str) -> list:
        """The user's running programs, the ones matching what was typed (a name, part of the command, a number)."""
        like = like.strip().lower()
        rows = hd.processes()
        return [r for r in rows if not like or like in r["name"].lower() or like in r["command"].lower() or like == str(r["pid"])][:200]

    attachNote = Property(str, lambda self: hd.ptrace_note(), constant=True)

    @Slot(result=str)
    def godotAttachNote(self) -> str:
        if not self._root:
            return "Open a Godot project first."
        setting = hd.godot_server_setting(self._root)
        return (f"Keep Debug Server Open is saved as {setting}. " + hd.GODOT_ATTACH_HELP
                + " If the game starts paused, press F5 once after attaching.")

    @Slot()
    def attachGodot(self) -> None:
        # Godot decides which game is connected. DAP attach takes no PID.
        if self._dbg.active:
            return
        if not self._root:
            self.said.emit("Open a Godot project first.", True)
            return
        try:
            argv, launch, name = hd.godot_for(self._root, reachable=(lambda h, p: True) if self._demo else hd.port_open)
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit("Would attach to the game connected to Godot’s editor.", False)
            return
        args = {key: launch[key] for key in ("type", "name", "project")}
        args["request"] = "attach"
        self._dbg.start(argv, args, name, str(self._root), "attach", "the game connected to Godot’s editor")

    @Slot(int, str)
    def attachTo(self, pid: int, config: str = "") -> None:
        """Join a running program with the debugger: Python programs with debugpy, the rest with GDB. With a
        launch.json entry's name, that entry's settings (its path mappings, its program) are used."""
        if self._dbg.active:
            return
        row = next((r for r in hd.processes(4000) if r["pid"] == pid), None)
        if row is None:
            self.said.emit("That program isn't running any more.", True)
            return
        cfg = next((c for c in self._launch_list if c["name"] == config), None) if config else None
        if not cfg and row["kind"] == "godot":
            self.attachGodot()
            return
        kind = {"python-attach": "python", "gdb-attach": "native"}.get(cfg["kind"], row["kind"]) if cfg else row["kind"]
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
        except OSError:
            exe = ""
        try:
            argv, args, name = hd.attach_for(kind, pid=pid, program=(cfg["launch"]["program"] if cfg else "") or (exe if kind == "native" else ""),
                                             mappings=cfg["launch"]["mappings"] if cfg else ())
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would attach to {row['name']} ({pid}) with {name}.", False)
            return
        self._dbg.start(argv, args, name, str(self._root or Path.home()), "attach", f"{row['name']} ({pid})")

    def _attach(self, cfg: dict) -> None:
        """A launch.json entry that joins a running program."""
        a = cfg["launch"]
        if a["pick"]:
            self.askAttach.emit(cfg["name"])
            return
        if a["pid"]:
            self.attachTo(a["pid"], cfg["name"])
            return
        try:
            argv, args, name = hd.attach_for("python" if cfg["kind"] == "python-attach" else "native", host=a["host"], port=a["port"], program=a["program"], mappings=a["mappings"])
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would attach to {a['host'] or '127.0.0.1'}:{a['port']} with {name}.", False)
            return
        self._dbg.start(argv, args, name, str(self._root or Path.home()), "attach", f"{a['host'] or '127.0.0.1'}:{a['port']}")

    def _launch(self, cfg: dict) -> None:
        if cfg["kind"].endswith("-attach"):
            self._attach(cfg)
            return
        launch, root = dict(cfg["launch"]), self._root or Path.home()
        try:
            if cfg["kind"] == "python":
                python = launch.pop("python", "python3")
                if not hd.has_debugpy(python):
                    raise ValueError("Debugging Python needs debugpy (the python3-debugpy package).")
                argv, name = [python, "-m", "debugpy.adapter"], "debugpy"
            elif cfg["kind"] == "csharp":
                self._debug_csharp(root, launch=launch)
                return
            else:
                if not Path(launch["program"]).is_file():
                    raise ValueError(f"The program {launch['program']} isn't there. Build first.")
                argv, launch, name = hd.native_for(launch["program"], Path(launch.get("cwd") or root), "lldb" if cfg["kind"] == "lldb" else "gdb",
                                                   launch.get("args") or [], launch.get("env") or None, launch.get("stopAtBeginningOfMainSubprogram", False))
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would debug “{cfg['name']}” with {name}.", False)
            return
        self._debug_start(argv, launch, name, str(launch.get("cwd") or root))

    @Slot(str, result="QVariantList")
    def quickOpen(self, query: str) -> list:
        files = self._all_files()
        q = query.strip().replace(" ", "")
        if not q:
            recent = [self._name_of(d.path) for d in self._docs if self._root and d.path.startswith(tuple(str(r) for r in (self._roots or [self._root])))]
            rest = [f for f in files if f not in recent]
            return [{"rel": f, "name": Path(f).name, "where": str(Path(f).parent) if str(Path(f).parent) != "." else ""} for f in (recent + rest)[:60]]
        scored = []
        for f in files:
            s = fuzzy(q, f)
            if s >= 0:
                scored.append((s, f))
        scored.sort(key=lambda x: (-x[0], len(x[1])))
        return [{"rel": f, "name": Path(f).name, "where": str(Path(f).parent) if str(Path(f).parent) != "." else ""} for _, f in scored[:60]]

    @Slot(str, int, int)
    def openRel(self, rel: str, line: int = -1, col: int = 0) -> None:
        if Path(rel).is_absolute():
            self.openFile(rel, True, line, col)
        elif self._root:
            self.openFile(str(self._abs(rel)), True, line, col)

    @Slot(str, str, bool, bool)
    def setSearchScope(self, include: str, exclude: str, open_only: bool, preserve: bool) -> None:
        """What the project search looks in (files to include and to exclude, as VS Code writes them; only the open
        files), and whether Replace All keeps each match's case (Preserve Case)."""
        self._scope = {"include": scope_globs(include), "exclude": scope_globs(exclude), "open": bool(open_only), "preserve": bool(preserve)}

    def _open_hits(self, pattern, word: bool, only=None) -> dict:
        """The open files' own text searched (unsaved changes included): {path: hits}. `only`: those paths alone."""
        out = {}
        for d in self._docs:
            if d.binary or not d.path or (only is not None and d.path not in only):
                continue
            rel = self._name_of(d.path)
            sc = getattr(self, "_scope", {})
            if not in_scope(rel, sc.get("include") or [], sc.get("exclude") or []):
                continue
            out[d.path] = search_text(d.text, rel, pattern, word)
        return out

    @Slot(str, bool, bool, bool)
    def search(self, query: str, case: bool, regex: bool, word: bool) -> None:
        self._query = query
        self._asked = asking = (query, case, regex, word)
        self._results_title, self._searched = "", {}
        if not self._root or not query.strip():
            self._results, self._searching = [], False
            self.searchDone.emit()
            return
        if regex:
            try:
                re.compile(query)
            except re.error:
                self._results, self._searching = [{"path": "", "line": -1, "col": 0, "length": 0, "text": "That pattern isn't valid."}], False
                self.searchDone.emit()
                return
        self._searching = True
        self.searchDone.emit()
        root, asked = self._root, query
        tops = list(self._root_names().items()) if len(self._roots) > 1 else []
        sc = getattr(self, "_scope", None) or {}
        inc, exc = sc.get("include") or [], sc.get("exclude") or []
        try:
            pattern = re.compile(query if regex else re.escape(query), 0 if case else re.I)
        except re.error:
            pattern = None
        # the open files are searched as they are in their tabs, unsaved changes and all: their text taken now
        dirty = {d.path for d in self._docs if d.dirty and not d.binary and d.path}
        if sc.get("open") and pattern is not None:
            found = self._open_hits(pattern, word)
            self._results = [h for p in sorted(found) for h in found[p]][:2000]
            self._searching = False
            self._results_title = f"{len(self._results)} match{'' if len(self._results) == 1 else 'es'} in the open files"
            self.searchDone.emit()
            return
        mine = self._open_hits(pattern, word, dirty) if pattern is not None else {}
        names = {self._name_of(p): p for p in mine}

        def go():
            began = time.time_ns()
            if tops:                                               # a workspace: every folder, each file named under its folder
                hits = []
                for name, top in tops:
                    found = search_files(top, asked, case, regex, word, include=inc, exclude=exc)
                    hits += [dict(h, path=f"{name}/{h['path']}") for h in found if not (self._hide and vsc.is_excluded(h["path"], self._hide))]
            else:
                hits = search_files(root, asked, case, regex, word, include=inc, exclude=exc)
                if self._hide:
                    hits = [h for h in hits if not vsc.is_excluded(h["path"], self._hide)]
            if mine:                                               # a file changed in its tab: its own text's matches, not the disk's
                hits = [h for h in hits if h["path"] not in names]
                for rel in sorted(names):
                    hits += mine[names[rel]]
                order = {}
                for h in hits:
                    order.setdefault(h["path"], len(order))
                hits.sort(key=lambda h: (order[h["path"]], h["line"], h["col"]))
            stamps, at = {}, dict(tops)
            for rel in {h["path"] for h in hits} - set(names):     # each file as it was when it was searched, for Replace All
                head, _, rest = rel.partition("/")
                try:
                    st = os.stat(at[head] / rest if tops else root / rel)
                    stamps[rel] = None if began <= st.st_ctime_ns <= time.time_ns() else file_stamp(st)      # (changed during the search)
                except (OSError, KeyError):
                    stamps[rel] = None

            def done():
                if asking is not self._asked:                 # (asked again since: the same words in another folder, say)
                    return
                self._results, self._searching, self._searched = hits, False, stamps
                self.searchDone.emit()
            self._back.emit(done)
        threading.Thread(target=go, daemon=True).start()

    # ---------------------------------------------------------------- Replace All in the project
    # Two goes in the background, one at a time: looking (every file read, the places counted), then, once the window has
    # asked, working (each file saved whole or not at all). Stopping is between files, never inside one.
    def _replace_at(self, phase: str, done: int = 0, total: int = 0, name: str = "") -> None:
        self._rep = {"phase": phase, "done": done, "total": total, "name": name}
        self.replaceChanged.emit()

    def _replace_start(self, phase: str, total: int, work) -> None:
        self._rep_stop, self._rep_said = threading.Event(), 0.0
        self._replace_at(phase, 0, total)
        self._rep_thread = threading.Thread(target=work, args=(self._rep_stop,), daemon=True)
        self._rep_thread.start()

    def _replace_step(self, stop, phase: str, done: int, total: int, name: str) -> None:
        """From the worker: how far it is, a few times a second."""
        now = time.monotonic()
        if done and now - self._rep_said < 0.1:
            return
        self._rep_said = now
        self._back.emit(lambda: self._replace_at(phase, done, total, name) if self._rep["phase"] == phase and stop is self._rep_stop else None)

    @Slot(str, str, bool, bool, bool, result=str)
    def replacePreview(self, query: str, replacement: str, case: bool, regex: bool, word: bool) -> str:
        """Work out what replacing in every file the last search found would do, changing nothing; replaceReady has the
        answer, for the window to ask first. Returns why it can't start, or ""."""
        if self._rep["phase"]:
            return "A replace is already running."
        if self._searching:
            return "The search is still going. Try again when it's done."
        self._rep_plan = None
        if not self._root or not query:
            return "There's nothing to replace."
        try:
            pat = re.compile((r"\b" if word else "") + (query if regex else re.escape(query)) + (r"\b" if word else ""), 0 if case else re.I)
        except re.error:
            return "That pattern isn't one Forge can read."
        keep_case = (getattr(self, "_scope", None) or {}).get("preserve")
        files = [(rel, self._abs(rel)) for rel in sorted({h["path"] for h in self._results if h.get("path")})]
        tabs = {d.path: (d, d.text) for d in self._docs}
        roots, searched, capped, asked = list(self._roots or [self._root]), self._searched, len(self._results) >= 2000, (query, case, regex, word)

        def edits_of(text: str) -> list:
            edits = []
            for m in pat.finditer(text):
                new = m.expand(replacement) if regex else replacement
                new = same_case(m.group(0), new) if keep_case else new
                if m.end() > m.start() and new != m.group(0):
                    edits.append([m.start(), m.end(), new])
            return edits

        def look(stop):
            plan, skipped, seen, why = [], [], set(), ""
            try:
                tops = [r.resolve() for r in roots]
                for n, (rel, path) in enumerate(files):
                    if stop.is_set():
                        break
                    self._replace_step(stop, "looking", n, len(files), rel)
                    try:
                        real = path.resolve()
                        if str(real) in seen:                 # (the same file reached twice, through a link)
                            continue
                        seen.add(str(real))
                        item = {"name": rel, "path": str(real), "doc": None}
                        if str(real) in tabs:
                            d, text = tabs[str(real)]
                            if d.binary or d.read_only:
                                raise LeftAlone(d.why or "It can't be changed here.")
                            item.update(doc=d, text=text, edits=edits_of(text))
                            if not item["edits"]:
                                raise LeftAlone("There's nothing to replace in it.")
                            item["places"] = len(item["edits"])
                        else:
                            if not any(real.is_relative_to(t) for t in tops):
                                raise LeftAlone("It's outside the open folder" + (", through a link." if path.is_relative_to(roots[0]) else "."))
                            item["stamp"] = searched[rel] if rel in searched else file_stamp(os.lstat(real))
                            item["places"] = replace_in_file(str(real), item["stamp"], edits_of, False)
                        plan.append(item)
                    except (re.error, IndexError):
                        why = "That replacement names a group the pattern doesn't have."
                        break
                    except LeftAlone as err:
                        skipped.append((rel, str(err)))
                    except Exception as err:                  # noqa: BLE001  (one file's trouble is told, and the rest go on)
                        skipped.append((rel, f"It couldn't be read: {getattr(err, 'strerror', None) or err}."))
            except Exception as err:                          # noqa: BLE001  (the window is always told it ended)
                why = f"Couldn't look through the files: {err}"

            def done():
                self._replace_at("")
                if why or stop.is_set():
                    self.said.emit(why or "Stopped. Nothing was changed.", bool(why))
                elif not plan:
                    if skipped:
                        self.replaceDone.emit(self._replace_report([], [], skipped, [], False))
                    else:
                        self.said.emit("Nothing to replace.", False)
                else:
                    self._rep_plan = (plan, skipped, edits_of, asked, self._root)
                    self.replaceReady.emit({"places": sum(x["places"] for x in plan), "files": len(plan), "closed": sum(1 for x in plan if x["doc"] is None),
                                            "skipped": len(skipped), "capped": capped, "names": [Path(x["path"]).name for x in plan[:6]]})
            self._back.emit(done)
        self._replace_start("looking", len(files), look)
        return ""

    @Slot(result=str)
    def replaceAll(self) -> str:
        """Do what replaceReady told of. Open files change in their tab, as one step Ctrl+Z undoes, and their language server
        hears it; the others are saved, with what they held kept in their earlier versions. A file that isn't as it was
        when it was searched is left alone. replaceDone says what became of each. Returns why it can't start, or ""."""
        if self._rep["phase"]:
            return "A replace is already running."
        if self._rep_plan is None:
            return "There's nothing to replace."
        (plan, skipped, edits_of, asked, root), self._rep_plan = self._rep_plan, None

        def in_tab(item: dict, stop) -> bool:
            """Change an open file in its tab, on the window's own thread. False: stopped before it was done."""
            why, ready = ["It couldn't be changed in its tab."], threading.Event()

            def edit():
                if stop.is_set():                             # (only the window's thread sets it: never half way through this)
                    return
                try:
                    i = next((n for n, d in enumerate(self._docs) if d is item["doc"]), -1)
                    if i < 0 or self._docs[i].text != item["text"]:
                        why[0] = "Its tab was closed." if i < 0 else "It changed in its tab meanwhile."
                    else:
                        self._edit_text(i, item["edits"])
                        why.clear()
                finally:
                    ready.set()
            self._back.emit(edit)
            while not ready.wait(0.05):
                if stop.is_set() and not ready.is_set():
                    return False
            if why:
                raise LeftAlone(why[0])
            return True

        def work(stop):
            changed, failed, left, rest = [], [], list(skipped), []
            for n, item in enumerate(plan):
                if not stop.is_set():
                    self._replace_step(stop, "working", n, len(plan), item["name"])
                    try:
                        if item["doc"] is not None:
                            if in_tab(item, stop):
                                changed.append((item["name"], item["places"], True))
                                continue
                        elif any(d.path == item["path"] for d in list(self._docs)):
                            raise LeftAlone("It was opened in a tab meanwhile.")
                        else:
                            changed.append((item["name"], replace_in_file(item["path"], item["stamp"], edits_of, True), False))
                            continue
                    except LeftAlone as err:
                        left.append((item["name"], str(err)))
                        continue
                    except PermissionError:
                        failed.append((item["name"], "It couldn't be saved: you don't have permission to make files in its folder."))
                        continue
                    except Exception as err:                  # noqa: BLE001  (one file's trouble is told, and the rest go on)
                        failed.append((item["name"], f"It couldn't be saved: {getattr(err, 'strerror', None) or err}."))
                        continue
                rest.append((item["name"], ""))
            report = self._replace_report(changed, failed, left, rest, stop.is_set())
            self._rep_told = report                           # (until the window has it: leaving() keeps it for next time)

            def done():
                self._rep_told = None
                self._replace_at("")
                self._changed()
                self._soon.start()                            # (a file opened just as it was saved is read again)
                if self._asked == asked and self._root == root and not self._searching:
                    self.search(*asked)
                self.replaceDone.emit(report)
            self._back.emit(done)
        self._replace_start("working", len(plan), work)
        return ""

    @Slot()
    def replaceStop(self) -> None:
        """Stop after the file it's on."""
        self._rep_stop.set()

    @staticmethod
    def _replace_report(changed: list, failed: list, skipped: list, rest: list, stopped: bool) -> dict:
        def some(n, what):
            return f"{n:,} {what}{'' if n == 1 else 's'}"
        rows = []
        for group, files in (("Not changed: something went wrong", failed), ("Left as they were", skipped), ("Not reached", rest),
                             ("Changed in their tab, not saved yet", [(n, some(k, "place")) for n, k, tab in changed if tab]),
                             ("Changed and saved", [(n, some(k, "place")) for n, k, tab in changed if not tab])):
            rows += [{"group": f"{group} ({len(files)})", "name": name, "note": note} for name, note in files]
        title = f"Replaced {some(sum(k for _n, k, _t in changed), 'place')} in {some(len(changed), 'file')}" if changed else "Nothing was replaced"
        text = ("It was stopped part-way. " if stopped and rest else "") + (
            "Every file is exactly as it was." if not changed else "Every file was changed." if not (failed or skipped or rest) else
            "The files under the other headings are exactly as they were.")
        if any(not tab for _n, _k, tab in changed):
            text += " What the saved files held before is in their earlier versions."
        return {"title": title, "text": text, "rows": rows}

    SYMBOL_SHAPES = {"Python": r"^\s*(?:async\s+)?(def|class)\s+(\w+)", "JavaScript": r"^\s*(?:export\s+)?(?:async\s+)?(function|class)\s+(\w+)",
                     "TypeScript": r"^\s*(?:export\s+)?(?:async\s+)?(function|class|interface|type|enum)\s+(\w+)", "Go": r"^(func|type)\s+(?:\([^)]*\)\s*)?(\w+)",
                     "Rust": r"^\s*(?:pub\s+)?(fn|struct|enum|trait|impl|mod)\s+(\w+)", "C": r"^(\w[\w\s\*]*?)\s+\**(\w+)\s*\([^;]*$", "C++": r"^(\w[\w\s\*:<>]*?)\s+\**([\w:~]+)\s*\([^;]*$",
                     "Shell": r"^\s*(function\s+)?(\w+)\s*\(\)", "Markdown": r"^(#{1,6})\s+(.+)", "QML": r"^\s*(function|property\s+\w+|signal)\s+(\w+)", "Java": r"^\s*(?:public|private|protected)?\s*(?:static\s+)?(class|interface|enum|void|\w+)\s+(\w+)\s*[({]",
                     # the game engines' languages: Godot's scripts and shaders, C# (Godot .NET, and any), GLSL and HLSL, Lua
                     "GDScript": r"^\s*(?:static\s+)?(func|class|class_name|signal|enum)\s+(\w+)",
                     "C#": r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|override|virtual|abstract|sealed|partial|async|readonly|unsafe|new|extern)\s+)*"
                           r"(?!return\b|new\b|else\b|if\b|while\b|for\b|foreach\b|switch\b|using\b|throw\b|await\b|yield\b|var\b|case\b|lock\b|catch\b)"
                           r"(class|struct|interface|enum|record|[\w<>\[\],.?]+)\s+(\w+)\s*(?:<[^>]*>)?\s*[({:]",
                     "Godot Shader": r"^\s*(?!return\b|else\b|if\b|while\b|for\b|switch\b)(\w+)\s+(\w+)\s*\([^;]*$",
                     "GLSL": r"^\s*(?!return\b|else\b|if\b|while\b|for\b|switch\b|layout\b)(\w+)\s+(\w+)\s*\([^;]*$",
                     "HLSL": r"^\s*(?!return\b|else\b|if\b|while\b|for\b|switch\b)(\w+)\s+(\w+)\s*\([^;]*$",
                     "Lua": r"^\s*(?:local\s+)?(function)\s+([\w.:]+)"}
    TYPE_WORDS = {"class", "struct", "interface", "enum", "record", "func", "class_name", "signal", "function", "def", "fn", "trait", "impl", "mod", "type", "heading"}

    @Slot(int, result="QVariantList")
    def symbols(self, i: int) -> list:
        """Functions, classes and headings in tab i, found by their shape (the language server's list when it has one)."""
        if not 0 <= i < len(self._docs):
            return []
        return self._symbols_of(self._docs[i].text, self._docs[i].lang)[:500]

    # ---------------------------------------------------------------- Go to Symbol in the Project (Ctrl+T)
    projectSymbolsReady = Signal()
    SYMBOL_FILES = 8000                                       # files read for it, at most
    SYMBOL_BYTES = 2 * 1024 * 1024                            # a file bigger than this is left out (generated, or data)

    @Slot(str, result="QVariantList")
    def projectSymbols(self, query: str) -> list:
        """Functions, classes, signals and the rest across the project's files, matched as you type. The list is made
        in the background the first time (and again after a minute, when asked), keeping each file's symbols until
        the file changes; the files open here count as they are now, saved or not."""
        if self._root is None:
            return []
        if getattr(self, "_psyms", None) is None or time.monotonic() - getattr(self, "_psyms_at", 0) > 60:
            self._index_symbols()
        items = list(getattr(self, "_psyms", None) or [])
        opened = {d.path: d for d in self._docs}
        if opened:
            items = [it for it in items if it["path"] not in opened]
            for d in self._docs:
                if d.path and self._root and d.lang in self.SYMBOL_SHAPES:
                    rel = self._name_of(d.path)
                    items += [{"name": x["name"], "kind": x["kind"], "rel": rel, "path": d.path, "line": x["line"]} for x in self._symbols_of(d.text, d.lang)]
        return rank_symbols(query, items)

    symbolsBusy = Property(bool, lambda self: bool(getattr(self, "_psyms_busy", False)), notify=projectSymbolsReady)

    def _index_symbols(self) -> None:
        if getattr(self, "_psyms_busy", False):
            return
        self._psyms_busy, self._psyms_at = True, time.monotonic()
        cache = dict(getattr(self, "_psyms_cache", {}))
        tops = self._root_names() if len(self._roots) >= 2 else {"": self._root}

        def work():
            absolute = {}
            for name, top in tops.items():
                for f in list_files(Path(top)):
                    absolute[f"{name}/{f}" if name else f] = str(Path(top) / f)
            out, keep, seen = [], {}, 0
            for rel in absolute:
                lang = language_of(rel)
                if lang not in self.SYMBOL_SHAPES or lang == "Markdown":
                    continue
                path = absolute[rel]
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if st.st_size > self.SYMBOL_BYTES:
                    continue
                seen += 1
                if seen > self.SYMBOL_FILES:
                    break
                key = (path, st.st_mtime_ns, st.st_size)
                got = cache.get(key)
                if got is None:
                    try:
                        with open(path, encoding="utf-8", errors="replace") as f:
                            text = f.read()
                    except OSError:
                        continue
                    got = [(x["name"], x["kind"], x["line"]) for x in self._symbols_of(text, language_of(path, text[:4000]))]
                keep[key] = got
                out += [{"name": n, "kind": k, "rel": rel, "path": path, "line": ln} for n, k, ln in got]

            def land():
                self._psyms, self._psyms_cache, self._psyms_busy = out, keep, False
                self.projectSymbolsReady.emit()
            self._back.emit(land)
        threading.Thread(target=work, daemon=True).start()

    @classmethod
    def _symbols_of(cls, text: str, lang: str) -> list:
        pat = cls.SYMBOL_SHAPES.get(lang)
        if not pat:
            return []
        rx, out = re.compile(pat), []
        for n, line in enumerate(text.split("\n")):
            m = rx.match(line)
            if m:
                kind = m.group(1).strip()
                if lang in ("C#", "Godot Shader", "GLSL", "HLSL") and kind not in cls.TYPE_WORDS:
                    kind = "property" if lang == "C#" and "(" not in m.group(0) else "function"   # (before the name: the type it gives)
                out.append({"name": m.group(2).strip(), "kind": "heading" if lang == "Markdown" else kind.split()[0], "line": n, "depth": (len(line) - len(line.lstrip())) // 4 if lang != "Markdown" else len(kind) - 1})
        return out                                            # (all of them: breadcrumbs and sticky lines need the 501st too)

    # ---------------------------------------------------------------- a big file's outline and folds, worked out beside the window
    FAR = 300_000                                             # characters: past this, they're worked out in another thread
    _far_done = Signal(object)                                # (doc, what, version, result), from that thread to this one
    farDone = Signal(int)                                     # tab: something worked out beside it is ready (the window asks again)

    def _far(self, d: Doc, what: str, fn, now: bool = False):
        """What fn(text) gives for d's text now: at once for an ordinary file (or when something you did needs it
        now); for a big one the last answer serves (none, at first) while the new one is worked out in another thread,
        and the window is told when it's ready, so it never waits on a long file."""
        got = getattr(d, "far_" + what, None)
        if got is not None and got[0] == d.version:
            return got[1]
        if len(d.text) < self.FAR or now:
            res = fn(d.text)
            setattr(d, "far_" + what, (d.version, res))
            return res
        if time.monotonic() - getattr(d, "changed_at", 0) < 0.6:  # typing: worked out in the next pause, not while keys come
            if not getattr(d, "far_poke", False):
                d.far_poke = True
                QTimer.singleShot(700, lambda d=d: self._far_poke(d))
            return got[1] if got else []
        busy = d.__dict__.setdefault("far_busy", {})
        if what in busy:
            busy[what] = fn                                   # (asked again meanwhile: once more after this one)
            return got[1] if got else []
        busy[what] = None
        version, text = d.version, d.text

        def work():
            try:
                res = fn(text)
            except Exception:                                  # (whatever goes wrong there, the window carries on)
                res = None
            self._far_done.emit((d, what, version, res))
        threading.Thread(target=work, daemon=True).start()
        return got[1] if got else []

    def _far_poke(self, d: Doc) -> None:
        d.far_poke = False
        if d in self._docs:
            self.farDone.emit(self._docs.index(d))               # (the window asks again: now, or after the next pause)

    def _far_back(self, pack) -> None:
        d, what, version, res = pack
        again = getattr(d, "far_busy", {}).pop(what, None)
        if res is not None:
            setattr(d, "far_" + what, (version, res))
        if d in self._docs:
            if again is not None and version != d.version:
                self._far(d, what, again)
            elif res is not None:
                self.farDone.emit(self._docs.index(d))

    def _scoped_for(self, i: int) -> list:
        d = self._docs[i]
        lang = d.lang
        return self._far(d, "scoped", lambda text: more.scopes(text, self._symbols_of(text, lang)))

    # ---------------------------------------------------------------- Git
    @Slot()
    @staticmethod
    def _git_status(root: Path):
        """Git's status of a folder (only the asking: safe on a worker thread): ("no", None, None) when it isn't a
        repository, ("ok", branch, changes) when it is, or None when git couldn't be asked."""
        try:
            out = git(root, "status", "--porcelain=v1", "-b", "-z", "--untracked-files=all", timeout=15)
            if out.returncode != 0:
                return ("no", None, None)
            branch, changes = parse_status(out.stdout)
            top = git(root, "rev-parse", "--show-toplevel", timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        prefix = os.path.relpath(root, top) if top else "."
        if prefix != ".":                                     # the project is a folder inside a bigger repository
            changes = [dict(c, path=c["path"][len(prefix) + 1:]) for c in changes if c["path"].startswith(prefix + "/")]
        return ("ok", branch, changes)

    def _git_far(self) -> None:
        """refreshGit's asking on a worker thread (after something changed on disk): the window never waits for Git."""
        if self._demo or not self._root or not shutil.which("git") or getattr(self, "_git_asking", False):
            return
        self._git_asking, root = True, self._root

        def work():
            got = self._git_status(root)

            def back():
                self._git_asking = False
                if self._root == root and got is not None:
                    self.refreshGit(got)
            self._back.emit(back)
        threading.Thread(target=work, daemon=True).start()

    def refreshGit(self, got=None) -> None:
        if self._demo:
            return
        if not self._root or not shutil.which("git"):
            self._git, self._branch, self._changes, self._repos = False, "", [], []
            return
        got = got or self._git_status(self._root)
        if got is None:
            return
        if got[0] != "ok":
            self._git, self._branch, self._changes = False, "", []
            self._repos = self._other_repos()
            self._build_tree()
            self._vcs_refresh(network=False)                      # (Perforce, maybe)
            self._changed()
            return
        branch, changes = got[1], got[2]
        self._git, self._branch, self._changes = True, branch.split("...")[0].replace("No commits yet on ", ""), changes
        self._ahead = branch
        self._repos = self._other_repos()
        self._build_tree()
        self._vcs_refresh(network=False)
        self._changed()

    def _status_of(self, folder: Path):
        """(branch, changes) of the repository a folder is in, its paths from the folder; None when it isn't in one."""
        try:
            out = git(folder, "status", "--porcelain=v1", "-b", "-z", "--untracked-files=all", timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode != 0:
            return None
        branch, changes = parse_status(out.stdout)
        top = git(folder, "rev-parse", "--show-toplevel", timeout=5).stdout.strip()
        prefix = os.path.relpath(folder, top) if top else "."
        if prefix != ".":
            changes = [dict(c, path=c["path"][len(prefix) + 1:]) for c in changes if c["path"].startswith(prefix + "/")]
        return branch.split("...")[0].replace("No commits yet on ", ""), changes

    def _other_repos(self) -> list:
        """A workspace's folders and their Git, all at once: the working folder's from what was just read, the
        others' asked of Git here. ([] for a single folder.)"""
        if len(self._roots) < 2 or self._demo:
            return []
        out = []
        for name, r in self._root_names().items():
            if r == self._root:
                got = (self._branch, self._changes) if self._git else None
            else:
                got = self._status_of(r)
            out.append({"path": str(r), "name": name, "active": r == self._root, "isGit": got is not None, "branch": got[0] if got else "",
                        "count": len(got[1]) if got else 0, "staged": sum(1 for c in got[1] if c["staged"]) if got else 0, "changes": got[1] if got else []})
        return out
    repos = Property("QVariantList", lambda self: [{k: v for k, v in r.items() if k != "changes"} for r in getattr(self, "_repos", [])], notify=changed)

    def _marks(self, d: Doc) -> None:
        """The gutter's marks for d: what differs from the last commit. From the committed text when Git has it (so they
        follow your typing), from `git diff` for a very long file, all "add" for a file Git doesn't know yet."""
        d.marks, d.head, d.found = {}, None, (None, [])
        if self._demo or not self._root or not shutil.which("git") or d.binary or not any(d.path.startswith(str(r) + os.sep) for r in (self._roots or [self._root])):
            return
        folder, name = Path(d.path).parent, Path(d.path).name
        try:
            if not d.wide:
                was = subprocess.run(["git", "-C", str(folder), "show", "HEAD:./" + name], capture_output=True, timeout=10,
                                     env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"))
                if was.returncode == 0 and len(was.stdout) <= TEXT_LIMIT and b"\0" not in was.stdout[:8192]:
                    raw = was.stdout[3:] if was.stdout.startswith(b"\xef\xbb\xbf") else was.stdout
                    d.head = raw.decode(d.encoding, "replace").replace("\r\n", "\n").replace("\r", "\n")
            if d.head is not None and max(d.head.count("\n"), d.text.count("\n")) < more.CHANGES_LIMIT:
                d.marks = more.change_marks(self._found(d), d.text.count("\n") + 1)
                return
            out = git(folder, "diff", "-U0", "--no-color", "--no-ext-diff", "HEAD", "--", name, timeout=10)
            if out.returncode == 0:
                d.marks = parse_hunks(out.stdout)
            tracked = git(folder, "ls-files", "--error-unmatch", "--", name, timeout=5)
            if tracked.returncode != 0 and git(folder, "rev-parse", timeout=5).returncode == 0:
                d.marks = {n: "add" for n in range(d.text.count("\n") + 1)}
        except (OSError, subprocess.SubprocessError):
            pass

    def _found(self, d: Doc) -> list:
        """What differs between d and its committed text (worked out once per text)."""
        if d.head is None:
            return []
        if d.found[0] is not d.text:
            d.found = (d.text, more.changes(d.head, d.text))
        return d.found[1]

    def _live_marks(self) -> None:
        moved = False
        for d in self._docs:
            if d.head is not None and d.found[0] is not d.text and max(d.head.count("\n"), d.text.count("\n")) < more.CHANGES_LIMIT:
                marks = more.change_marks(self._found(d), d.text.count("\n") + 1)
                moved, d.marks = moved or marks != d.marks, marks
        if moved:
            self._changed()

    @Slot(int, int, int, result=int)
    def changeNear(self, i: int, line: int, way: int) -> int:
        """The line of the next (way 1) or previous (-1) change from `line`, going round at the ends; -1 when there are none."""
        if not 0 <= i < len(self._docs):
            return -1
        d = self._docs[i]
        found = self._found(d)
        starts = sorted({c["a"] for c in found}) if found else sorted(n for n in d.marks if n - 1 not in d.marks)
        if not starts:
            return -1
        here = next((c["a"] for c in found if c["a"] <= line < max(c["b"], c["a"] + 1)), line)
        if way >= 0:
            return next((n for n in starts if n > here), starts[0])
        return next((n for n in reversed(starts) if n < here), starts[-1])

    @Slot(int, int, result="QVariantMap")
    def putBack(self, i: int, line: int) -> dict:
        """The change on `line`, undone: {at, end, text} for the editor to put the committed lines back (so it can be undone
        there); {} when that line hasn't changed."""
        if not 0 <= i < len(self._docs):
            return {}
        d = self._docs[i]
        c = more.change_at(self._found(d), line)
        if not c or d.read_only:
            return {}
        s, e, text = more.put_back(d.text, c)
        return {"at": more.u16(d.text, s), "end": more.u16(d.text, e), "text": text, "line": min(c["a"], d.text.count("\n"))}

    @Slot(int, int, int, str, result="QVariantMap")
    def lineEdit(self, i: int, a: int, b: int, how: str) -> dict:
        """A whole-line command (more.LINE_EDITS) on the selection a..b of tab i, as one replacement for the editor to make:
        {at, end, text, a, b}; {} when there's nothing to do."""
        if not 0 <= i < len(self._docs):
            return {}
        d = self._docs[i]
        if d.read_only or d.binary:
            return {}
        t = d.text
        got = more.line_edit(t, more.from16(t, a), more.from16(t, b), how)
        if not got:
            return {}
        s, e, new, sa, sb = got
        after = t[:s] + new + t[e:]
        return {"at": more.u16(t, s), "end": more.u16(t, e), "text": new, "a": more.u16(after, sa), "b": more.u16(after, sb)}

    # ---------------------------------------------------------------- unsaved work, kept
    @staticmethod
    def _stash_file(path: str) -> Path:
        import hashlib
        return UNSAVED / (hashlib.sha1(path.encode("utf-8", "surrogateescape")).hexdigest()[:24] + ".json")

    def _stash_now(self) -> None:
        """Every changed document's text put by (and a saved one's taken away), so a quit, a crash or a power cut loses nothing."""
        if self._demo:
            return
        import hashlib
        for d in self._docs:
            if d.dirty and not d.binary and not d.read_only and len(d.text) <= STASH_LIMIT:
                if d.stashed is d.text:
                    continue
                try:
                    UNSAVED.mkdir(parents=True, exist_ok=True)
                    os.chmod(UNSAVED, 0o700)
                    f = self._stash_file(d.path)
                    if getattr(d, "saved_sha", (None,))[0] is not d.saved:
                        d.saved_sha = (d.saved, hashlib.sha1(d.saved.encode("utf-8", "surrogatepass")).hexdigest())
                    import huginn_store
                    huginn_store.write_json(f, {"path": d.path, "text": d.text, "base": d.saved_sha[1], "at": time.time()}, mode=0o600, ensure_ascii=True)
                    d.stashed = d.text
                except (OSError, ValueError):
                    pass
            elif d.stashed is not None:
                self._stash_drop(d)

    def _stash_drop(self, d: Doc) -> None:
        d.stashed = None
        try:
            self._stash_file(d.path).unlink(missing_ok=True)
        except OSError:
            pass

    def _stash_apply(self, d: Doc) -> None:
        """Opening a file whose unsaved changes were put by: they come back, as unsaved changes."""
        if self._demo:
            return
        f = self._stash_file(d.path)
        try:
            if not f.is_file():
                return
            data = json.loads(f.read_text(encoding="utf-8", errors="surrogatepass"))
            text, base = data["text"], str(data.get("base", ""))
            if data.get("path") != d.path or not isinstance(text, str) or len(text) > STASH_LIMIT:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            try:
                f.unlink(missing_ok=True)                     # not something Code wrote: it goes
            except OSError:
                pass
            return
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if d.binary or d.read_only:
            return
        if text == d.text:
            self._stash_drop(d)
            return
        import hashlib
        moved = base != hashlib.sha1(d.saved.encode("utf-8", "surrogatepass")).hexdigest()
        d.text = d.stashed = text
        if moved:
            d.mtime = -1.0                                    # the file changed on disk meanwhile: saving asks before replacing it
        self._brought.append((Path(d.path).name, moved))
        self._tell.start()

    def _tell_brought(self) -> None:
        got, self._brought = self._brought, []
        if not got:
            return
        what = f"your unsaved changes to {got[0][0]}" if len(got) == 1 else f"unsaved changes in {len(got)} files"
        also = " It has also changed on disk since: look before you save." if len(got) == 1 and got[0][1] else \
               " Some have also changed on disk since: look before you save." if any(m for _n, m in got) else ""
        self.said.emit(f"Brought back {what}.{also}", False)

    def _bring_back(self) -> None:
        """At the start, or when a folder opens: files with unsaved work put by that aren't open yet open again
        (this folder's, or any when no folder is open). Work put by more than a month ago is let go."""
        if self._demo:
            return
        try:
            files = sorted(UNSAVED.glob("*.json"))[:400]
        except OSError:
            return
        opened = 0
        for f in files:
            try:
                if time.time() - f.stat().st_mtime > 30 * 86400:
                    f.unlink(missing_ok=True)
                    continue
                path = json.loads(f.read_text(encoding="utf-8", errors="surrogatepass")).get("path")
            except (OSError, ValueError, AttributeError):
                continue
            if not isinstance(path, str) or any(d.path == path for d in self._docs) or not os.path.isfile(path):
                continue
            if self._root and not path.startswith(str(self._root) + os.sep):
                continue
            if opened < 12:
                opened += 1
                self.openFile(path, False)

    @Slot(str, bool, result="QVariantList")
    def diff(self, rel: str, staged: bool) -> list:
        if not self._root:
            return []
        try:
            change = next((c for c in self._changes if c["path"] == rel), None)
            mid = ["HEAD"] if change and change["kind"] == "conflict" else (["--cached"] if staged else [])   # in a conflict: against our side
            args = ["diff", "--no-color", "--no-ext-diff", "-U3"] + mid + ["--", rel]
            out = git(self._root, *args, timeout=15).stdout
            if not out.strip():
                change = next((c for c in self._changes if c["path"] == rel), None)
                if change and change["kind"] == "new":
                    text = (self._root / rel).read_text(encoding="utf-8", errors="replace")
                    return [{"text": line, "kind": "add", "old": "", "new": str(n + 1)} for n, line in enumerate(text.split("\n")[:4000])]
        except (OSError, subprocess.SubprocessError):
            return []
        return diff_rows(out)

    def _git_do(self, *args, then_say: str = "") -> str:
        if not self._root:
            return "Open a project first."
        try:
            out = git(self._root, *args, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            return str(e)
        self.refreshGit()
        for d in self._docs:
            self._marks(d)
        self._changed()
        if out.returncode != 0:
            return (out.stderr or out.stdout).strip().split("\n")[-1][:300] or "Git said no."
        if then_say:
            self.said.emit(then_say, False)
        return ""

    @Slot(str, result=str)
    def stage(self, rel: str) -> str:
        return self._git_do("add", "--", rel)

    @Slot(str, result=str)
    def unstage(self, rel: str) -> str:
        return self._git_do("restore", "--staged", "--", rel)

    @Slot(result=str)
    def stageAll(self) -> str:
        return self._git_do("add", "-A")

    @Slot(str, result=str)
    def discard(self, rel: str) -> str:
        """Throw away the changes to a file (the window asks first). A new file goes to the Trash instead."""
        if self._root is None:
            return ""
        change = next((c for c in self._changes if c["path"] == rel), None)
        if change and change["kind"] == "new":
            return self.remove(str(self._root / rel))
        busy = self._unsaved_in([self._root / rel])
        if busy:
            return f"“{busy}” has changes you haven't saved: save them or undo them first."
        try:                                                  # what's thrown away stays in the file's earlier versions
            more.history_keep(str((self._root / rel).resolve()), (self._root / rel).read_text(encoding="utf-8", errors="surrogateescape"))
        except (OSError, ValueError):
            pass
        got = self._git_do("restore", "--staged", "--worktree", "--", rel)
        for i, d in enumerate(self._docs):
            if d.path == str((self._root / rel).resolve()):
                self.reload(i)
        return got

    @Slot(str, result=str)
    def commit(self, message: str) -> str:
        """Commit what's staged. With nothing staged it commits nothing: the window asks first (commitAll)."""
        if not message.strip():
            return "Write a few words about what changed."
        if not any(c["staged"] for c in self._changes):
            return "Nothing is staged: stage what to commit with + beside it, or commit them all."
        return self._git_do("commit", "-m", message.strip(), then_say="Committed")

    @Slot(str, result=str)
    def commitAll(self, message: str) -> str:
        """Stage every change (new files too) and commit them: only after the window showed what that takes in."""
        if not message.strip():
            return "Write a few words about what changed."
        why = self._git_do("add", "-A")
        return why or self._git_do("commit", "-m", message.strip(), then_say="Committed")

    stagedCount = Property(int, lambda self: sum(1 for c in self._changes if c["staged"]), notify=changed)


    # ---- large files and locks (Git LFS), and Perforce: huginn_vcs.py does the asking
    def _vcs_refresh(self, network: bool = True, wait: bool = False) -> None:
        """Ask again what Git LFS (and, over the network, its locks) or Perforce says of the project, on a worker
        thread; the window hears when it's known. network=False keeps the locks already known (after a save, say).
        Each asking is numbered, so an answer that comes back late never covers a newer one."""
        if self._demo or not self._root:
            self._vcs = dict(VCS_EMPTY)
            return
        self._vcs_seq += 1
        root, is_git, seq = self._root, self._git, self._vcs_seq
        count = network or time.monotonic() - getattr(self, "_lfs_counted", 0) > 30     # (LFS's file list: not at every save)
        if count:
            self._lfs_counted = time.monotonic()
        known = self._vcs.get("lfs") or {}

        def work():
            st = dict(VCS_EMPTY)
            try:
                if is_git:
                    st["lfs"] = vcs.lfs_info(root, count)
                    if not count and known.get("top") == st["lfs"]["top"]:
                        st["lfs"].update(files=known.get("files", 0), missing=known.get("missing", []))
                    if network and any(p["lockable"] for p in st["lfs"]["patterns"]) and st["lfs"]["installed"]:
                        st["locks"], st["lockWhy"] = vcs.lfs_locks(root)
                else:
                    info = vcs.p4_info(root)
                    if info:
                        st["p4"] = info
                        st["p4files"], st["p4why"] = vcs.p4_files(root)
                        st["p4changes"] = vcs.p4_changes(root, info)
            except Exception as e:                            # noqa: BLE001  (it's said, not raised into the window)
                st["p4why"] = st["lockWhy"] = str(e)[:300]
            return root, st, seq, network
        if wait:
            self._vcs_after(work())
            return
        def run():
            got = work()
            try:
                self._vcs_done.emit(got)
            except RuntimeError:                              # (the window closed meanwhile)
                pass
        threading.Thread(target=run, daemon=True).start()

    def _vcs_after(self, res) -> None:
        root, st, seq, network = res
        if root != self._root:
            return
        before = (self._vcs, [(d.guard, d.guard_who, d.read_only) for d in self._docs])
        fresh_locks = network and seq > self._locks_shown
        if fresh_locks:
            self._locks_shown = seq
        if seq < self._vcs_shown:                             # late: only its locks, when they're the newest asked for
            if not fresh_locks:
                return
            self._vcs["locks"], self._vcs["lockWhy"] = st["locks"], st["lockWhy"]
        else:
            if not fresh_locks:
                st["locks"], st["lockWhy"] = self._vcs.get("locks") or {}, self._vcs.get("lockWhy", "")
            st["busy"] = self._vcs.get("busy", "")
            self._vcs_shown = seq
            self._vcs = st
        for d in self._docs:
            if not d.claiming:
                self._guard(d)
        if [(d.guard, d.guard_who, d.read_only) for d in self._docs] != before[1]:     # a file became (or stopped being) yours to change
            self._changed()
        elif self._vcs != before[0]:                         # only what the panel and the status bar show
            self.vcsChanged.emit()

    def _lfs_rel(self, path: str) -> str:
        top = (self._vcs.get("lfs") or {}).get("top")
        return os.path.relpath(path, top) if top and path.startswith(top + os.sep) else ""

    def _guard(self, d: Doc) -> None:
        """Perforce and Git LFS keep some files read-only until they're checked out or locked. Such a file opens
        editable here and is checked out or locked when you start changing it (or when you save, at the latest);
        one someone else has locked stays read-only, saying who has it."""
        d.guard, d.guard_who = "", ""
        if d.why.startswith("Locked by"):                     # (asked again: whoever had it may have let go)
            d.read_only = not os.access(d.path, os.W_OK)
            d.why = "You don't have permission to change this file." if d.read_only else ""
        if self._demo or d.binary or d.path.startswith("untitled:") or not self._root:
            return
        p, st = Path(d.path), self._vcs
        if st.get("p4"):
            if not d.path.startswith(st["p4"]["root"].rstrip("/") + "/") or any(f["abs"] == d.path for f in st["p4files"]):
                return
            if p.exists() and not os.access(p, os.W_OK):
                d.guard = "p4"
        elif (st.get("lfs") or {}).get("patterns"):
            rel = self._lfs_rel(d.path)
            if not rel:
                return
            lock = st["locks"].get(rel)
            if lock and lock["mine"]:
                if d.why.startswith("Locked by"):
                    d.read_only, d.why = False, ""
                return
            if not any(pt["lockable"] and (fnmatch.fnmatch(p.name, pt["pattern"]) or fnmatch.fnmatch(rel, pt["pattern"])) for pt in st["lfs"]["patterns"]):
                return
            d.guard = "lfs"
            if lock:
                d.guard_who = lock["who"]
                d.read_only, d.why = True, f"Locked by {lock['who']}: you can look, but only they can change it until they unlock it."
                return
        if d.guard and d.read_only and d.why.startswith("You don't have permission"):
            d.read_only, d.why = False, ""

    def _claim_ask(self, d: Doc) -> tuple:
        """Ask Perforce or Git LFS for d (only the asking: safe on a worker thread). (kind, why); why "" = yours."""
        kind, path, top = d.guard, d.path, (self._vcs.get("lfs") or {}).get("top", "")
        if kind == "p4":
            return kind, vcs.p4_do(Path(path).parent, "edit", [path])
        if kind == "lfs":
            return kind, vcs.lfs_lock(Path(top), self._lfs_rel(path)) if top else "This file isn't in the repository."
        return "", ""

    def _claim_took(self, d: Doc, kind: str, why: str) -> str:
        """What a claim's answer changes (the window's thread only)."""
        if kind and not why:
            d.guard, d.guard_who = "", ""
            if d.read_only and (d.why.startswith("You don't have permission") or d.why.startswith("Locked by")):
                d.read_only, d.why = False, ""
            if kind == "lfs":
                self._vcs["locks"] = dict(self._vcs.get("locks") or {}, **{self._lfs_rel(d.path): {"who": "you", "mine": True, "id": "", "since": ""}})
        return why

    def _claim_now(self, d: Doc) -> str:
        """Check d out (Perforce) or lock it (Git LFS), now (the window's thread). "" when it's yours to change."""
        kind, why = self._claim_ask(d)
        return self._claim_took(d, kind, why)

    def _claim_soon(self, d: Doc) -> None:
        """You've started changing a checked-in or lockable file: check it out or lock it, on a worker thread."""
        if d.claiming or not d.guard or not self.setting("huginn.claimOnEdit"):
            return
        d.claiming = True
        kind, name = d.guard, Path(d.path).name

        def work():
            got_kind, why = self._claim_ask(d)                # (only the asking here: what it changes is done on the window's thread)

            def back():
                self._claim_took(d, got_kind, why)
                d.claiming = False
                if why:
                    d.guard_who = d.guard_who or "someone"
                    self.said.emit(f"{name}: {why} Your changes stay here until it's yours to save.", True)
                else:
                    self.said.emit(f"Checked out {name}" if kind == "p4" else f"Locked {name} for you", False)
                self._changed()
                self._vcs_refresh(network=True)
            self._back.emit(back)
        threading.Thread(target=work, daemon=True).start()

    def _vcs_note(self, d: Doc) -> dict:
        """For the status bar: what Perforce or Git LFS says of this file. {} when nothing."""
        st = self._vcs
        if st.get("p4") and d.path.startswith(st["p4"]["root"].rstrip("/") + "/"):
            row = next((f for f in st["p4files"] if f["abs"] == d.path), None)
            if row:
                others = [o.split("@")[0] for o in row["others"]]
                return {"kind": "p4", "state": "mine", "text": "Checked out" + (" · locked" if row["locked"] else "") + (f" · also by {', '.join(others)}" if others else "")}
            return {"kind": "p4", "state": "blocked" if d.guard_who else "needs", "text": f"{d.guard_who.split('@')[0]} has it" if d.guard_who else
                    "Checked in · changing it checks it out" if self.setting("huginn.claimOnEdit") else "Checked in · Check Out to change it"} if d.guard else {}
        rel = self._lfs_rel(d.path)
        if not rel or not (st.get("lfs") or {}).get("patterns"):
            return {}
        lock = (st.get("locks") or {}).get(rel)
        if lock:
            return {"kind": "lfs", "state": "mine" if lock["mine"] else "blocked", "text": "Locked by you" if lock["mine"] else f"Locked by {lock['who']}"}
        if d.guard == "lfs":
            return {"kind": "lfs", "state": "needs", "text": "Lockable · changing it locks it" if self.setting("huginn.claimOnEdit") else "Lockable · Lock to change it"}
        return {}

    vcs = Property("QVariantMap", lambda self: self._vcs_view(), notify=vcsChanged)
    fileVcs = Property("QVariantMap", lambda self: self._vcs_note(self._docs[self._at]) if 0 <= self._at < len(self._docs) else {}, notify=vcsChanged)

    def _vcs_view(self) -> dict:
        st, lfs = self._vcs, self._vcs.get("lfs") or {}
        top, root = lfs.get("top", ""), str(self._root or "")
        by_rel = {}
        for path, l in (st.get("locks") or {}).items():          # the locks again, by path from the project folder (as the changes are)
            full = os.path.join(top, path)
            if root and full.startswith(root + os.sep):
                by_rel[os.path.relpath(full, root)] = l
        return {"kind": "p4" if st.get("p4") else "git" if self._git else "",
                "lfs": {"installed": bool(lfs.get("installed")), "on": bool(lfs.get("patterns")), "patterns": len(lfs.get("patterns") or []),
                        "lockable": any(p["lockable"] for p in lfs.get("patterns") or []), "files": lfs.get("files", 0), "missing": len(lfs.get("missing") or []),
                        "kind": lfs.get("kind", ""), "hooked": bool(lfs.get("hooked"))},
                "locks": sorted([{"path": k, "who": v["who"], "mine": v["mine"], "since": v.get("since", "")} for k, v in (st.get("locks") or {}).items()],
                                key=lambda r: (not r["mine"], r["path"].lower())),
                "lockMap": by_rel, "lockWhy": st.get("lockWhy", ""), "busy": st.get("busy", ""),
                "p4": st.get("p4") or {}, "p4files": st.get("p4files") or [], "p4changes": st.get("p4changes") or [], "p4why": st.get("p4why", ""),
                "p4installed": vcs.p4_installed(),
                "p4hint": not self._git and not st.get("p4") and not vcs.p4_installed() and bool(self._root) and not self._demo
                          and any((self._root / n).exists() for n in (".p4config", "p4config.txt", ".p4ignore", "P4CONFIG"))}

    def _vcs_busy(self, what: str, work, done) -> None:
        """Something slow (a download, a sync, a submit) on a worker thread, said while it runs; done(result) after."""
        self._vcs["busy"] = what
        self._changed()

        def run():
            try:
                res = work()
            except Exception as e:                            # noqa: BLE001
                res = e

            def back():
                self._vcs["busy"] = ""
                done(res)
                self.refreshGit() if self._git else None
                self._vcs_refresh(network=True)
                self._changed()
            self._back.emit(back)
        threading.Thread(target=run, daemon=True).start()

    @Slot(result="QVariantList")
    def lfsSuggest(self) -> list:
        if not self._root:
            return []
        return vcs.suggestions(self._root, (self._vcs.get("lfs") or {}).get("patterns") or [])

    @Slot("QVariantList", result=str)
    def setUpLfs(self, patterns: list) -> str:
        if not self._root or not self._git:
            return "Open a Git repository first."
        rows = [{"pattern": str(p.get("pattern", "")), "lockable": bool(p.get("lockable"))} for p in patterns or [] if p.get("pattern")]
        why = vcs.lfs_setup(self._root, rows)
        if not why:
            self.said.emit(f"Git LFS keeps {len(rows)} kinds of file now" if rows else "Git LFS is set up", False)
        self.refreshGit()
        self._vcs_refresh(network=True, wait=True)
        return why

    @Slot(str)
    def lfsDownload(self, rel: str) -> None:
        """Download what's only a pointer: one file (from the project folder) or "" for all."""
        if not self._root:
            return
        top = (self._vcs.get("lfs") or {}).get("top", "")
        paths = [os.path.relpath(self._root / rel, top)] if rel and top else []
        n = len((self._vcs.get("lfs") or {}).get("missing") or []) if not rel else 1
        self._vcs_busy("Downloading large files", lambda: vcs.lfs_download(self._root, paths),
                       lambda why: self.said.emit(str(why), True) if why else self.said.emit(f"Downloaded {n} large file{'s' if n != 1 else ''}", False))

    def _lock_target(self, rel: str):
        top = (self._vcs.get("lfs") or {}).get("top", "")
        if not top or not self._root:
            return None, ""
        return Path(top), os.path.relpath((self._root / rel).resolve(), top)

    @Slot(str, result=str)
    def lockFile(self, rel: str) -> str:
        top, path = self._lock_target(rel)
        if top is None:
            return "This isn't a Git LFS repository."
        why = vcs.lfs_lock(top, path)
        if not why:
            self.said.emit(f"Locked {Path(path).name}", False)
        self._vcs_refresh(network=True, wait=True)
        return why

    @Slot(str, bool, result=str)
    def unlockFile(self, rel: str, force: bool) -> str:
        top, path = self._lock_target(rel)
        if top is None:
            return "This isn't a Git LFS repository."
        why = vcs.lfs_unlock(top, path, force)
        if not why:
            self.said.emit(f"Unlocked {Path(path).name}", False)
        self._vcs_refresh(network=True, wait=True)
        return why

    @Slot(str, result=bool)
    def isLockable(self, rel: str) -> bool:
        """Whether a file (from the project folder) is one Git LFS keeps lockable."""
        if not self._root:
            return False
        full, name = str(self._root / rel), Path(rel).name
        inner = self._lfs_rel(full)
        return any(p["lockable"] and (fnmatch.fnmatch(name, p["pattern"]) or fnmatch.fnmatch(inner, p["pattern"]))
                   for p in (self._vcs.get("lfs") or {}).get("patterns") or [])

    @Slot()
    def refreshLocks(self) -> None:
        self._vcs_refresh(network=True)

    @Slot(int, result=str)
    def claimFile(self, i: int) -> str:
        """The status bar's Check Out / Lock, for the file in tab i."""
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        if not d.guard:
            self._guard(d)
        why = self._claim_now(d)
        if not why:
            self.said.emit(f"{Path(d.path).name} is yours to change", False)
        self._vcs_refresh(network=True, wait=True)
        return why

    # Perforce
    @Slot(str, str, result=str)
    def p4Do(self, verb: str, rel: str) -> str:
        """edit / add / delete / revert / lock / unlock a file (from the project folder)."""
        if not self._root or not self._vcs.get("p4"):
            return "This folder isn't in a Perforce workspace."
        path = str((self._root / rel).resolve())
        if verb == "revert":
            busy = self._unsaved_in([path])
            if busy:
                return f"“{busy}” has changes you haven't saved: save them or undo them first."
            try:
                more.history_keep(path, Path(path).read_text(encoding="utf-8", errors="surrogateescape"))
            except (OSError, ValueError):
                pass
        why = vcs.p4_do(self._root, verb, [path])
        if not why and verb == "revert":
            for i, d in enumerate(self._docs):
                if d.path == path:
                    self.reload(i)
        self._vcs_refresh(network=True, wait=True)
        for d in self._docs:
            if d.path == path:
                self._guard(d)
        self._changed()
        return why

    @Slot()
    def p4Sync(self) -> None:
        if not self._root or not self._vcs.get("p4"):
            return
        root = self._root

        def sync():
            # files changed here without being checked out would be in the way (or, with clobber on, written over):
            # they're named first, and nothing is got until they're reconciled
            loose, why = vcs.p4_reconcile(root, apply=False)
            if why:
                return 0, f"Couldn't check for files that need reconciling. {why}"
            edited = [r for r in loose if r.get("action") in ("edit", "delete")]
            if edited:
                names = ", ".join(r["path"] for r in edited[:4]) + ("…" if len(edited) > 4 else "")
                return 0, (f"{len(edited)} file{'s' if len(edited) != 1 else ''} changed here without being checked out ({names}): "
                           "Reconcile first (open them in Perforce), then Get Latest, so nothing of yours is written over.")
            return vcs.p4_sync(root)

        def done(result):
            if isinstance(result, Exception):
                self.said.emit(str(result), True)
            elif result[1]:
                self.said.emit(result[1], True)
            else:
                count = result[0]
                self.said.emit("Up to date" if not count else f"Got {count} file{'s' if count != 1 else ''}", False)

        self._vcs_busy("Getting the latest", sync, done)

    @Slot(str, str, result=str)
    def p4Submit(self, description: str, change: str) -> str:
        if not self._root or not self._vcs.get("p4"):
            return "This folder isn't in a Perforce workspace."
        done, why = vcs.p4_submit(self._root, description, change or "default")
        if not why:
            self.said.emit(f"Submitted change {done}" if done else "Perforce submitted your changes but didn't give a change number.", False)
        self._vcs_refresh(network=True, wait=True)
        for d in self._docs:
            self._guard(d)
        self._changed()
        return why

    @Slot(bool, result="QVariantList")
    def p4Reconcile(self, apply: bool) -> list:
        """What changed without Perforce being told (preview), or open them all (apply)."""
        if not self._root or not self._vcs.get("p4"):
            return []
        rows, why = vcs.p4_reconcile(self._root, apply)
        if why:
            self.said.emit(why, True)
        if apply:
            self._vcs_refresh(network=True, wait=True)
            self.said.emit(f"Opened {len(rows)} file{'s' if len(rows) != 1 else ''} in Perforce" if rows else "Nothing to reconcile", False)
        return rows

    @Slot(str, result="QVariantList")
    def p4Diff(self, rel: str) -> list:
        if not self._root or not self._vcs.get("p4"):
            return []
        return diff_rows(vcs.p4_diff(self._root, str((self._root / rel).resolve())))

    # ---- branches: what's there, switch, start a new one, delete one that's merged
    @Slot(result="QVariantList")
    def branches(self) -> list:
        if not self._root or not self._git:
            return []
        if self._demo:
            return [{"name": "main", "current": True, "when": "2 hours ago", "subject": "Kp index from the forecast"},
                    {"name": "clouds-layer", "current": False, "when": "yesterday", "subject": "Cloud cover by the hour"}]
        try:
            out = git(self._root, "for-each-ref", "--sort=-committerdate", "--format=%(HEAD)\t%(refname:short)\t%(committerdate:relative)\t%(subject)",
                      "refs/heads", timeout=10)
        except (OSError, subprocess.SubprocessError):
            return []
        rows = []
        for line in out.stdout.splitlines():
            head, name, when, subject = (line.split("\t") + ["", "", "", ""])[:4]
            if name:
                rows.append({"name": name, "current": head.strip() == "*", "when": when, "subject": subject})
        if not rows and self._branch:                              # a repository with no commits yet
            rows.append({"name": self._branch, "current": True, "when": "", "subject": "No commits yet"})
        return rows

    @Slot(str, result=str)
    def switchBranch(self, name: str) -> str:
        """Switch to a branch. Unsaved files are saved first; git keeps changes that don't clash with the branch."""
        if self._demo:
            self._branch = name
            self._changed()
            return ""
        if not re.fullmatch(r"[^\s~^:?*\[\\]+", name or "") or name.startswith("-"):
            return "That isn't a branch name."
        for i, d in enumerate(self._docs):
            if d.text != d.saved and self.save(i, False) != "":
                return f"“{Path(d.path).name}” couldn't be saved (it changed on disk, or can't be written), so the branch wasn't switched."
        got = self._git_do("switch", name, then_say=f"On {name} now")
        if not got:
            for i, d in enumerate(self._docs):
                if not d.dirty:
                    self.reload(i)
        return self._why_not_switch(got)

    @staticmethod
    def _why_not_switch(got: str) -> str:
        if "overwritten" in got or "would be" in got:
            return "Some of your changes would be lost switching: commit them (or stash them) first."
        if "while merging" in got or "merge" in got and "quit" in got:
            return "A merge is under way here: finish it (resolve and commit) first."
        if "rebase" in got:
            return "A rebase is under way here: finish it first."
        return got

    @Slot(str, result=str)
    def newBranch(self, name: str) -> str:
        name = re.sub(r"\s+", "-", name.strip())
        if not name:
            return "Give it a name."
        if self._demo:
            self._branch = name
            self._changed()
            return ""
        check = git(self._root, "check-ref-format", "--branch", name, timeout=5) if self._root else None
        if check is not None and check.returncode != 0:
            return "That can't be a branch's name (no spaces, no .. or ~ ^ : ? * [)."
        return self._why_not_switch(self._git_do("switch", "-c", name, then_say=f"Started {name}"))

    @Slot(str, result=str)
    def deleteBranch(self, name: str) -> str:
        """Delete a branch that's merged (git refuses one with work that's only there, and says why)."""
        if name == self._branch:
            return "Switch to another branch first."
        if not re.fullmatch(r"[^\s~^:?*\[\\]+", name or "") or name.startswith("-"):
            return "That isn't a branch name."
        if self._demo:
            return ""
        got = self._git_do("branch", "-d", "--", name, then_say=f"Deleted {name}")
        if "not fully merged" in got:
            return f"{name} has work that isn't anywhere else yet, so it's kept."
        return got

    @Slot()
    def initRepo(self) -> None:
        self._git_do("init", then_say="This folder is now a Git repository")

    @Slot(str)
    def sync(self, what: str) -> None:
        """Pull, then push (or just one), off the window's thread. Sign-in prompts can't appear, so they fail with a reason."""
        if not self._root or what not in ("pull", "push", "sync"):
            return
        self._busy = {"pull": "pulling", "push": "pushing", "sync": "syncing"}[what]
        self._changed()
        root = self._root

        def go():
            msgs = []
            for step in (["pull", "--ff-only"], ["push"]) if what == "sync" else ([["pull", "--ff-only"]] if what == "pull" else [["push"]]):
                try:
                    out = git(root, *step, timeout=120)
                except (OSError, subprocess.SubprocessError) as e:
                    msgs.append((str(e), True))
                    break
                if out.returncode != 0:
                    err = (out.stderr or out.stdout).strip()
                    if "could not read Username" in err or "terminal prompts disabled" in err or "Authentication failed" in err:
                        err = "The server wants you to sign in. Run the same command in the terminal below once; Git can remember it after that."
                    msgs.append((err.split("\n")[-1][:300] if "sign in" not in err else err, True))
                    break
                msgs.append(({"pull": "Up to date with the server", "push": "Pushed"}[step[0]], False))

            def done():
                self._busy = ""
                self.refreshGit()
                for d in self._docs:
                    self._marks(d)
                for i, d in enumerate(self._docs):
                    if not d.dirty:
                        try:
                            if abs(Path(d.path).stat().st_mtime - d.mtime) > 0.001:
                                self.reload(i)
                        except OSError:
                            pass
                if msgs:
                    self.said.emit(*msgs[-1])
                self._changed()
            self._back.emit(done)
        threading.Thread(target=go, daemon=True).start()

    # ---------------------------------------------------------------- terminal and Run
    terminalsChanged = Signal()
    lastTerminalClosed = Signal()

    def _get_term(self):
        if not self._terms:                                 # (asked for by the panel's own binding: told about after it)
            self._add_term(quiet=True)
        return self._terms[self._term_at] if self._terms else None

    def _add_term(self, quiet: bool = False):
        if self._shell_class is None or self._settings is None or self._demo:
            return None
        t = self._shell_class(self._settings, self._root)
        if hasattr(t, "closed"):                            # `exit` typed in it: its tab goes
            t.closed.connect(lambda t=t: self._drop_term(t, stop=False))
        self._terms.append(t)
        self._term_at = len(self._terms) - 1
        if quiet:
            QTimer.singleShot(0, self.terminalsChanged.emit)
        else:
            self.terminalsChanged.emit()
            self._changed()
        return t

    def _drop_term(self, t, stop: bool = True) -> None:
        if t not in self._terms:
            return
        i = self._terms.index(t)
        self._terms.pop(i)
        if stop:
            t.stop()
        if self._term_at > i or self._term_at >= len(self._terms):
            self._term_at = max(0, self._term_at - 1)
        if not self._terms:                                 # first, so the panel closes before anything asks for a terminal again
            self.lastTerminalClosed.emit()
        self.terminalsChanged.emit()
        self._changed()

    @Slot()
    def newTerminal(self) -> None:
        """Another terminal, in the project's folder (or where the project is: the other computer, the container)."""
        t = self._add_term()
        if t is None:
            self.said.emit("Would open another terminal", False)

    @Slot(int)
    def pickTerminal(self, i: int) -> None:
        if 0 <= i < len(self._terms) and i != self._term_at:
            self._term_at = i
            self.terminalsChanged.emit()
            self._changed()

    @Slot(int)
    def closeTerminal(self, i: int) -> None:
        if 0 <= i < len(self._terms):
            self._drop_term(self._terms[i])

    terminal = Property(QObject, _get_term, notify=changed)
    terminals = Property("QVariantList", lambda self: list(self._terms), notify=terminalsChanged)
    terminalIndex = Property(int, lambda self: self._term_at, notify=terminalsChanged)

    @Slot(result=str)
    def runCommand(self) -> str:
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        tsx = which("tsx") if d and d.lang == "TypeScript" and not self._place()[1] else None
        return run_command(self._root, d.path if d else "", d.lang if d else "", tsx=tsx or "tsx")

    # ---- commands a project brings with it: shown, and allowed, before they first run
    askTrust = Signal("QVariantMap")                     # {what, command, folder}: the window asks; trustAnswer() says

    def _cmd_key(self, command: str, root=None) -> str:
        return hashlib.sha256(f"{root or self._root or ''}\0{command.strip()}".encode("utf-8", "surrogatepass")).hexdigest()[:32]

    def _trusted(self, what: str, command: str, retry, root=None) -> bool:
        """A command the project itself supplies (its .huginn-run, its .vscode tasks and launch entries, its own
        tasks file) or an extension's: like VS Code's workspace trust, a project someone else wrote can't run anything
        unseen. Each such command is shown before it first runs here, and again whenever it changes; one you wrote
        in Forge (Set the Run Command…) is yours already. True: go ahead. False: the window was asked (askTrust) and
        retry() runs once it's allowed."""
        if self._demo or not command.strip():
            return True
        root = root or self._root
        if self._cmd_key(command, root) in self._state.get("allowed", []):
            return True
        if self._lsp_trust_wait or getattr(self, "_trust_wait", None):
            self.said.emit("Answer or dismiss the open trust question, then try the command again.", True)
            return False
        self._trust_wait = (self._cmd_key(command, root), retry, root)
        self.askTrust.emit({"what": what, "command": command.strip(), "folder": str(root or "")})
        return False

    def _allow(self, command: str) -> None:
        got = [k for k in self._state.get("allowed", []) if isinstance(k, str)]
        key = self._cmd_key(command)
        if key not in got:
            got.append(key)
        self._state["allowed"] = got[-1000:]
        self._keep()

    @Slot()
    def dismissTrust(self) -> None:
        if self._lsp_trust_wait:
            self._lsp_deferred = getattr(self, "_lsp_deferred", set()) | {self._lsp_trust_wait}
            self._lsp_trust_wait = None
        key, _, root = getattr(self, "_trust_wait", None) or (None, None, None)
        self._trust_wait = None
        self._defer_godot(key, root)

    def _defer_godot(self, key, root) -> None:
        if key and root and key == self._cmd_key(hb.godot_trust_text(root), root):
            self._godot_no = getattr(self, "_godot_no", set()) | {str(root)}

    @Slot()
    def changeLanguageTrust(self) -> None:
        if not self._root:
            self.said.emit("Open a folder first.", True)
            return
        if self._lsp_trust_wait or getattr(self, "_trust_wait", None):
            self.said.emit("Dismiss the open trust question first.", True)
            return
        self._lsp_trust_wait = self._root.resolve()
        self.askTrust.emit({"folder": str(self._lsp_trust_wait), "languageServers": True})

    @Slot(bool)
    def trustAnswer(self, yes: bool) -> None:
        """The window's answer to askTrust: Run It (allowed from now on, as long as it reads the same) or Cancel."""
        if self._lsp_trust_wait:
            root, self._lsp_trust_wait = self._lsp_trust_wait, None
            decisions = self._state.get("lsp_trust")
            if not isinstance(decisions, dict):
                decisions = self._state["lsp_trust"] = {}
            decisions[str(root)] = yes
            self._keep()
            if not yes:
                for key in list(self._servers):
                    if key[0] == root:
                        client = self._servers.pop(key)
                        if client:
                            client.stop()
            existing = set(self._servers)
            for d in list(self._docs):
                if (self._lsp_root(d), d.lang) not in existing:
                    self._lsp_open(d)
            self._changed()
            return
        key, retry, root = getattr(self, "_trust_wait", None) or (None, None, None)
        self._trust_wait = None
        if not yes:
            self._defer_godot(key, root)
        if yes and key:
            got = [k for k in self._state.get("allowed", []) if isinstance(k, str) and k != key] + [key]
            self._state["allowed"] = got[-1000:]
            self._keep()
            retry()
        for d in list(self._docs):
            if (self._lsp_root(d), d.lang) not in self._servers:
                self._lsp_open(d)

    @Slot(str)
    def run(self, command: str) -> None:
        """Save everything, then type the command into the terminal below. With no command, what Run does here:
        the project's own .huginn-run is allowed once before it runs (_trusted)."""
        if not command.strip() and self._root and (self._root / ".huginn-run").is_file():
            own = self.runCommand()
            if own and not self._trusted("This project's Run command (.huginn-run)", own, lambda: self.run(own)):
                return
        command = command.strip() or self.runCommand()
        if not command:
            self.said.emit("Nothing to run here. Put the command in a file called .huginn-run in the project.", True)
            return
        if not self._save_first():
            return
        term = self._get_term()
        if term is None:
            self.said.emit(f"Would run: {command}", False)
            return
        send = getattr(term, "type_when_ready", term._send)     # (a terminal just opened isn't listening yet)
        door, remote, mount = self._place()
        if remote:                                              # the project is on another computer or in a container: so is what it runs
            send((door.wrap(remote, command, tty=True, mount=mount) + "\r").encode("utf-8"))
            return
        command = self._game.decorate(command)
        if self._root:
            send(f"cd {shlex.quote(str(self._root))}\r".encode())
        send((command + "\r").encode("utf-8"))

    @Slot(str)
    def terminalAt(self, path: str) -> None:
        """The files list's "Open Terminal Here": the terminal below goes to that folder (a file's own folder)."""
        where = Path(path)
        if where.is_file():
            where = where.parent
        term = self._get_term()
        if term is None:
            self.said.emit(f"Would open a terminal in {where}", False)
            return
        getattr(term, "type_when_ready", term._send)(f"cd {shlex.quote(str(where))}\r".encode())

    @Slot(str)
    def copyText(self, text: str) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(text)

    @Slot(str)
    def copyPath(self, path: str) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(path)
        self.said.emit("Path copied.", False)

    @Slot(str)
    def setRun(self, command: str) -> None:
        if self._root:
            try:
                import huginn_store
                huginn_store.write_text(self._root / ".huginn-run", command.strip() + "\n", mode=None, preserve_mode=True)
                self._allow(command)                         # (you wrote it: Run doesn't ask about it)
            except OSError as e:
                self.said.emit(f"Couldn't save it: {e.strerror or e}", True)

    # ---------------------------------------------------------------- language servers
    def _lsp_root(self, d: Doc) -> Path:
        path = Path(d.path).resolve()
        roots = self._roots or ([self._root] if self._root else [])
        return max((r for r in roots if path.is_relative_to(r)), key=lambda r: len(r.parts), default=path.parent).resolve()

    def _lsp_allowed(self, root: Path) -> bool:
        decisions = self._state.get("lsp_trust")
        if isinstance(decisions, dict) and str(root) in decisions:
            return decisions[str(root)] is True
        if root in getattr(self, "_lsp_deferred", set()):
            return False
        if not self._lsp_trust_wait and not getattr(self, "_trust_wait", None):
            self._lsp_trust_wait = root
            QTimer.singleShot(0, lambda: self.askTrust.emit({"folder": str(root), "languageServers": True})
                              if self._lsp_trust_wait == root else None)
        return False

    def _client_for(self, d: Doc, start: bool = True):
        lang = d.lang
        if self._demo:
            return None
        root = self._lsp_root(d)
        key = (root, lang)
        if key in self._servers:
            c = self._servers[key]
            return c if c and c.alive else None
        if not start:
            return None
        info = LANGS.get(lang)
        if not info or not info[5]:
            return None
        argv = next(([which(a[0])] + a[1:] for a in info[5] if which(a[0])), None)
        if not argv:
            self._servers[key] = None
            self._server_note[lang] = ""
            return None
        if not self._lsp_allowed(root):
            return None
        quiet = False
        if lang == "GDScript":
            # Godot's editor is the helper: the one open on this project, if it is (it answers on a port), or else
            # Godot started by Forge without a window, just to answer (a Godot 4 project, and a Godot here to run it:
            # Godot Manager's, as the project wants). Looked for again on each file opened, never remembered as missing.
            import huginn_lsp_tcp
            major = hb.godot_major(root)
            if major == 3:
                argv = argv[:-1] + ["6008"]                            # (where Godot 3's editor listens; Godot 4's is 6005)
            # What listens on the editor's port is spoken to only if it's yours (/proc says who owns the socket): any
            # other user's program could take the port first, to be sent your code and to answer with changes.
            # Not yours: Godot is started on a port of its own instead, as when no editor is open.
            editor = huginn_lsp_tcp.port_open(argv[-2], int(argv[-1]))
            foreign = editor and not huginn_lsp_tcp.listener_mine(int(argv[-1]))
            if foreign and argv[-1] not in getattr(self, "_foreign_said", set()):     # (said once a session, not on every file)
                self._foreign_said = getattr(self, "_foreign_said", set()) | {argv[-1]}
                self.said.emit(f"Something that isn't yours is listening on Godot's port ({argv[-1]}), so Forge won't send it your code.", True)
            if not editor or foreign:
                godot = hb.godot_command(root) if (root / "project.godot").is_file() and major == 4 else ""
                if foreign and not godot:
                    self._server_note[lang] = f"another user's program is on Godot's port {argv[-1]}, so it isn't trusted: no suggestions"
                    return None
                if godot and str(root) in getattr(self, "_quiet_failed", set()):    # (it didn't start once: not tried on every file)
                    self._server_note[lang] = "Godot didn't start in the background: open the project in Godot for suggestions"
                    return None
                # Godot on a project runs the project's own code (editor plugins, @tool scripts, native extensions):
                # only once you've said this project may. Asked once; said no, not asked again this session.
                if godot and not self._godot_ok(lambda: [self._lsp_open(x) for x in list(self._docs) if x.lang == lang and self._lsp_root(x) == root], root):
                    self._server_note[lang] = "code help needs Godot, which runs this project's own code: open the project in Godot, or allow it"
                    return None
                if not godot:
                    self._server_note[lang] = ("open the project in Godot for suggestions" if major == 3 or not self._root
                                               else "get Godot (Godot Manager) for suggestions")
                    return None
                port = huginn_lsp_tcp.free_port()
                if not port:
                    self._server_note[lang] = "no free port for Godot's helper: open the project in Godot for suggestions"
                    return None
                argv = argv[:2] + ["--start", str(port), "--"] + shlex.split(godot) + ["--headless", "--editor", "--path", str(root), "--lsp-port", str(port)]
                quiet = True
        client = LspClient(argv, root, info[4], self)
        if lang == "GDScript":
            client.proc.finished.connect(lambda *_, c=client, q=quiet: self._gdscript_gone(c, q))
        else:
            client.stopped.connect(lambda l=lang, c=client: self._helper_stopped(l, c))
        client.diagnostics.connect(self._got_diagnostics)
        client.on_edit = self._workspace_edit
        client.failed.connect(lambda why, l=lang: (self._server_note.__setitem__(l, ""), self.said.emit(f"{l} helper: {why}", True)) if l != "GDScript" else None)
        client.ready.connect(lambda l=lang, name="Godot (in the background)" if quiet else "Godot" if lang == "GDScript" else os.path.basename(argv[0]):
                             (self._server_note.__setitem__(l, name), self._changed()))
        self._servers[key] = client
        self._server_note[lang] = "starting Godot in the background (the first time, it imports the project)" if quiet else "starting " + os.path.basename(argv[0])
        return client

    def _godot_ok(self, retry, root: Path) -> bool:
        """Godot may run on this project (it was allowed: here, for its tasks, or it's one Forge made)."""
        if self._demo:
            return True
        text = hb.godot_trust_text(root)
        if self._cmd_key(text, root) in self._state.get("allowed", []):
            return True
        if str(root) in getattr(self, "_godot_no", set()) or getattr(self, "_trust_wait", None):
            return False                                            # (said no this session, or a question is already up)
        return self._trusted(hb.GODOT_TRUST_WHAT, text, retry, root)

    def _gdscript_gone(self, client, quiet: bool) -> None:
        """GDScript's helper went: the editor was closed (looked for again on the next file), or the Godot Forge
        started never answered (not started again this session; the editor still is, when it's opened)."""
        key = (client.root, "GDScript")
        if self._servers.get(key) is client:
            self._servers.pop(key, None)
        note = ""
        if quiet and not getattr(client, "answered", False) and not getattr(client, "_planned", False):
            self._quiet_failed = getattr(self, "_quiet_failed", set()) | {str(client.root)}
            note = "Godot didn't start in the background: open the project in Godot for suggestions"
        self._server_note["GDScript"] = note
        self._changed()

    def _helper_stopped(self, lang: str, client) -> None:
        """A language helper ended on its own: started again (a few times a session), and told about every open file
        in its language; past that, say so rather than go quiet."""
        key = (client.root, lang)
        if self._servers.get(key) is not client:
            return
        self._servers.pop(key, None)
        self._restarts = getattr(self, "_restarts", {})
        self._restarts[key] = self._restarts.get(key, 0) + 1
        if self._restarts[key] > LSP_RESTARTS:
            self._servers[key] = None
            self._server_note[lang] = "stopped"
            self.said.emit(f"The {lang} helper keeps stopping, so suggestions and checks for {lang} are off until Forge starts again.", True)
            self._changed()
            return
        self.said.emit(f"The {lang} helper stopped; it's starting again.", True)
        for d in [d for d in self._docs if d.lang == lang and self._lsp_root(d) == client.root]:
            self._lsp_open(d)
        self._changed()

    def _lsp_open(self, d: Doc) -> None:
        if d.binary:
            return
        c = self._client_for(d)
        if c:
            c.notify("textDocument/didOpen", {"textDocument": {"uri": d.uri, "languageId": LANGS[d.lang][4], "version": d.version, "text": d.text}})

    def _lsp_close(self, d: Doc) -> None:
        c = self._client_for(d, start=False)
        if c:
            c.notify("textDocument/didClose", {"textDocument": {"uri": d.uri}})

    def _push_changes(self) -> None:
        for i in sorted(getattr(self, "_pending", set())):
            if 0 <= i < len(self._docs):
                d = self._docs[i]
                c = self._client_for(d, start=False)
                if c:
                    c.notify("textDocument/didChange", {"textDocument": {"uri": d.uri, "version": d.version}, "contentChanges": [{"text": d.text}]})
                else:
                    self._lint_python(d)
        self._pending = set()

    def _lint_python(self, d: Doc) -> None:
        """Without a language server, Python still gets its syntax checked as you type; JSON its validity."""
        if self._client_for(d, start=False):
            return
        before = d.problems
        if d.lang == "Python" and len(d.text) > 200_000:      # a big file: checked by another Python, so this window never waits
            self._lint_far(d)
            return
        if d.lang == "Python":
            try:
                compile(d.text, d.path, "exec", dont_inherit=True)
                d.problems = []
            except SyntaxError as e:
                d.problems = [{"line": max(0, (e.lineno or 1) - 1), "col": max(0, (e.offset or 1) - 1), "endLine": max(0, (e.lineno or 1) - 1), "endCol": max(0, (e.offset or 1)),
                               "severity": 1, "message": e.msg, "source": "python"}]
            except (ValueError, RecursionError):
                pass
        elif d.lang == "JSON" and d.path.endswith(".json"):
            try:
                json.loads(d.text or "null")
                d.problems = []
            except ValueError as e:
                d.problems = [{"line": getattr(e, "lineno", 1) - 1, "col": getattr(e, "colno", 1) - 1, "endLine": getattr(e, "lineno", 1) - 1, "endCol": getattr(e, "colno", 1),
                               "severity": 1, "message": getattr(e, "msg", str(e)), "source": "json"}]
        if d.problems != before:
            self._changed()

    LINT_FAR = ("import sys, json\ntext = sys.stdin.buffer.read().decode('utf-8', 'surrogatepass')\ntry:\n"
                "    compile(text, sys.argv[1], 'exec', dont_inherit=True)\n    print('[]')\nexcept SyntaxError as e:\n"
                "    print(json.dumps([e.lineno or 1, e.offset or 1, e.msg]))\nexcept (ValueError, RecursionError, MemoryError):\n    print('null')\n")

    def _lint_far(self, d: Doc) -> None:
        """Python's syntax check of a big file (a second, at 100,000 lines), in its own process: the answer comes back
        when it's ready, and is kept only if nothing was typed meanwhile."""
        old = getattr(d, "lint_proc", None)
        if old is not None and old.state() != QProcess.ProcessState.NotRunning:
            old.kill()
        p, version = QProcess(self), d.version
        d.lint_proc = p
        p.finished.connect(lambda *_: self._lint_far_done(d, p, version))
        p.start(sys.executable, ["-I", "-c", self.LINT_FAR, d.path])
        p.write(d.text.encode("utf-8", "surrogatepass"))
        p.closeWriteChannel()

    def _lint_far_done(self, d: Doc, p, version: int) -> None:
        p.deleteLater()
        if getattr(d, "lint_proc", None) is not p:
            return
        d.lint_proc = None
        if d.version != version or d not in self._docs or self._client_for(d, start=False):
            return
        try:
            got = json.loads(bytes(p.readAllStandardOutput()).decode() or "null")
        except ValueError:
            return
        if got is None:
            return
        before = d.problems
        d.problems = [{"line": max(0, got[0] - 1), "col": max(0, got[1] - 1), "endLine": max(0, got[0] - 1), "endCol": max(0, got[1]),
                       "severity": 1, "message": got[2], "source": "python"}] if got else []
        if d.problems != before:
            self._changed()

    def _got_diagnostics(self, uri: str, items: list) -> None:
        for d in self._docs:
            if d.uri == uri:
                d.problems = items
                self._changed()
                return

    @Slot(int, int, int)
    def complete(self, i: int, line: int, col: int) -> None:
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c:
            self.completions.emit(i, self._with_snippets(d, line, col, self._word_completions(d, line, col)))
            return
        self._push_changes()

        def got(result, error):
            items = result.get("items", []) if isinstance(result, dict) else (result or [])
            out, raw = [], {}
            for n, it in enumerate(items[:200]):
                if not isinstance(it, dict):
                    continue
                edit = it.get("textEdit") or {}
                text = edit.get("newText") or it.get("insertText") or it.get("label", "")
                item = {"label": it.get("label", ""), "insert": text, "detail": (it.get("detail") or "")[:80], "kind": it.get("kind", 1),
                        "sort": it.get("sortText") or it.get("label", ""), "key": str(n), "doc": doc_text(it.get("documentation")),
                        "more": bool(it.get("additionalTextEdits"))}         # (more: it adds something elsewhere too, an import)
                if it.get("insertTextFormat") == 2 and re.search(r"\$\{?\d", text):
                    item["snippet"] = text
                raw[str(n)] = it
                out.append(item)
            above = "\n".join(d.text.split("\n")[:line])           # (what an import would go into: unchanged when it's put in)
            self._comp_raw = {"tab": i, "uri": d.uri, "line": line, "items": raw, "above": hashlib.sha256(above.encode("utf-8", "surrogatepass")).hexdigest()}
            out.sort(key=lambda x: x["sort"])
            for n, item in enumerate(out):
                item["rank"] = n                                          # the server's own order, as a hint
            self.completions.emit(i, self._with_snippets(d, line, col, self._ranked(d, line, out) if out else self._word_completions(d, line, col)))
        c.request("textDocument/completion", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    # ---------------------------------------------------------------- which suggestion is likeliest
    # Each suggestion carries what the editor needs to put the likeliest first as you type (Code.qml, filterOffer):
    # how often the word is already in the file (freq), how near its nearest use is to the cursor in lines (near),
    # and how lately you picked it (recent: 1 for the last pick, falling away over the last 200). The editor adds
    # how well it matches what's typed (the same case at the start, any case, then the capitals or parts of the name).
    NEAR = 3000                                               # lines either side of the cursor a long file's words are taken from

    def _ranked(self, d: Doc, line: int, items: list, lines: list = None) -> list:
        uses = {}
        lines = d.text.split("\n") if lines is None else lines
        lo = max(0, line - self.NEAR) if len(lines) > 2 * self.NEAR else 0     # (a long file: counted near here)
        word = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
        for n, text in enumerate(lines[lo:line + self.NEAR] if len(lines) > 2 * self.NEAR else lines, lo):
            for w in word.findall(text):
                count, near = uses.get(w, (0, 10 ** 6))
                uses[w] = (count + 1, min(near, abs(n - line)))
        picked = self._picks()
        for it in items:
            count, near = uses.get(it["label"], (0, 10 ** 6))
            if near == 0 and count == 1:                                  # the word being typed is the only use
                count, near = 0, 10 ** 6
            it["freq"], it["near"] = count, near
            it["recent"] = round(1 - picked.index(it["label"]) / len(picked), 3) if it["label"] in picked else 0
        return items

    def _picks(self) -> list:
        if not hasattr(self, "_picked"):
            try:
                self._picked = [str(w) for w in json.loads(STATE.with_name("code-picks.json").read_text(encoding="utf-8"))][:200]
            except (OSError, ValueError, TypeError):
                self._picked = []
        return self._picked

    @Slot(str)
    def picked(self, label: str) -> None:
        """A suggestion was taken: it comes first sooner next time (kept across runs, the last 200)."""
        if not label:
            return
        self._picked = [label] + [w for w in self._picks() if w != label][:199]
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.with_name("code-picks.json").write_text(json.dumps(self._picked), encoding="utf-8")
        except OSError:
            pass

    # ---------------------------------------------------------------- beside a suggestion: what it is, and what it brings
    def _comp_item(self, i: int, key: str):
        raw = getattr(self, "_comp_raw", None)
        if not raw or raw["tab"] != i or not 0 <= i < len(self._docs) or self._docs[i].uri != raw["uri"]:
            return None, None
        return raw["items"].get(key), self._client_for(self._docs[i], start=False)

    def _resolved(self, it: dict, c, then) -> None:
        """A suggestion with all the helper knows of it (its documentation, the import it needs): asked for once, when
        the helper says it fills them in later (completionItem/resolve)."""
        if it.get("_resolved") or not c or not (c.caps.get("completionProvider") or {}).get("resolveProvider"):
            then(it)
            return

        def got(result, error):
            if isinstance(result, dict):
                it.update({k: v for k, v in result.items() if v is not None})
            it["_resolved"] = True
            then(it)
        c.request("completionItem/resolve", {k: v for k, v in it.items() if not k.startswith("_")}, got)

    @Slot(int, str)
    def describe(self, i: int, key: str) -> None:
        """What the highlighted suggestion is: its detail and documentation, beside the list (completionInfo)."""
        it, c = self._comp_item(i, key)
        if it is None:
            return
        self._resolved(it, c, lambda x: self.completionInfo.emit(i, key, str(x.get("detail") or "")[:300], doc_text(x.get("documentation"))))

    @Slot(int, str)
    def completionPicked(self, i: int, key: str) -> None:
        """A suggestion was put in: what it brings with it, too (an import at the top of the file, an #include)."""
        it, c = self._comp_item(i, key)
        if it is None:
            return
        line, want = self._comp_raw["line"], self._comp_raw.get("above")

        def apply(x):
            # only edits above the line typed on: those it can't have moved (the import, the #include)
            edits = [e for e in x.get("additionalTextEdits") or [] if lsp_edit_ok(e) and e["range"]["end"]["line"] < line]
            if edits and 0 <= i < len(self._docs):
                text = self._docs[i].text
                above = "\n".join(text.split("\n")[:line])
                if hashlib.sha256(above.encode("utf-8", "surrogatepass")).hexdigest() != want:
                    self.said.emit("The import it needs wasn't added: the lines above changed meanwhile.", False)
                    return
                lines = text.split("\n")

                def col(p):                                       # (the helper counts in UTF-16, as LSP does)
                    return more.from16(lines[p["line"]], p["character"]) if p["line"] < len(lines) else 0
                self._edit_text(i, more.edits_to_offsets(text, [[e["range"]["start"]["line"], col(e["range"]["start"]), e["range"]["end"]["line"],
                                                                  col(e["range"]["end"]), e["newText"]] for e in edits]))
        self._resolved(it, c, apply)

    @Slot(int, str, result=bool)
    def isTrigger(self, i: int, ch: str) -> bool:
        """A character the file's helper wants to suggest after (C++'s :: and ->, GDScript's $ and quotes)."""
        if len(ch) != 1 or not 0 <= i < len(self._docs) or ch.isspace():
            return False
        c = self._client_for(self._docs[i], start=False)
        return bool(c and c.up and ch in ((c.caps.get("completionProvider") or {}).get("triggerCharacters") or []))

    @Slot(int, str, result=bool)
    def helperCan(self, i: int, what: str) -> bool:
        if not 0 <= i < len(self._docs):
            return False
        c = self._client_for(self._docs[i], start=False)
        cap = {"highlight": "documentHighlightProvider", "resolve": "completionProvider", "selection": "selectionRangeProvider",
               "calls": "callHierarchyProvider", "types": "typeHierarchyProvider"}.get(what)
        return bool(c and c.up and cap and c.caps.get(cap))

    # ---------------------------------------------------------------- expand the selection (Shift+Alt+Right)
    selectionRanges = Signal(int, "QVariantList")        # tab, [[line, col, end line, end col]…] from the innermost out

    @Slot(int, int, int)
    def askSelectionRanges(self, i: int, line: int, col: int) -> None:
        """The helper's own idea of the ranges around a place (the expression, the statement, the block, the
        function…): selectionRanges(tab, ranges), or ranges [] when it has none."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("selectionRangeProvider"):
            self.selectionRanges.emit(i, [])
            return
        self._push_changes()

        def got(result, error):
            out = []
            node = result[0] if isinstance(result, list) and result and isinstance(result[0], dict) else None
            while isinstance(node, dict) and len(out) < 60:
                r = node.get("range") or {}
                a, b = r.get("start") or {}, r.get("end") or {}
                out.append([int(a.get("line", 0)), int(a.get("character", 0)), int(b.get("line", 0)), int(b.get("character", 0))])
                node = node.get("parent")
            if d in self._docs:
                self.selectionRanges.emit(self._docs.index(d), out)
        c.request("textDocument/selectionRange", {"textDocument": {"uri": d.uri}, "positions": [{"line": line, "character": col}]}, got)

    # ---------------------------------------------------------------- call and type hierarchy
    hierarchyChanged = Signal()

    def _hier_row(self, item: dict, depth: int, at: dict = None) -> dict:
        """One row of the tree: where it's defined (or, for a call, where the call is)."""
        path = QUrl(item.get("uri", "")).toLocalFile()
        pos = (at or item.get("selectionRange") or item.get("range") or {}).get("start") or {}
        self._hier_n = getattr(self, "_hier_n", 0) + 1
        key = str(self._hier_n)
        self._hier_items[key] = item
        rel = path
        if self._root:
            try:
                rel = str(Path(path).relative_to(self._root))
            except ValueError:
                pass
        return {"key": key, "depth": depth, "name": str(item.get("name", "?"))[:120], "detail": str(item.get("detail") or "")[:120], "path": path, "rel": rel,
                "line": int(pos.get("line", 0)), "col": int(pos.get("character", 0)), "open": False, "none": False, "kind": int(item.get("kind", 0) or 0)}

    @Property("QVariantMap", notify=hierarchyChanged)
    def hierarchy(self):
        h = getattr(self, "_hier", None) or {}
        return {"way": h.get("way", ""), "title": h.get("title", ""), "rows": h.get("rows", []), "busy": h.get("busy", False)}

    @Slot(int, int, int, str)
    def showHierarchy(self, i: int, line: int, col: int, what: str) -> None:
        """The calls to the function under the cursor (what "calls"), or the types above and below the type there
        ("types"), as a tree in the Search panel, a level at a time."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        cap = "callHierarchyProvider" if what == "calls" else "typeHierarchyProvider"
        if c and not c.up:
            self._once_ready(c, lambda: self.showHierarchy(i, line, col, what), lambda: None)
            return
        if not c or not c.caps.get(cap):
            self.said.emit(("Who calls what" if what == "calls" else "The types above and below") + f" needs a language helper that knows it ({d.lang}'s here doesn't).", True)
            return
        self._push_changes()

        def got(result, error):
            items = [x for x in result if isinstance(x, dict)] if isinstance(result, list) else []
            if not items:
                self.said.emit("No function there the helper knows." if what == "calls" else "No type there the helper knows.", True)
                return
            self._hier_items, self._hier_client = {}, c
            root = self._hier_row(items[0], 0)
            self._hier = {"way": "in" if what == "calls" else "sub", "title": root["name"], "rows": [root], "root": items[0]}
            self.hierarchyChanged.emit()
            self.expandHierarchy(root["key"])
        c.request("textDocument/prepareCallHierarchy" if what == "calls" else "textDocument/prepareTypeHierarchy",
                  {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    @Slot(str)
    def expandHierarchy(self, key: str) -> None:
        """Open (or close) a row: the next level (its callers, what it calls, its subtypes or supertypes)."""
        h = getattr(self, "_hier", None)
        c = getattr(self, "_hier_client", None)
        if not h or c is None:
            return
        rows = h["rows"]
        at = next((k for k, r in enumerate(rows) if r["key"] == key), -1)
        if at < 0:
            return
        row = rows[at]
        if row["open"]:
            end = at + 1
            while end < len(rows) and rows[end]["depth"] > row["depth"]:
                end += 1
            row["open"] = False
            h["rows"] = rows[:at + 1] + rows[end:]
            self.hierarchyChanged.emit()
            return
        if row["depth"] >= 12:
            return
        way, item = h["way"], self._hier_items.get(key)
        method = {"in": "callHierarchy/incomingCalls", "out": "callHierarchy/outgoingCalls", "super": "typeHierarchy/supertypes", "sub": "typeHierarchy/subtypes"}[way]
        h["busy"] = True
        self.hierarchyChanged.emit()

        def got(result, error):
            if getattr(self, "_hier", None) is not h:
                return
            h["busy"] = False
            kids = []
            for x in (result if isinstance(result, list) else [])[:300]:
                if not isinstance(x, dict):
                    continue
                if way == "in" and isinstance(x.get("from"), dict):     # a caller, shown where its call is
                    calls = x.get("fromRanges") or []
                    kids.append(self._hier_row(x["from"], row["depth"] + 1, calls[0] if calls else None))
                elif way == "out" and isinstance(x.get("to"), dict):    # a function it calls, shown where that's defined
                    kids.append(self._hier_row(x["to"], row["depth"] + 1))
                elif way in ("super", "sub"):
                    kids.append(self._hier_row(x, row["depth"] + 1))
            i = next((k for k, r in enumerate(h["rows"]) if r["key"] == key), -1)
            if i >= 0:
                h["rows"][i]["open"] = True
                h["rows"][i]["none"] = not kids
                h["rows"] = h["rows"][:i + 1] + kids + h["rows"][i + 1:]
            self.hierarchyChanged.emit()
        c.request(method, {"item": item}, got)

    @Slot()
    def flipHierarchy(self) -> None:
        """Calls to it ⇄ what it calls; subtypes ⇄ supertypes."""
        h = getattr(self, "_hier", None)
        if not h:
            return
        self._hier_items = {}
        root = self._hier_row(h["root"], 0)
        self._hier = {"way": {"in": "out", "out": "in", "sub": "super", "super": "sub"}[h["way"]], "title": h["title"], "rows": [root], "root": h["root"]}
        self.hierarchyChanged.emit()
        self.expandHierarchy(root["key"])

    @Slot()
    def closeHierarchy(self) -> None:
        self._hier, self._hier_items = None, {}
        self.hierarchyChanged.emit()

    # ---------------------------------------------------------------- CodeLens: what can be done at a line
    lensed = Signal(int, "QVariantList")                 # tab, [{line, title, key}]

    @Slot(int)
    def codeLenses(self, i: int) -> None:
        """The lenses for tab i, at the end of their lines: ▶ Run Test on each test the Tests panel knows in the
        file (with how it went), and the helper's own where Forge can do what they say (references; a server's own
        command; rust-analyzer's Run)."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.codeLens"):
            return
        d = self._docs[i]
        rel = self._name_of(d.path) if d.path else ""
        lenses, self._lens_do = [], getattr(self, "_lens_do", {})
        mark = {"passed": "✓ ", "failed": "✗ "}
        for t in self._tests:
            if t.get("file") and t.get("line", -1) >= 0 and (t["file"] == rel or str(self._root / t["file"]) == d.path if self._root else t["file"] == d.path):
                key = f"t{i}:{t['id']}"
                self._lens_do[key] = ("test", t["id"])
                lenses.append({"line": int(t["line"]), "title": mark.get(t.get("status"), "") + "Run Test", "key": key})
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("codeLensProvider"):
            self.lensed.emit(i, lenses)
            return
        self._push_changes()
        can_run = set((c.caps.get("executeCommandProvider") or {}).get("commands") or [])
        resolve = bool((c.caps.get("codeLensProvider") or {}).get("resolveProvider")) if isinstance(c.caps.get("codeLensProvider"), dict) else False

        def usable(cmd) -> str:
            name = str(cmd.get("command", "")) if isinstance(cmd, dict) else ""
            if not name:
                return ""
            if name.endswith("showReferences") and isinstance(cmd.get("arguments"), list) and len(cmd["arguments"]) >= 3:
                return "refs"
            if name in can_run:
                return "server"
            if name in ("rust-analyzer.runSingle", "rust-analyzer.debugSingle") and cmd.get("arguments"):
                return "cargo"
            return ""

        def add(lens):
            cmd = lens.get("command") if isinstance(lens, dict) else None
            how = usable(cmd)
            if not how:
                return
            n = len(self._lens_do)
            key = f"l{i}:{n}"
            self._lens_do[key] = (how, cmd)
            line = int(((lens.get("range") or {}).get("start") or {}).get("line", 0))
            lenses.append({"line": line, "title": str(cmd.get("title", ""))[:60], "key": key})

        def got(result, error):
            todo = [x for x in result if isinstance(x, dict)][:400] if isinstance(result, list) else []
            waiting = [0]

            def done():
                if d in self._docs:
                    self.lensed.emit(self._docs.index(d), sorted(lenses, key=lambda x: (x["line"], x["title"])))
            for lens in todo:
                if lens.get("command") or not resolve:
                    add(lens)
                else:
                    waiting[0] += 1

                    def back(r, e, lens=lens):
                        add(r if isinstance(r, dict) else lens)
                        waiting[0] -= 1
                        if not waiting[0]:
                            done()
                    c.request("codeLens/resolve", lens, back)
            if not waiting[0]:
                done()
        c.request("textDocument/codeLens", {"textDocument": {"uri": d.uri}}, got)

    @Slot(str, result=str)
    def useLens(self, key: str) -> str:
        """A lens clicked: run its test, list its references, ask the helper to do it, or run cargo's command.
        Returns the panel that shows what came of it ("tests", "search", "terminal" or "")."""
        how, what = getattr(self, "_lens_do", {}).get(key, ("", None))
        if how == "test":
            self.runTests([what])
            return "tests"
        elif how == "refs":
            args = what.get("arguments") or []
            hits = []
            for loc in args[2] if isinstance(args[2], list) else []:
                path = QUrl(loc.get("uri", "")).toLocalFile()
                start = ((loc.get("range") or {}).get("start") or {})
                text = ""
                try:
                    text = Path(path).read_text(encoding="utf-8", errors="replace").split("\n")[int(start.get("line", 0))][:400]
                except (OSError, IndexError, ValueError):
                    pass
                hits.append({"path": path, "line": int(start.get("line", 0)), "col": int(start.get("character", 0)), "length": 0, "text": text})
            self._show_refs(str(what.get("title", "")), hits, exact=True)
            return "search"
        if how == "server":
            c = next((x for x in self._servers.values() if x and x.up), None)
            if c:
                c.request("workspace/executeCommand", {"command": what["command"], "arguments": what.get("arguments") or []},
                          lambda r, e: self.said.emit(str(e.get("message", e)) if isinstance(e, dict) else str(e), True) if e else None)
            return ""
        if how == "cargo":
            spec = (what.get("arguments") or [{}])[0] or {}
            args = (spec.get("args") or {}) if isinstance(spec, dict) else {}
            parts = ["cargo"] + [str(a) for a in args.get("cargoArgs") or []]
            if args.get("executableArgs"):
                parts += ["--"] + [str(a) for a in args["executableArgs"]]
            self.run(shlex.join(parts))
            return "terminal"
        return ""

    @Slot(int, int, int, int)
    def highlights(self, i: int, line: int, col: int, ticket: int) -> None:
        """Each use of the name at the cursor as the helper knows it (the same variable, not every word spelled the
        same): highlighted(tab, ticket, [[offset, length]…]), to the editor that asked."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("documentHighlightProvider"):
            return
        self._push_changes()

        def got(result, error):
            if not isinstance(result, list) or d not in self._docs:
                return
            lines = d.text.split("\n")
            starts = [0]
            for ln in lines:
                starts.append(starts[-1] + len(ln) + 1)

            def at(p):
                row = p.get("line", 0)
                return len(d.text) if row >= len(lines) else starts[row] + more.from16(lines[row], p.get("character", 0))
            out = []
            for h in result[:300]:
                r = h.get("range") if isinstance(h, dict) else None
                if isinstance(r, dict) and isinstance(r.get("start"), dict) and isinstance(r.get("end"), dict):
                    a, b = at(r["start"]), at(r["end"])
                    if b > a:
                        out.append([a, b - a])
            self.highlighted.emit(self._docs.index(d), ticket, out)
        c.request("textDocument/documentHighlight", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    def _word_completions(self, d: Doc, line: int, col: int) -> list:
        """Without a language server: the words already in the file that start like this one."""
        lines = d.text.split("\n")
        here = lines[line][:max(0, col)] if 0 <= line < len(lines) else ""
        m = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", here)
        prefix = m.group() if m else ""
        if len(prefix) < 2:
            return []
        low = prefix.lower()
        lo = max(0, line - self.NEAR) if len(lines) > 2 * self.NEAR else 0      # (a long file: the words near here, not all of it each time)
        near = d.text if lo == 0 and len(lines) <= 2 * self.NEAR else "\n".join(lines[lo:line + self.NEAR])
        words = {w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", near) if w.lower().startswith(low[:1]) and w != prefix} | \
                {w for w in LANGS.get(d.lang, LANGS["Text"])[3].split() if w.lower().startswith(low[:1]) and w != prefix}
        items = [{"label": w, "insert": w, "detail": "", "kind": 14 if w in LANGS.get(d.lang, LANGS["Text"])[3].split() else 1, "sort": w, "rank": 0} for w in sorted(words)]
        return self._ranked(d, line, items, lines)[:400]

    @Slot(int, int, int)
    def definition(self, i: int, line: int, col: int) -> None:
        self.goTo(i, line, col, "definition")

    NAV = {"definition": ("textDocument/definition", "definitionProvider", "definitions"),
           "implementation": ("textDocument/implementation", "implementationProvider", "implementations"),
           "typeDefinition": ("textDocument/typeDefinition", "typeDefinitionProvider", "type definitions"),
           "declaration": ("textDocument/declaration", "declarationProvider", "declarations")}
    resultsShown = Signal()                              # places were listed in the Search panel: the window shows it

    @staticmethod
    def _locations(result) -> list:
        """An answer of Locations or LocationLinks (or one of either) as [(path, line, col)]."""
        rows = result if isinstance(result, list) else [result] if isinstance(result, dict) else []
        out = []
        for loc in rows:
            if not isinstance(loc, dict):
                continue
            uri = loc.get("uri") or loc.get("targetUri")
            rng = loc.get("range") or loc.get("targetSelectionRange") or loc.get("targetRange") or {}
            start = rng.get("start", {})
            path = QUrl(uri).toLocalFile() if uri else ""
            if path and (path, start.get("line", 0), start.get("character", 0)) not in out:
                out.append((path, int(start.get("line", 0)), int(start.get("character", 0))))
        return out

    @Slot(int, int, int, str)
    def goTo(self, i: int, line: int, col: int, kind: str) -> None:
        """F12 (definition), Ctrl+F12 (implementations), Go to Type Definition, Go to Declaration: one place is
        jumped to; several are listed in the Search panel."""
        if not 0 <= i < len(self._docs) or kind not in self.NAV:
            return
        d = self._docs[i]
        method, cap, what = self.NAV[kind]
        c = self._client_for(d, start=False)
        if c and not c.up:
            self._once_ready(c, lambda: self.goTo(i, line, col, kind), lambda: self._guess_definition(d, line, col) if kind == "definition" else None)
            return
        if not c or (kind != "definition" and not c.caps.get(cap)):
            if kind == "definition":
                self._guess_definition(d, line, col)
            else:
                self.said.emit(f"Going to {what} needs a language helper that knows them ({d.lang}'s here doesn't).", True)
            return
        self._push_changes()
        name = self._word_at(d, line, col)

        def got(result, error):
            places = self._locations(result)
            if not places:
                if kind == "definition":
                    self._guess_definition(d, line, col)
                else:
                    self.said.emit(f"No {what} of “{name}” found.", False)
                return
            if len(places) == 1:
                self.openFile(places[0][0], True, places[0][1], places[0][2])
                return
            hits, texts = [], {}
            for path, ln, ch in places[:500]:
                if path not in texts:
                    open_doc = next((x for x in self._docs if x.path == path), None)
                    try:
                        texts[path] = (open_doc.text if open_doc else Path(path).read_text(encoding="utf-8", errors="replace")).split("\n")
                    except OSError:
                        texts[path] = []
                hits.append({"path": path, "line": ln, "col": ch, "length": len(name), "text": texts[path][ln][:400] if ln < len(texts[path]) else ""})
            self._show_refs(name, hits, exact=True)
            self._results_title = f"{len(hits)} {what} of “{name}”"
            self.searchDone.emit()
            self.resultsShown.emit()
        c.request(method, {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    # ---------------------------------------------------------------- peek: the definition shown where you are
    peeked = Signal(int, "QVariantMap")                  # tab, {path, name, line, first, text, lang}: a few lines around it

    @Slot(int, int, int)
    def peek(self, i: int, line: int, col: int) -> None:
        """Show the definition of what's under the cursor without leaving the file (the helper's answer, else the
        project searched for a definition of that name)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]

        def show(path: str, at: int) -> None:
            try:
                other = next((x for x in self._docs if x.path == path), None)
                text = other.text if other else Path(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                return
            lines = text.split("\n")
            first = max(0, at - 3)
            try:
                name = os.path.relpath(path, self._root) if self._root and Path(path).is_relative_to(self._root) else path
            except ValueError:
                name = path
            self.peeked.emit(i, {"path": path, "name": name, "line": at, "first": first, "text": "\n".join(line[:400] for line in lines[first:first + 14]),
                                 "lang": language_of(path, text[:200])})

        c = self._client_for(d, start=False)
        if not c:
            self._guess_definition(d, line, col, show)
            return
        self._push_changes()

        def got(result, error):
            loc = result[0] if isinstance(result, list) and result else result
            if not loc:
                self._guess_definition(d, line, col, show)
                return
            path = QUrl(loc.get("uri") or loc.get("targetUri") or "").toLocalFile()
            if path:
                show(path, int(((loc.get("range") or loc.get("targetSelectionRange") or {}).get("start") or {}).get("line", 0)))
        c.request("textDocument/definition", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    # ---------------------------------------------------------------- inlay hints: what the helper adds beside the code
    hinted = Signal(int, "QVariantList")                 # tab, [{line, text}]: hints gathered to the end of their line

    @Slot(int, int, int)
    def inlayHints(self, i: int, first: int, last: int) -> None:
        """Ask the helper for the hints on these lines (parameter names, inferred types). They come back gathered at
        the end of each line, since Code's editor can't put words between yours."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.inlayHints.enabled"):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("inlayHintProvider"):
            return
        self._push_changes()
        first, last = max(0, first), max(first, min(last, first + 400))

        def got(result, error):
            rows = {}
            for h in result if isinstance(result, list) else []:
                if not isinstance(h, dict):
                    continue
                label = h.get("label")
                label = "".join(str(p.get("value", "")) for p in label if isinstance(p, dict)) if isinstance(label, list) else str(label or "")
                pos = h.get("position") or {}
                if label.strip():
                    rows.setdefault(int(pos.get("line", 0)), []).append((int(pos.get("character", 0)), label.strip().strip(":").strip() if h.get("kind") == 2 else label.strip()))
            lines = d.text.split("\n")
            out = []
            for ln, hints in sorted(rows.items()):
                if 0 <= ln < len(lines):
                    hints.sort()
                    out.append({"line": ln, "text": "  ".join(text for _, text in hints)[:160]})
            if d in self._docs:
                self.hinted.emit(self._docs.index(d), out)
        c.request("textDocument/inlayHint", {"textDocument": {"uri": d.uri}, "range": {"start": {"line": first, "character": 0}, "end": {"line": last + 1, "character": 0}}}, got)

    @Slot(int)
    def semantic(self, i: int) -> None:
        """Ask the helper what each name in tab i is (semantic tokens), when the text changed since it last said: the
        styler lays its colours over its own."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.semanticHighlighting.enabled"):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        prov = c.caps.get("semanticTokensProvider") if c and c.up else None
        styler = getattr(d, "styler", None)
        if not isinstance(prov, dict) or not prov.get("full") or styler is None or len(d.text) > 3_000_000:
            return
        if getattr(d, "sem_asked", None) == (d.version, id(c)):
            return
        self._push_changes()
        d.sem_asked, version = (d.version, id(c)), d.version
        types = [str(t) for t in ((prov.get("legend") or {}).get("tokenTypes") or [])]

        def got(result, error):
            if error or not isinstance(result, dict) or d not in self._docs or d.version != version:
                if d.version != version and d in self._docs:   # (changed meanwhile: what it said is for older text; asked again)
                    d.sem_asked = None
                    QTimer.singleShot(400, lambda: self.semantic(self._docs.index(d)) if d in self._docs else None)
                return
            lines = d.text.split("\n")
            st = getattr(d, "styler", None)
            if st is not None:
                try:
                    st.set_semantic(decode_semantic(result.get("data") or [], types, lines), lines)
                except RuntimeError:                            # (the editor went meanwhile)
                    pass
        c.request("textDocument/semanticTokens/full", {"textDocument": {"uri": d.uri}}, got)

    # ---------------------------------------------------------------- folding
    folded = Signal(int)                                 # tab: what is folded changed (the editor lays its text out again)

    def _text_doc(self, d: Doc):
        return d.styler.document() if getattr(d, "styler", None) is not None else None

    def _fold_ranges(self, d: Doc, now: bool = False) -> list:
        tab = self._tab_width(d)
        return self._far(d, "folds", lambda text: more.fold_ranges(text, tab), now)

    @Slot(int, result="QVariantList")
    def foldRanges(self, i: int) -> list:
        """[[start, end]…]: the lines that can be folded away under their first."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.folding"):
            return []
        return [list(r) for r in self._fold_ranges(self._docs[i])]

    @Slot(int, result="QVariantList")
    def hiddenOf(self, i: int) -> list:
        """[[first, last]…]: the runs of lines that are folded away now, in order."""
        doc = self._text_doc(self._docs[i]) if 0 <= i < len(self._docs) else None
        out = []
        if doc is None:
            return out
        block, n, run = doc.firstBlock(), 0, None
        while block.isValid():
            if not block.isVisible():
                run = [n, n] if run is None else [run[0], n]
            elif run is not None:
                out.append(run)
                run = None
            block, n = block.next(), n + 1
        if run is not None:
            out.append(run)
        return out

    def _set_hidden(self, i: int, hide: set, show: set) -> bool:
        """Hide and show lines of tab i's text. Returns whether anything changed (and says so to the window)."""
        doc = self._text_doc(self._docs[i])
        if doc is None:
            return False
        changed = False
        for n in sorted(hide | show):
            block = doc.findBlockByNumber(n)
            want = n not in hide
            if block.isValid() and block.isVisible() != want and (n > 0 or want):
                block.setVisible(want)
                changed = True
        if changed:
            doc.markContentsDirty(0, doc.characterCount())
            self.folded.emit(i)
        return changed

    @Slot(int, int)
    def toggleFold(self, i: int, line: int) -> None:
        """Fold what's under this line, or unfold it if it is folded."""
        if not 0 <= i < len(self._docs):
            return
        run = next((r for r in self.hiddenOf(i) if r[0] == line + 1), None)
        if run:
            self._set_hidden(i, set(), set(range(run[0], run[1] + 1)))
            return
        r = more.fold_range_at(self._fold_ranges(self._docs[i], now=True), line)
        if r and self.setting("editor.folding"):
            self._set_hidden(i, set(range(r[0] + 1, r[1] + 1)), set())

    @Slot(int, int)
    def foldAt(self, i: int, line: int) -> None:
        if 0 <= i < len(self._docs) and not any(r[0] == line + 1 for r in self.hiddenOf(i)):
            self.toggleFold(i, line)

    @Slot(int, int)
    def unfoldAt(self, i: int, line: int) -> None:
        """Show a line that is folded away (with the rest of its fold), or what's folded under it."""
        if not 0 <= i < len(self._docs):
            return
        run = next((r for r in self.hiddenOf(i) if r[0] - 1 <= line <= r[1]), None)
        if run:
            self._set_hidden(i, set(), set(range(run[0], run[1] + 1)))

    @Slot(int)
    def foldAll(self, i: int) -> None:
        if 0 <= i < len(self._docs) and self.setting("editor.folding"):
            hide = set()
            for start, end in self._fold_ranges(self._docs[i], now=True):
                hide.update(range(start + 1, end + 1))
            self._set_hidden(i, hide, set())

    @Slot(int)
    def unfoldAll(self, i: int) -> None:
        if 0 <= i < len(self._docs):
            self._set_hidden(i, set(), {n for r in self.hiddenOf(i) for n in range(r[0], r[1] + 1)})

    @Slot(int)
    def checkFolds(self, i: int) -> None:
        """After the text changed: nothing stays hidden unless a line that can still be folded stands over it (text
        you can't see, with no way to bring it back, must never be)."""
        if not 0 <= i < len(self._docs):
            return
        runs = self.hiddenOf(i)
        if not runs:
            return
        starts = {start: end for start, end in self._fold_ranges(self._docs[i])}
        orphans = set()
        for first, last in runs:
            if starts.get(first - 1, -1) < last:
                orphans.update(range(first, last + 1))
        if orphans:
            self._set_hidden(i, set(), orphans)

    # ---------------------------------------------------------------- Emmet
    @Slot(int, str, result="QVariantMap")
    def emmetAt(self, i: int, before: str) -> dict:
        """Tab after an abbreviation in HTML or CSS: {back: how many characters of it to replace, body: the snippet},
        or {} when what's before the cursor isn't one."""
        if not 0 <= i < len(self._docs):
            return {}
        lang = self._docs[i].lang
        kind = "css" if lang == "CSS" else "html" if lang in ("HTML", "PHP", "Vue", "Svelte", "XML") or Path(self._docs[i].path).suffix in (".jsx", ".tsx", ".html", ".htm", ".vue") else ""
        if not kind:
            return {}
        abbr = emmet.abbreviation_before(before[-400:], kind)
        body = (emmet.expand_css(abbr) if kind == "css" else emmet.expand(abbr)) if abbr else None
        return {"back": len(abbr), "body": body} if body else {}

    # ---------------------------------------------------------------- a file's history
    @Slot(int, result="QVariantList")
    def historyOf(self, i: int) -> list:
        return more.history_list(self._docs[i].path) if 0 <= i < len(self._docs) else []

    @Slot(int, str, result="QVariantList")
    def historyDiff(self, i: int, ident: str) -> list:
        """The changes from a kept version to the text now, as rows for the diff sheet."""
        old = more.history_read(self._docs[i].path, ident) if 0 <= i < len(self._docs) else None
        return diff_rows(more.history_diff(old, self._docs[i].text)) if old is not None else []

    @Slot(int, str, result=bool)
    def historyRestore(self, i: int, ident: str) -> bool:
        """Put a kept version's text back in the editor (not saved until you save; undo brings back what was there)."""
        old = more.history_read(self._docs[i].path, ident) if 0 <= i < len(self._docs) else None
        if old is None or self._docs[i].read_only:
            return False
        if old != self._docs[i].text:
            self._edit_text(i, [[0, len(self._docs[i].text), old.replace("\r\n", "\n")]])
        return True

    def _guess_definition(self, d: Doc, line: int, col: int, show=None) -> None:
        lines = d.text.split("\n")
        if not 0 <= line < len(lines):
            return
        text = lines[line]
        m = next((m for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", text) if m.start() <= col <= m.end()), None)
        if not m:
            return
        name = m.group()
        pat = re.compile(rf"^\s*(?:async\s+)?(?:def|class|function|func|fn|struct|enum|interface|type|const|let|var)\s+{re.escape(name)}\b")
        for n, l in enumerate(lines):
            if pat.match(l):
                if show:
                    show(d.path, n)
                else:
                    self.jump.emit(self._docs.index(d), n, l.find(name))
                return
        self.said.emit(f"Couldn't find where “{name}” is made.", True)

    @Slot(int, int, int)
    def hover(self, i: int, line: int, col: int, before: str = "") -> None:
        """What the thing at a place is (the language's helper), shown as a tip; `before`: said first (a problem
        there)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.caps.get("hoverProvider", True):
            if before:
                self.hoverText.emit(i, before)
            return

        def got(result, error):
            text = ""
            if result:
                contents = result.get("contents")
                if isinstance(contents, dict):
                    text = contents.get("value", "")
                elif isinstance(contents, list):
                    text = "\n\n".join(x.get("value", "") if isinstance(x, dict) else str(x) for x in contents)
                else:
                    text = str(contents or "")
            text = "\n\n---\n\n".join(t for t in (before, text.strip()[:3000]) if t)
            if text:
                self.hoverText.emit(i, text)
        c.request("textDocument/hover", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    @Slot(int, int, int)
    def restAt(self, i: int, line: int, col: int) -> None:
        """The pointer rests on the code: while paused, what the expression there holds; otherwise the problem
        there, if any, and what the helper says it is."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        q, _ = self._qdoc(i)
        if q is not None:
            text = q.findBlockByNumber(line).text() if 0 <= line < q.blockCount() else ""
        else:
            lines = d.text.split("\n")
            text = lines[line] if 0 <= line < len(lines) else ""
        if self._dbg.state == "stopped" and d.path:                    # (any file: worked out in the frame that's paused)
            expr = debug_expression(text, col)
            if expr:
                self._rest = (i, expr)
                self._dbg.hover(expr)
            return
        here = [p for p in d.problems if (p["line"], p["col"]) <= (line, col) <= (p["endLine"], max(p["endCol"], p["col"] + 1))]
        before = "\n\n".join(f"**{('Error', 'Warning', 'Note', 'Hint')[max(1, min(4, int(p.get('severity', 1)))) - 1]}:** {p['message']}"
                               + (f" ({p['source']})" if p.get("source") else "") for p in here[:3])
        if not debug_expression(text, col) and not before:
            return
        self.hover(i, line, col, before)

    def _hovered(self, expr: str, value: str) -> None:
        rest = getattr(self, "_rest", None)
        if rest and rest[1] == expr and value:
            self.hoverText.emit(rest[0], f"**{expr}**\n\n```\n{value}\n```")

    @Slot(int)
    def format(self, i: int, then=None) -> None:
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.caps.get("documentFormattingProvider"):
            if then:
                then()
                return
            self.said.emit("No formatter for this kind of file.", True)
            return
        self._push_changes()

        def got(result, error):
            if not result:
                if then:
                    then()
                    return
                self.said.emit("Already tidy.", False)
                return
            if not isinstance(result, list) or not all(lsp_edit_ok(e) for e in result):
                if then:
                    then()
                return
            lines = d.text.split("\n")
            offsets = [0]
            for ln in lines:
                offsets.append(offsets[-1] + len(ln) + 1)

            def at(p):
                row = min(p["line"], len(lines))
                return len(d.text) if row >= len(lines) else offsets[row] + more.from16(lines[row], p["character"])
            if d in self._docs:
                self._edit_text(self._docs.index(d), [[at(e["range"]["start"]), max(at(e["range"]["start"]), at(e["range"]["end"])), e["newText"]] for e in result])
            if then:
                then()
        c.request("textDocument/formatting", {"textDocument": {"uri": d.uri}, "options": {"tabSize": len(self._unit(d).replace("\t", " " * self._tab_width(d))), "insertSpaces": self._unit(d) != "\t"}}, got)



    # ---------------------------------------------------------------- blame and history
    @Slot(int, result="QVariantList")
    def blame(self, i: int) -> list:
        """Who last changed each line of a file, and when: [{sha, short, author, when, summary, first}] a line; lines
        not committed yet say so. `first` marks where a run of lines from one commit starts."""
        if not (0 <= i < len(self._docs)) or not self._root or not self._git:
            return []
        d = self._docs[i]
        try:
            r = subprocess.run(["git", "-C", str(self._root), "blame", "--porcelain", "--contents", "-", "--", str(Path(d.path).relative_to(self._root))],
                               input=d.text, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        except (OSError, subprocess.SubprocessError, ValueError):
            return []
        if r.returncode != 0:
            return []
        out, prev = [], None
        now = time.time()
        for b in parse_blame(r.stdout):
            mine = b["sha"].startswith("0000000")
            out.append({"sha": "" if mine else b["sha"], "short": "" if mine else b["sha"][:7], "author": "You" if mine else b["author"],
                        "when": "not committed" if mine else ago(b["time"], now), "summary": "" if mine else b["summary"], "first": b["sha"] != prev})
            prev = b["sha"]
        return out

    @Slot(int, result=str)
    def relOf(self, i: int) -> str:
        """An open file's path inside the project ("" when it isn't in it): for This File's History."""
        if not self._root or not (0 <= i < len(self._docs)):
            return ""
        path = self._docs[i].path or ""
        return os.path.relpath(path, self._root) if path.startswith(str(self._root) + os.sep) else ""

    @Slot(str, result="QVariantList")
    def history(self, rel: str) -> list:
        """The project's commits (or one file's, following renames), newest first, with a lane graph to draw."""
        if not self._root or not self._git:
            return []
        args = ["log", "--format=%H%x1f%h%x1f%an%x1f%at%x1f%s%x1f%P%x1f%D", "-n", "300"]
        args += (["--follow", "--", rel] if rel else ["--all", "--date-order"])
        try:
            out = git(self._root, *args, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        now = time.time()
        rows = lane_graph(parse_log(out)) if not rel else [dict(c, lane=0, width=1, down=[[0, 0]]) for c in parse_log(out)]
        for c in rows:
            c["when"] = ago(c["time"], now)
        return rows

    @Slot(str, str, result="QVariantList")
    def commitRows(self, sha: str, rel: str) -> list:
        if not self._root or not re.fullmatch(r"[0-9a-f]{4,40}", sha or ""):
            return []
        try:
            out = git(self._root, "show", "--format=", "--no-color", "--no-ext-diff", "-U3", sha, *(["--", rel] if rel else []), timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        return show_rows(out)

    @Slot(str, result="QVariantMap")
    def commitInfo(self, sha: str) -> dict:
        if not self._root or not re.fullmatch(r"[0-9a-f]{4,40}", sha or ""):
            return {}
        try:
            out = git(self._root, "show", "-s", "--format=%H%x1f%an%x1f%ae%x1f%at%x1f%B", sha, timeout=10).stdout
            stat = git(self._root, "show", "--format=", "--numstat", sha, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return {}
        f = out.split("\x1f")
        if len(f) < 5:
            return {}
        files = []
        for line in stat.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                files.append({"path": parts[2], "added": parts[0], "removed": parts[1]})
        return {"sha": f[0], "author": f[1], "email": f[2], "when": time.strftime("%-d %b %Y, %H:%M", time.localtime(min(as_int(f[3]), 2 ** 31))), "message": f[4].strip(), "files": files}

    # ---------------------------------------------------------------- tests
    testsChanged = Signal()

    def _tests_init(self) -> None:
        if not hasattr(self, "_tests"):
            self._tests, self._test_status, self._test_kind, self._test_busy, self._test_out, self._test_proc = [], {}, "", "", "", None

    @Slot()
    def discoverTests(self) -> None:
        """Find the project's tests, of every kind it has (GUT, gdUnit4, dotnet test, cargo, go, pytest, CTest), in the
        background."""
        self._tests_init()
        root = self._root
        kinds = test_frameworks(root)
        self._test_kind = kinds[0] if kinds else ""
        self._test_kinds, self._test_notes = kinds, test_wants(root)
        if not kinds:
            self._tests = []
            self.testsChanged.emit()
            return
        self._test_busy = "Looking for tests…"
        self.testsChanged.emit()

        def work():
            found, notes = [], []
            for kind in kinds:
                try:
                    found += self._find_tests(kind, root, notes)
                except Exception as err:                       # noqa: BLE001 (one kind's trouble never leaves "Looking for tests…" up)
                    notes.append(f"{ct.NAMES[kind]}: couldn't list the tests ({err.__class__.__name__}).")
            self._back.emit(lambda: self._found_tests(found, notes))
        threading.Thread(target=work, daemon=True).start()

    def _find_tests(self, kind: str, root: Path, notes: list) -> list:
        """One kind's tests (in the background thread)."""
        found = []
        if kind == "gut":
            return ct.find_gut(root)
        if kind == "gdunit":
            return ct.find_gdunit(root)
        if kind == "budgets":
            return [{"id": b["id"], "name": b["name"], "file": hbud.FILE, "line": b["line"], "group": "Frame budgets", "kind": "budgets"} for b in hbud.read(root)]
        if kind == "dotnet":
            for proj in ct.dotnet_projects(root):
                r = ct.run_quietly(["dotnet", "test", ct.rel(root, proj), "--list-tests", "--nologo"], root, 900)
                listed = ct.parse_dotnet_list(r.stdout)
                if not listed and r.returncode:
                    notes.append(f"{proj.name}: dotnet test couldn't list its tests. Does it build? (Build shows why.)")
                found += ct.find_dotnet(root, proj, listed)
            return found
        if kind == "ctest":
            build = ct.ctest_build_dir(root)
            if build is None:
                notes.append("CTest: build the project first (Build), then look again.")
                return []
            r = ct.run_quietly(["ctest", "--test-dir", str(build), "--show-only=json-v1"], root, 120)
            return ct.parse_ctest_json(r.stdout, root)
        if kind == "pytest":
            r = subprocess.run([sys.executable if self._python_has_pytest() else "python3", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                               cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            found = parse_pytest_collect(r.stdout, root)
        elif kind == "cargo":
            r = subprocess.run(["cargo", "test", "--", "--list", "--format", "terse"], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            for line in r.stdout.splitlines():
                if line.endswith(": test"):
                    name = line[:-6]
                    found.append({"id": name, "name": name.split("::")[-1], "file": "", "line": 0, "group": "::".join(name.split("::")[:-1]) or "crate"})
        elif kind == "go":
            r = subprocess.run(["go", "test", "-list", ".", "./..."], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            for line in r.stdout.splitlines():
                if re.fullmatch(r"(Test|Example|Benchmark)\w*", line.strip()):
                    found.append({"id": line.strip(), "name": line.strip(), "file": "", "line": 0, "group": "package"})
        for t in found:
            t["kind"] = kind
            if kind in ("cargo", "go"):                     # where each one is, for Rust and Go
                for f in list(root.rglob("*.rs" if kind == "cargo" else "*_test.go"))[:400]:
                    ln = test_line(root, str(f.relative_to(root)), t["name"])
                    if ln or re.search(rf"\b(fn|func)\s+{re.escape(t['name'])}\b", _read(f)):
                        t["file"], t["line"] = str(f.relative_to(root)), ln
                        if kind == "go":
                            t["group"] = str(f.relative_to(root))
                        break
        return found

    def _python_has_pytest(self) -> bool:
        import importlib.util
        return importlib.util.find_spec("pytest") is not None

    def _found_tests(self, found: list, notes: list = ()) -> None:
        self._tests, self._test_busy = found, ""
        self._test_notes = list(getattr(self, "_test_notes", [])) + [n for n in notes if n not in getattr(self, "_test_notes", [])]
        ids = {t["id"] for t in found}
        self._test_status = {k: v for k, v in self._test_status.items() if k in ids}
        self.testsChanged.emit()

    def _test_runs(self, chosen: list, tmp: Path) -> list:
        """What running these tests ([] = all) takes: [{kind, argv, targets, read(code, output) -> {id: result}}],
        a run for each kind (and for each .NET test project)."""
        root, runs = self._root, []
        kinds = list(dict.fromkeys(t["kind"] for t in (chosen or self._tests)))
        for kind in kinds:
            mine = [t for t in chosen if t["kind"] == kind]
            every = [t for t in self._tests if t["kind"] == kind]
            targets = mine or every
            report = str(tmp / f"{kind}.xml")
            if kind == "gut":
                godot = ct.godot_argv(hb.godot_command(root))
                for argv in ct.gut_runs(godot, hb.godot_major(root), root, mine, report):
                    runs.append({"kind": kind, "argv": argv, "targets": targets,
                                 "read": lambda code, out, rp=report, tg=targets: {t["id"]: r for t in tg if (r := ct.gut_result(ct.read_junit(_read(Path(rp))), t))}})
            elif kind == "gdunit":
                godot, rd = ct.godot_argv(hb.godot_command(root)), tmp / "gdunit"
                for argv in ct.gdunit_runs(godot, root, mine, every, str(rd)):
                    runs.append({"kind": kind, "argv": argv, "targets": targets,
                                 "read": lambda code, out, rd=rd, tg=targets: {t["id"]: r for t in tg if (r := ct.gdunit_result(ct.read_junit(ct.gdunit_report(rd)), t))}})
            elif kind == "dotnet":
                for argv, proj, rp in ct.dotnet_runs(root, mine, every, lambda p: str(tmp / (p.replace("/", "_") + ".trx"))):
                    tg = [t for t in targets if t["project"] == proj]
                    runs.append({"kind": kind, "argv": argv, "targets": tg,
                                 "read": lambda code, out, rp=rp, tg=tg: {t["id"]: r for t in tg if (r := ct.dotnet_result(ct.read_trx(_read(Path(rp))), t))}})
            elif kind == "ctest":
                build = ct.ctest_build_dir(root)
                if build is not None:
                    runs.append({"kind": kind, "argv": ct.ctest_runs(build, mine, report)[0], "targets": targets,
                                 "read": lambda code, out, rp=report, tg=targets: {t["id"]: r for t in tg if (r := ct.ctest_result(ct.read_junit(_read(Path(rp))), t))}})
            elif kind == "budgets":
                details = str(tmp / "budgets.json")
                argv = [sys.executable, str(Path(hbud.__file__).resolve()), "run", str(root), "--json", details, "--godot", hb.godot_command(root)] \
                    + (["--only"] + [t["id"] for t in mine] if mine else [])
                runs.append({"kind": kind, "argv": argv, "targets": targets, "read": lambda code, out, dp=details: budget_results(_read(Path(dp)))})
            elif kind == "pytest":
                argv = [sys.executable if self._python_has_pytest() else "python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}"] + [t["id"] for t in mine]
                runs.append({"kind": kind, "argv": argv, "targets": targets,
                             "read": lambda code, out, rp=report, tg=targets: {t["id"]: r for t in tg if (r := junit_for(parse_junit(_read(Path(rp))), t["id"]))}})
            elif kind == "cargo":
                argv = ["cargo", "test"] + ([mine[0]["id"], "--", "--exact"] if len(mine) == 1 else ["--"]) + ["--test-threads=1"]
                runs.append({"kind": kind, "argv": argv, "targets": targets, "read": lambda code, out: parse_cargo(out)})
            elif kind == "go":
                argv = ["go", "test", "-v", "./..."] + (["-run", "^(" + "|".join(re.escape(t["id"]) for t in mine) + ")$"] if mine else [])
                runs.append({"kind": kind, "argv": argv, "targets": targets, "read": lambda code, out: parse_go(out)})
        return runs

    @Slot("QVariantList")
    def runTests(self, ids) -> None:
        """Run some tests (or all, with an empty list): each kind in turn; results come in as each finishes."""
        self._tests_init()
        ids = ids.toVariant() if hasattr(ids, "toVariant") else list(ids)
        if self._test_busy or not self._tests or not self._root:
            return
        if not self._save_first():
            return
        chosen = [t for t in self._tests if t["id"] in ids] if ids else []
        tmp = Path(tempfile.mkdtemp(prefix="huginn-tests-"))
        self._test_queue, self._test_tmp, self._test_stopped = self._test_runs(chosen, tmp), tmp, False
        for run in self._test_queue:
            for t in run["targets"]:
                self._test_status[t["id"]] = {"status": "running", "message": "", "seconds": 0}
        self._test_busy, self._test_out = "Running tests…", ""
        self.testsChanged.emit()
        self._next_test_run()

    def _next_test_run(self) -> None:
        if not getattr(self, "_test_queue", None):
            self._test_busy, self._test_proc = "", None
            if getattr(self, "_test_tmp", None):
                shutil.rmtree(self._test_tmp, ignore_errors=True)
            for k, v in self._test_status.items():          # (a run that was stopped: what it hadn't reached)
                if v.get("status") == "running":
                    self._test_status[k] = {"status": "", "message": "", "seconds": 0}
            failed = sum(1 for v in self._test_status.values() if v.get("status") == "failed")
            passed = sum(1 for v in self._test_status.values() if v.get("status") == "passed")
            self.said.emit(f"{passed} passed" + (f", {failed} failed" if failed else ""), bool(failed))
            self.testsChanged.emit()
            return
        run = self._test_queue.pop(0)
        proc = QProcess(self)
        proc.setWorkingDirectory(str(self._root))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._test_proc = proc
        self._test_out = (self._test_out + ("\n" if self._test_out else "") + "$ " + shlex.join(run["argv"]) + "\n")[-60000:]
        buf = []                                            # this run's own output

        def read():
            chunk = bytes(proc.readAll()).decode(errors="replace")
            buf.append(chunk)
            self._test_out = (self._test_out + chunk)[-60000:]

        def done(code, _st):
            read()
            if getattr(self, "_test_proc", None) is not proc:
                return
            if getattr(self, "_test_stopped", False):
                self._test_stopped = False
                for t in run["targets"]:
                    self._test_status[t["id"]] = {"status": "", "message": "", "seconds": 0}
                self._next_test_run()
                return
            out = "".join(buf)[-200000:]
            try:
                got = run["read"](code, out)
            except Exception:                              # noqa: BLE001  (a report that couldn't be read: as if there were none)
                got = {}
            for t in run["targets"]:
                r = got.get(t["id"])
                if r is None:                               # not in the report: a run that broke before it, or a test it didn't reach
                    r = {"status": "failed", "message": "The run stopped before it reported this test:\n" + "\n".join(out.strip().splitlines()[-12:]),
                         "seconds": 0} if code and not got else {"status": "skipped", "message": "", "seconds": 0}
                self._test_status[t["id"]] = r
            self.testsChanged.emit()
            self._next_test_run()

        def failed_to_start(err):
            if err == QProcess.ProcessError.FailedToStart and getattr(self, "_test_proc", None) is proc:
                self._test_out += f"{run['argv'][0]} couldn't be started.\n"
                done(127, None)
        proc.readyRead.connect(read)
        proc.finished.connect(done)
        proc.errorOccurred.connect(failed_to_start)
        proc.start(run["argv"][0], run["argv"][1:])

    @Slot()
    def stopTests(self) -> None:
        self._test_queue = []                               # what's left doesn't start
        if getattr(self, "_test_proc", None) is not None:
            self._test_stopped = True                       # (what it was running goes back to not run, not failed)
            self._test_proc.kill()

    def _tests_view(self) -> list:
        self._tests_init()
        return [dict(t, **self._test_status.get(t["id"], {"status": "", "message": "", "seconds": 0})) for t in self._tests]

    tests = Property("QVariantList", _tests_view, notify=testsChanged)
    testKind = Property(str, lambda self: getattr(self, "_test_kind", ""), notify=testsChanged)
    testKinds = Property(str, lambda self: ", ".join(ct.NAMES.get(k, k) for k in getattr(self, "_test_kinds", [])), notify=testsChanged)
    testNotes = Property("QVariantList", lambda self: list(getattr(self, "_test_notes", [])), notify=testsChanged)
    testBusy = Property(str, lambda self: getattr(self, "_test_busy", ""), notify=testsChanged)
    testOutput = Property(str, lambda self: getattr(self, "_test_out", ""), notify=testsChanged)

    # ---------------------------------------------------------------- crashes
    crashed = Signal("QVariantMap")          # a crash report was made: the window opens Forge at its line (win.openCrash)

    def crashCheck(self, text: str, log: str = "") -> None:
        """Was that a crash (in what a run printed, or a Godot game's log)? Then a crash report, matched to this project."""
        root = self._root
        if not root or not (text or log):
            return
        try:
            crash = hcrash.read(text) if text else None
        except Exception:                                    # noqa: BLE001 (output that trips a reader isn't a crash to report)
            crash = None
        if text and crash is None:
            return

        def work():
            try:
                got = hcrash.capture(hcrash.project_info(root).get("name") or root.name, text, log, root=str(root))
            except OSError:
                got = {}
            if got:
                self._back.emit(lambda: self._crash_made(got))
        threading.Thread(target=work, daemon=True).start()

    def _crash_made(self, got: dict) -> None:
        key = (got.get("headline"), (got.get("at") or {}).get("rel"), (got.get("at") or {}).get("line0"))
        now = time.time()
        if getattr(self, "_last_crash", None) and self._last_crash[0] == key and now - self._last_crash[1] < 30:
            try:                                            # (the same crash seen twice: by the run's output and by the game's log)
                if got.get("folder"):
                    shutil.rmtree(got["folder"])
                if got.get("zip"):
                    Path(got["zip"]).unlink(missing_ok=True)
            except OSError:
                pass
            return
        self._last_crash = (key, now)
        self._bugs.refresh()
        if got.get("folder"):
            self.crashed.emit(self._bugs.read(got["folder"]))

    @Slot(int, result=str)
    def addBudget(self, i: int) -> str:
        """A frame budget for the scene in tab i, at the end of budgets.toml (made when there's none), opened there."""
        d = self._docs[i] if 0 <= i < len(self._docs) else None
        if d is None or not self._root or not (self._root / "project.godot").is_file():
            return "Frame budgets are for Godot projects."
        if Path(d.path).suffix.lower() not in (".tscn", ".scn"):
            return "Open the scene to give a budget to (a .tscn file), then try again."
        try:
            rel = Path(d.path).resolve().relative_to(self._root.resolve()).as_posix()
        except ValueError:
            return "That scene isn't in this project."
        try:
            line = hbud.add(self._root, "res://" + rel)
        except OSError as e:
            return f"Couldn't write {hbud.FILE}: {e.strerror or e}"
        self.openFile(str(self._root / hbud.FILE), True, line, 0)
        self.discoverTests()
        self.said.emit(f"A 60 fps budget for {Path(d.path).name}: change it in {hbud.FILE}, then run it in Tests.", False)
        return ""

    @Slot(str)
    def openTest(self, tid: str) -> None:
        t = next((x for x in getattr(self, "_tests", []) if x["id"] == tid), None)
        if t and t.get("file"):
            self.openRel(t["file"], int(t.get("line", 0)), 0)

    # ---------------------------------------------------------------- rename and references
    def _word_at(self, d: Doc, line: int, col: int) -> str:
        lines = d.text.split("\n")
        if line >= len(lines):
            return ""
        if line < 0 or col < 0:
            return ""
        near = lines[line][max(0, col - 200):col + 200]      # a name is short: only the text around the cursor is looked at
        at = min(col, 200)
        m = next((m for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", near) if m.start() <= at <= m.end()), None)
        return m.group() if m and len(m.group()) < 200 and m.start() > 0 - (col <= 200) and m.end() < len(near) + (col + 200 >= len(lines[line])) else ""

    @Slot(int, int, int, result=str)
    def wordAt(self, i: int, line: int, col: int) -> str:
        return self._word_at(self._docs[i], line, col) if 0 <= i < len(self._docs) else ""

    @Slot(int, int, int)
    def references(self, i: int, line: int, col: int) -> None:
        """Shift+F12: every place the name under the cursor is used, in the Search panel."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        name = self._word_at(d, line, col)
        if not name:
            return
        c = self._client_for(d, start=False)
        in_scenes = self._scenes.refs(d.path, name) if d.lang == "GDScript" else []   # connections, signals, exported values in scenes

        def with_scenes(hits):
            seen = {(h["path"], h["line"]) for h in hits}
            return hits + [h for h in in_scenes if (h["path"], h["line"]) not in seen]

        def by_words():
            # open files as they are in their tabs (maybe unsaved), the rest of the project as it is on disk
            opened = {x.path for x in self._docs}
            rest = [h for h in (search_files(self._root, name, True, False, True) if self._root else []) if str(self._root / h["path"]) not in opened]
            hits, word = [], re.compile(rf"\b{re.escape(name)}\b")
            for x in sorted(self._docs, key=lambda x: x.path != d.path):
                if x.binary or (self._root and not x.path.startswith(str(self._root)) and x is not d) or name not in x.text:
                    continue
                for n, l in enumerate(x.text.split("\n")):
                    if name in l:
                        hits += [{"path": x.path, "line": n, "col": m.start(), "length": len(name), "text": l[:400]} for m in itertools.islice(word.finditer(l), 50)]
                    if len(hits) >= 2000:                     # (plenty to read: a one-letter name in a huge file would be millions)
                        break
                if len(hits) >= 2000:
                    break
            self._show_refs(name, with_scenes(hits + rest), exact=False)
        if c and not c.up:                                         # still starting: ask once it's ready
            self._once_ready(c, lambda: self.references(i, line, col), by_words)
            return
        if not c or not c.caps.get("referencesProvider"):
            by_words()
            return
        self._push_changes()

        def got(result, error):
            if error or not result:
                by_words()
                return
            hits, texts = [], {}
            for loc in result:
                path = QUrl(loc.get("uri", "")).toLocalFile()
                start = (loc.get("range") or {}).get("start", {})
                ln, col0 = start.get("line", 0), start.get("character", 0)
                if path not in texts:
                    doc = next((x for x in self._docs if x.path == path), None)
                    try:
                        texts[path] = (doc.text if doc else Path(path).read_text(encoding="utf-8", errors="replace")).split("\n")
                    except OSError:
                        texts[path] = []
                lines = texts[path]
                hits.append({"path": path, "line": ln, "col": col0, "length": len(name), "text": lines[ln][:400] if ln < len(lines) else ""})
            self._show_refs(name, with_scenes(sorted(hits, key=lambda h: (h["path"] != d.path, h["path"], h["line"]))), exact=True)
        c.request("textDocument/references", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}, "context": {"includeDeclaration": True}}, got)

    def _show_refs(self, name: str, hits: list, exact: bool) -> None:
        if self._root:                                       # shown like search results: paths inside the project are short
            for h in hits:
                try:
                    h["path"] = str(Path(h["path"]).relative_to(self._root)) if Path(h["path"]).is_absolute() else h["path"]
                except ValueError:
                    pass
        self._results, self._searching, self._searched, self._asked = hits, False, {}, ()
        n = len(hits)
        self._results_title = f"{n} reference{'' if n == 1 else 's'} to “{name}”" + ("" if exact else " (by name)")
        self.searchDone.emit()

    @Slot(int, int, int, str)
    def renameSymbol(self, i: int, line: int, col: int, new: str) -> None:
        """F2: rename the thing under the cursor everywhere it's used (the language server knows where; without one,
        whole words in this file)."""
        new = new.strip()
        if not 0 <= i < len(self._docs) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", new):
            self.said.emit("A name is letters, numbers and _, not starting with a number.", True)
            return
        d = self._docs[i]
        old = self._word_at(d, line, col)
        if not old or old == new:
            return
        c = self._client_for(d, start=False)

        def scenes_too() -> str:
            n = self._scenes.rename_in_scenes(d.path, old, new) if d.lang == "GDScript" else 0
            return f" Also in {n} scene{'s' if n != 1 else ''} (their connections and values)." if n else ""

        def in_this_file():
            text, n = re.subn(rf"\b{re.escape(old)}\b", new, d.text)
            d.text = text
            d.version += 1
            self.textLoaded.emit(i)
            self._changed()
            self.said.emit(f"Renamed {n} use{'s' if n != 1 else ''} in this file (no language helper to look further)." + scenes_too(), False)
        if c and not c.up:
            self._once_ready(c, lambda: self.renameSymbol(i, line, col, new), in_this_file)
            return
        if not c or not c.caps.get("renameProvider"):
            in_this_file()
            return
        self._push_changes()

        def got(result, error):
            if error or not result:
                if error:
                    self.said.emit(f"Couldn't rename: {str(error)[:160]}", True)
                    return
                in_this_file()
                return
            edits = {}
            for change in result.get("documentChanges") or []:
                if "textDocument" in change:
                    edits.setdefault(QUrl(change["textDocument"]["uri"]).toLocalFile(), []).extend(change.get("edits", []))
            for uri, es in (result.get("changes") or {}).items():
                edits.setdefault(QUrl(uri).toLocalFile(), []).extend(es)
            done = self.apply_edits(edits)
            if not self._edits_all:                           # (apply_edits said what wasn't changed, and why)
                return
            self.said.emit(f"Renamed “{old}” to “{new}” in {done} file{'s' if done != 1 else ''}. Open files are changed but not saved." + scenes_too(), False)
        c.request("textDocument/rename", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}, "newName": new}, got)

    def _once_ready(self, client, then, otherwise, wait: int = 8000) -> None:
        """Run `then` when a starting language server is ready, or `otherwise` if it takes too long."""
        done = []

        def go(fn):
            if done:
                return
            done.append(1)
            try:
                client.ready.disconnect(on_ready)
            except (RuntimeError, TypeError):
                pass
            fn()

        def on_ready():
            go(then)
        client.ready.connect(on_ready)
        QTimer.singleShot(wait, lambda: go(otherwise))

    def _edit_target(self, path) -> str:
        """The real path a language edit may change, "" when it may not: inside the open project's folders (every
        workspace folder), links and ".." followed first so neither leads out; with no project open, only a file
        already open in a tab."""
        if not isinstance(path, str) or not path or "\0" in path:
            return ""
        try:
            real = os.path.realpath(path)
        except (OSError, ValueError):
            return ""
        roots = [os.path.realpath(str(r)) for r in (self._roots or ([self._root] if self._root else []))]
        if not roots:
            return real if any(os.path.realpath(x.path) == real for x in self._docs) else ""
        for r in roots:
            try:
                if os.path.commonpath([real, r]) == r:
                    return real
            except ValueError:
                continue
        return ""

    @staticmethod
    def _disk_moved(d: Doc) -> bool:
        """The open file changed on disk since its tab read it (the same check a save makes before replacing it)."""
        try:
            return bool(d.mtime) and abs(os.stat(os.path.realpath(d.path)).st_mtime - d.mtime) > 0.001
        except OSError:
            return False                                      # (gone from disk: the tab is all there is)

    def apply_edits(self, edits: dict, server: bool = False) -> int:
        """LSP text edits per file: open files change in their tabs (unsaved, one undo step); other files are written
        whole (or not at all), or with `server` (a helper asking on its own) opened as unsaved tabs instead, so nothing
        it sends reaches the disk until you save. Every file must be inside the open project (links and ".." can't
        lead out), have the shape LSP gives, and not have changed on disk since its tab read it; if any isn't, nothing
        changes. A file written is first kept in its earlier versions (not written when it can't be: over 2 MB), and
        not written if it changed on disk while it was read. Positions are the server's (lines, and UTF-16 units within
        a line). Returns files changed; `self._edits_all` says whether that was every one asked for."""
        done, plan, refused, why = 0, [], [], set()
        self._edits_all = False
        for path, es in (edits.items() if isinstance(edits, dict) else ()):
            real = self._edit_target(path)
            doc = next((x for x in self._docs if x.path in (path, real)), None) if real else None
            name = Path(str(path)).name or str(path)
            if not real:
                refused.append(name)
                why.add("it's outside the open project")
            elif not isinstance(es, list) or not all(lsp_edit_ok(e) for e in es) or (doc is not None and doc.binary):
                refused.append(name)
                why.add("the change didn't make sense")
            elif doc is not None and self._disk_moved(doc):
                refused.append(name)
                why.add("it changed on disk since it was read")
            else:
                plan.append((real, es, doc))
        if not refused:
            for real, es, doc in plan:
                name = Path(real).name
                if doc is None and server:                    # a helper's own change to a closed file: an unsaved tab, never the disk
                    self.openFile(real, False)
                    doc = next((x for x in self._docs if x.path == real), None)
                    if doc is None or doc.binary:
                        refused.append(name)
                        why.add("it couldn't be opened")
                        continue
                before = None
                try:
                    if doc is not None:
                        text = doc.text
                    else:
                        before = os.stat(real)
                        text = Path(real).read_text(encoding="utf-8", errors="surrogateescape")
                except OSError:
                    refused.append(name)
                    why.add("it couldn't be read")
                    continue
                lines = text.split("\n")
                offsets = [0]
                for ln in lines:
                    offsets.append(offsets[-1] + len(ln) + 1)

                def at(p, lines=lines, offsets=offsets, text=text):
                    row = min(max(0, int(p["line"])), len(lines))
                    if row >= len(lines):
                        return len(text)
                    return offsets[row] + more.from16(lines[row], int(p["character"]))     # (UTF-16 units → Python characters)
                spans = sorted(((at(e["range"]["start"]), at(e["range"]["end"]), e["newText"]) for e in es), key=lambda x: (x[0], x[1]), reverse=True)
                new = text
                for a, b, t in spans:
                    new = new[:a] + t + new[max(a, b):]
                if doc is not None:
                    if not self._doc_edit(doc, [[a, max(a, b), t] for a, b, t in spans]):
                        doc.text = new
                        doc.version += 1
                        self._pending = getattr(self, "_pending", set()) | {self._docs.index(doc)}
                        self._lint.start()
                        self.textLoaded.emit(self._docs.index(doc))
                else:
                    if not more.history_kept(real, text):     # (what it held must be kept first: over 2 MB it can't be)
                        refused.append(name)
                        why.add("its earlier version couldn't be kept")
                        continue
                    try:
                        now = os.stat(real)
                        if (now.st_mtime_ns, now.st_size, now.st_ino) != (before.st_mtime_ns, before.st_size, before.st_ino):
                            refused.append(name)
                            why.add("it changed on disk while it was read")
                            continue
                        import huginn_store
                        if any("\udc80" <= ch <= "\udcff" for ch in new):      # (bytes that weren't UTF-8 go back as they were)
                            huginn_store.write_bytes(real, new.encode("utf-8", "surrogateescape"), mode=None, preserve_mode=True)
                        else:
                            huginn_store.write_text(Path(real), new, mode=None, preserve_mode=True)
                    except OSError:
                        refused.append(name)
                        why.add("it couldn't be written")
                        continue
                done += 1
        if refused:
            self.said.emit(f"A language helper's change {'was' if not done else 'was only partly'} made: "
                           f"{', '.join(refused[:5])}{'…' if len(refused) > 5 else ''} not changed, because {'; or '.join(sorted(why))}.", True)
        self._edits_all = not refused
        self._changed()
        return done

    # ================================================================ round four
    def _doc_edit(self, d: Doc, edits: list, qt_offsets: bool = False, join: bool = False) -> bool:
        """Edits [[start, end, text]] made in an open tab's own document, all as one step of its undo. The editor
        shows them at once and tells the rest of Code through its usual way (the text changed)."""
        styler = getattr(d, "styler", None)
        doc = styler.document() if styler is not None else None
        if doc is None or getattr(d, "cut", False):           # (shown cut: its editor holds something else; the text is changed)
            return False
        base = d.text
        cur = QTextCursor(doc)
        if join:                                              # letters typed one after another: one undo step for the word
            cur.joinPreviousEditBlock()
        else:
            cur.beginEditBlock()
        for a, b, t in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
            a, b = (int(a), int(b)) if qt_offsets else (more.u16(base, int(a)), more.u16(base, int(b)))
            cur.setPosition(max(0, a))
            cur.setPosition(max(0, b), QTextCursor.KeepAnchor)
            cur.insertText(t)
        cur.endEditBlock()
        if d in self._docs and d.qdoc is not doc:             # (the editor's document is followed: it has said so already)
            self.edit(self._docs.index(d), self._doc_text(doc))
        return True

    def _edit_text(self, i: int, edits: list) -> None:
        """Change tab i by offsets into its text: undoably in its editor, or (no editor yet) in the text itself."""
        d = self._docs[i]
        if self._doc_edit(d, edits):
            return
        text = d.text
        for a, b, t in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
            text = text[:a] + t + text[b:]
        d.text = text
        d.version += 1
        self._pending = getattr(self, "_pending", set()) | {i}
        self._lint.start()
        self.textLoaded.emit(i)
        self._changed()

    @Slot(int, "QVariantList", bool)
    def multiEdit(self, i: int, edits, join: bool = False) -> None:
        """Several cursors typing at once: one undo step for all of them (offsets as the editor counts them); a word
        typed at all of them is one step too."""
        if 0 <= i < len(self._docs):
            raw = edits.toVariant() if hasattr(edits, "toVariant") else edits
            if not isinstance(raw, (list, tuple)) or not all(isinstance(e, (list, tuple)) and len(e) == 3 for e in raw):
                return                                     # (each edit is [start, end, text])
            edits = [list(e) for e in raw]
            if not all(isinstance(a, (int, float)) and isinstance(b, (int, float)) and isinstance(t, str) for a, b, t in edits):
                return
            if getattr(self._docs[i], "cut", False):           # (offsets into the cut text the editor shows: not the file's)
                return
            if not self._doc_edit(self._docs[i], edits, qt_offsets=True, join=join):
                self._edit_text(i, edits)

    # ---------------------------------------------------------------- snippets
    @Slot(int, str, str, result="QVariantMap")
    def expandSnippet(self, i: int, body: str, indent: str) -> dict:
        unit = self._unit(self._docs[i]) if 0 <= i < len(self._docs) else "    "
        return more.snippet_parse(body, unit, indent)

    def _with_snippets(self, d: Doc, line: int, col: int, items: list) -> list:
        lines = d.text.split("\n")
        here = lines[line][:max(0, col)] if 0 <= line < len(lines) else ""
        m = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", here)
        prefix = m.group() if m else ""
        if not prefix or re.search(r"[.\w]$", here[:len(here) - len(prefix)]):   # not after a dot
            return items
        return more.snippet_items(d.lang, prefix) + items

    # ---------------------------------------------------------------- what a call wants
    @Slot(int, int, int)
    def signatureAt(self, i: int, line: int, col: int) -> None:
        """The function being called at the cursor, with the argument being typed: from the language server, or
        (Python, without one) from its def in an open file."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)

        def by_hand():
            lines = d.text.split("\n")
            before = "\n".join(lines[max(0, line - 20):line] + [lines[line][:max(0, col)] if 0 <= line < len(lines) else ""])[-4000:]
            depth, k, arg = 0, len(before) - 1, 0
            while k >= 0:
                ch = before[k]
                if ch in ")]}":
                    depth += 1
                elif ch in "([{":
                    if depth == 0:
                        break
                    depth -= 1
                elif ch == "," and depth == 0:
                    arg += 1
                k -= 1
            m = re.search(r"([A-Za-z_]\w*)\s*$", before[:max(0, k)])
            if k < 0 or before[k] != "(" or not m or d.lang != "Python":
                self.signature.emit(i, "", -1, -1, "")
                return
            name = m.group(1)
            for doc in [d] + [x for x in self._docs if x is not d and x.lang == "Python"]:
                dm = re.search(rf"^\s*(?:async\s+)?def\s+{name}\s*\(([^)]*)\)", doc.text, re.M)
                if dm:
                    params = [p.strip() for p in dm.group(1).split(",") if p.strip() and p.strip() not in ("self", "cls")]
                    label = f"{name}({', '.join(params)})"
                    if arg < len(params):
                        s = label.index(params[arg], len(name) + 1)
                        self.signature.emit(i, label, s, s + len(params[arg]), "")
                    else:
                        self.signature.emit(i, label, -1, -1, "")
                    return
            self.signature.emit(i, "", -1, -1, "")
        if not c or not c.up or not c.caps.get("signatureHelpProvider"):
            by_hand()
            return
        self._push_changes()

        def got(result, error):
            sigs = (result or {}).get("signatures") or []
            if error or not sigs:
                by_hand()
                return
            k = min(len(sigs) - 1, int(result.get("activeSignature") or 0))
            sig = sigs[k]
            label = sig.get("label", "")
            params = sig.get("parameters") or []
            p = int(sig.get("activeParameter", result.get("activeParameter") or 0) or 0)
            a = b = -1
            if 0 <= p < len(params):
                pl = params[p].get("label")
                if isinstance(pl, list) and len(pl) == 2:
                    a, b = int(pl[0]), int(pl[1])
                elif isinstance(pl, str) and pl in label:
                    a = label.index(pl, label.find("(") + 1 if "(" in label else 0)
                    b = a + len(pl)
            docs = sig.get("documentation") or ""
            if isinstance(docs, dict):
                docs = docs.get("value", "")
            self.signature.emit(i, label, a, b, str(docs)[:400])
        c.request("textDocument/signatureHelp", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    # ---------------------------------------------------------------- quick fixes
    def _project_modules(self) -> set:
        if not self._root:
            return set()
        out = set()
        for rel in self._active_files()[:20000]:
            p = Path(rel)
            if p.suffix == ".py" and p.stem != "__init__" and len(p.parts) <= 2:
                out.add(p.stem)
            elif p.name == "__init__.py" and len(p.parts) == 2:
                out.add(p.parts[0])
        return out

    @Slot(int, int, int)
    def quickFixes(self, i: int, line: int, col: int) -> None:
        """Ctrl+.: what can be done about the problems on this line (the language server's fixes and our own)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        own = more.python_fixes(d.text, d.problems, line, self._project_modules()) if d.lang == "Python" else []
        self._fixes = {"tab": i, "list": [dict(f, kind="own") for f in own]}
        c = self._client_for(d, start=False)
        here = [p for p in d.problems if p["line"] <= line <= p.get("endLine", p["line"])]
        if not c or not c.up or not c.caps.get("codeActionProvider"):
            self.fixesFound.emit(i, [{"title": f["title"]} for f in self._fixes["list"]])
            return
        self._push_changes()
        diags = [{"range": {"start": {"line": p["line"], "character": p["col"]}, "end": {"line": p["endLine"], "character": p["endCol"]}},
                  "severity": p["severity"], "message": p["message"], "source": p.get("source", "")} for p in here]
        end = len(d.text.split("\n")[line]) if line < len(d.text.split("\n")) else 0

        def got(result, error):
            for a in (result or []) if not error else []:
                if a.get("disabled"):
                    continue
                self._fixes["list"].append({"title": a.get("title", "Fix"), "kind": "lsp", "action": a})
            self.fixesFound.emit(i, [{"title": f["title"]} for f in self._fixes["list"]])
        c.request("textDocument/codeAction", {"textDocument": {"uri": d.uri}, "range": {"start": {"line": line, "character": 0}, "end": {"line": line, "character": end}},
                                              "context": {"diagnostics": diags, "triggerKind": 1}}, got)

    def _workspace_edit(self, edit: dict) -> bool:
        """A WorkspaceEdit a language helper wants made (a fix's own, or one it sends unasked): made only as unsaved
        changes in tabs inside the project (see apply_edits). Whether all of it was made: creating, renaming or
        deleting files isn't, so such an edit isn't made at all."""
        if not isinstance(edit, dict):
            return False
        edits = {}
        for change in edit.get("documentChanges") or []:
            if not isinstance(change, dict) or not isinstance(change.get("textDocument"), dict) or not isinstance(change.get("edits", []), list):
                self.said.emit("A language helper's change wasn't made: it would create, rename or delete files.", True)
                return False
            edits.setdefault(QUrl(str(change["textDocument"].get("uri", ""))).toLocalFile(), []).extend(change.get("edits", []))
        changes = edit.get("changes") or {}
        if not isinstance(changes, dict):
            return False
        for uri, es in changes.items():
            if not isinstance(es, list):
                return False
            edits.setdefault(QUrl(str(uri)).toLocalFile(), []).extend(es)
        if not edits:
            return True
        self.apply_edits(edits, server=True)
        return self._edits_all

    @Slot(int)
    def applyFix(self, k: int) -> None:
        fx = getattr(self, "_fixes", None)
        if not fx or not 0 <= k < len(fx["list"]) or not 0 <= fx["tab"] < len(self._docs):
            return
        f, i = fx["list"][k], fx["tab"]
        d = self._docs[i]
        if f["kind"] == "own":
            self._edit_text(i, more.edits_to_offsets(d.text, f["edits"]))
            return
        a = f["action"]
        if a.get("edit"):
            self._workspace_edit(a["edit"])
        cmd = a.get("command") if isinstance(a.get("command"), dict) else (a if "command" in a and isinstance(a.get("command"), str) else None)
        c = self._client_for(d, start=False)
        if cmd and c:
            c.request("workspace/executeCommand", {"command": cmd["command"], "arguments": cmd.get("arguments") or []}, lambda r, e: None)

    # ---------------------------------------------------------------- merge conflicts
    @Slot(int, result="QVariantList")
    def conflictsOf(self, i: int) -> list:
        return more.conflicts(self._docs[i].text) if 0 <= i < len(self._docs) and "<<<<<<<" in self._docs[i].text else []

    @Slot(int, int, str)
    def resolveConflict(self, i: int, k: int, which: str) -> None:
        """Settle conflict k (or all of them, k < 0): keep ours, theirs or both. One undo step."""
        if not 0 <= i < len(self._docs) or which not in ("ours", "theirs", "both"):
            return
        d = self._docs[i]
        found = more.conflicts(d.text)
        lines = d.text.split("\n")
        starts = [0]
        for l in lines:
            starts.append(starts[-1] + len(l) + 1)
        edits = []
        for n, c in enumerate(found):
            if k >= 0 and n != k:
                continue
            sides = [c["ours"]] if which == "ours" else [c["theirs"]] if which == "theirs" else [c["ours"], c["theirs"]]
            keep = "\n".join(x for x in sides if x != "")
            a, b = starts[c["start"]], min(len(d.text), starts[c["end"] + 1])
            body = keep + ("\n" if keep and b > starts[c["end"]] + len(lines[c["end"]]) else "")
            edits.append([a, b, body])
        if edits:
            self._edit_text(i, edits)
            left = len(more.conflicts(d.text))
            if not left:
                self.said.emit("No conflicts left: save it, then mark it resolved.", False)

    @Slot(str, result=str)
    def markResolved(self, rel: str) -> str:
        """Tell Git a conflicted file is settled (it's added to the commit)."""
        d = next((x for x in self._docs if os.path.relpath(x.path, self._root) == rel), None) if self._root else None
        if d and "<<<<<<<" in d.text and more.conflicts(d.text):
            return "It still has conflicts in it."
        if d and d.dirty:
            i = self._docs.index(d)
            got = self.save(i, False)
            if got:
                return "Save it first."
        return self._git_do("add", "--", rel, then_say=f"{Path(rel).name} marked resolved.")

    # ---------------------------------------------------------------- the outline and sticky scroll
    @Slot(int, result="QVariantList")
    def outline(self, i: int) -> list:
        if not 0 <= i < len(self._docs):
            return []
        return self._scoped_for(i)

    @Slot(int, int, result="QVariantList")
    def crumbsAt(self, i: int, line: int) -> list:
        """Where the cursor is, as the scopes around it (outermost first): Shop › add."""
        if not 0 <= i < len(self._docs) or self._docs[i].binary:
            return []
        inside = [sc for sc in self._scoped_for(i) if sc["line"] <= line <= sc["end"]]
        inside.sort(key=lambda sc: (sc["indent"], sc["line"]))
        return [{"name": sc["name"], "kind": sc.get("kind", ""), "line": sc["line"]} for sc in inside][-4:]

    @Slot(int, int, result="QVariantList")
    def stickyAt(self, i: int, line: int) -> list:
        """The lines that open the scopes the top line of the view is in (pinned at the editor's top), leaving out
        a scope that ends before the line that would show beneath them."""
        if not 0 <= i < len(self._docs):
            return []
        d = self._docs[i]
        keep = []
        for sc in more.enclosing(self._scoped_for(i), line):  # a scope that ends before the line that would show under it goes
            if sc["end"] >= line + len(keep) + 1:
                keep.append(sc)
        q, _ = self._qdoc(i)
        lines = None if q is not None else d.text.split("\n")

        def text_of(n):                                       # (one line, from the document: not the whole text split)
            if lines is not None:
                return lines[n] if n < len(lines) else ""
            return q.findBlockByNumber(n).text()
        return [{"line": sc["line"], "text": text_of(sc["line"]).rstrip()} for sc in keep][-4:]

    # ---------------------------------------------------------------- the project's own rules (.editorconfig)
    def _config(self, d: Doc) -> dict:
        """The rules for this file, in .editorconfig's words: Code's settings (the project's .vscode/settings.json
        over the user's, the language's block first), then the project's .editorconfig over those. Worked out once
        until a setting or a file on disk changes (the window asks after every change it hears of)."""
        key = (getattr(self, "_cfg_gen", 0), d.path, d.lang, self._ec_stamp(d.path))
        if getattr(d, "cfg_cache", (None,))[0] != key:
            d.cfg_cache = (key, self._config_now(d))
        return dict(d.cfg_cache[1])

    _stamps: dict = {}

    @classmethod
    def _ec_stamp(cls, path: str) -> tuple:
        """When each .editorconfig above a file was last changed (a few looks at the folders, not reading them; looked
        at again after half a second)."""
        if path.startswith("untitled:"):
            return ()
        got = cls._stamps.get(path)
        if got is not None and time.monotonic() - got[0] < 0.5:
            return got[1]
        out, here = [], Path(path).parent
        for _ in range(24):
            try:
                st = os.stat(here / ".editorconfig")
                out.append((st.st_mtime_ns, st.st_size))
            except OSError:
                out.append(None)
            if here.parent == here:
                break
            here = here.parent
        if len(cls._stamps) > 500:
            cls._stamps.clear()
        cls._stamps[path] = (time.monotonic(), tuple(out))
        return tuple(out)

    def _config_now(self, d: Doc) -> dict:
        ids = vsc.vs_ids_for(d.lang, LANGS) if d.lang else ()
        get = lambda key: vsc.value(key, self._user, self._proj, ids)                     # noqa: E731
        cfg = {"trim_trailing_whitespace": "true" if get("files.trimTrailingWhitespace") else "false", "insert_final_newline": "true" if get("files.insertFinalNewline") else "false",
               "format_on_save": "true" if get("editor.formatOnSave") else "false", "tab_width": str(get("editor.tabSize"))}
        cfg.update({k: v for k, v in vsc.editor_config(self._proj, ids).items() if k in ("end_of_line",)})
        try:
            own = more.editorconfig_for(d.path) if not d.path.startswith("untitled:") else {}
        except (OSError, ValueError, RecursionError):
            own = {}
        cfg["_own"], cfg["_file"] = bool(own.get("indent_style") or own.get("indent_size")), bool(own)
        cfg.update(own)
        return cfg

    def _unit(self, d: Doc) -> str:
        """What one level of indentation is in this file: what the project's .editorconfig says, else what the file
        already does (unless told not to look), else the setting: so many spaces, or a tab."""
        cfg = self._config(d)
        if cfg.get("_own"):
            unit = more.editorconfig_unit(cfg)
            if unit:
                return unit
        found = ""
        if self.setting("editor.detectIndentation", d):        # (looked at again a while after the text changes, not at each key)
            got, now = getattr(d, "indent_cache", None), time.monotonic()
            if got is None or got[0] != getattr(self, "_cfg_gen", 0) or (got[1] != d.version and (len(d.text) < 50_000 or now - got[2] > 2.0)):
                got = (getattr(self, "_cfg_gen", 0), d.version, now, indent_of(d.text))
                d.indent_cache = got
            found = got[3]
        return found or (" " * int(self.setting("editor.tabSize", d)) if self.setting("editor.insertSpaces", d) else "\t")

    def _tab_width(self, d: Doc) -> int:
        cfg = self._config(d)
        try:
            w = int(cfg.get("tab_width") or (cfg.get("indent_size") if cfg.get("indent_size") != "tab" else 0) or 4)
            return w if 1 <= w <= 16 else 4
        except ValueError:
            return 4

    # ---------------------------------------------------------------- tidy when saving
    def _tidy_before_save(self, i: int) -> None:
        d = self._docs[i]
        cfg = self._config(d)
        trim, final = cfg.get("trim_trailing_whitespace") == "true", cfg.get("insert_final_newline") == "true"
        if (trim or final) and not d.read_only and not d.binary:
            tidy = more.trim_text(d.text, d.lang, trim, final)
            if tidy != d.text:
                # the smallest change: only the lines that differ, so the cursor and undo stay where they are
                old, new = d.text.split("\n"), tidy.split("\n")
                edits, starts = [], [0]
                for l in old:
                    starts.append(starts[-1] + len(l) + 1)
                for k in range(min(len(old), len(new))):
                    if old[k] != new[k]:
                        edits.append([starts[k], starts[k] + len(old[k]), new[k]])
                if len(new) > len(old):
                    edits.append([len(d.text), len(d.text), "\n" + "\n".join(new[len(old):]) if d.text else "\n".join(new[len(old):])])
                elif len(new) < len(old):
                    edits.append([starts[len(new)] - 1, len(d.text), ""])
                self._edit_text(i, edits)

    @Slot(str, bool)
    def setOption(self, key: str, on: bool) -> None:
        for name in {"formatOnSave": ("editor.formatOnSave",), "trimOnSave": ("files.trimTrailingWhitespace", "files.insertFinalNewline"),
                     "guides": ("editor.guides.indentation",), "occurrences": ("editor.occurrencesHighlight",)}.get(key, ()):
            self.setSetting(name, bool(on))

    options = Property("QVariantMap", lambda self: {"formatOnSave": bool(self.setting("editor.formatOnSave")), "trimOnSave": bool(self.setting("files.trimTrailingWhitespace")),
                                                    "guides": bool(self.setting("editor.guides.indentation")), "occurrences": bool(self.setting("editor.occurrencesHighlight")),
                                                    "sticky": bool(self.setting("editor.stickyScroll.enabled")), "folding": bool(self.setting("editor.folding")),
                                                    "inlay": bool(self.setting("editor.inlayHints.enabled")), "inlineValues": bool(self.setting("debug.inlineValues")),
                                                    "brackets": bool(self.setting("editor.bracketPairColorization.enabled")), "lens": bool(self.setting("editor.codeLens")), "grammars": f"on{getattr(self, '_tm_gen', 0)}" if self.setting("huginn.editor.grammars") else "", "ligatures": bool(self.setting("editor.fontLigatures")), "semantic": bool(self.setting("editor.semanticHighlighting.enabled")), "rulers": self.setting("editor.rulers"),
                                                    "autoSave": self.setting("files.autoSave"), "history": bool(self.setting("huginn.localHistory")),
                                                    "keymap": self.setting("huginn.keymap"), "zenNoNumbers": bool(self.setting("zenMode.hideLineNumbers"))},
                       notify=changed)

    # ---------------------------------------------------------------- the minimap
    @Slot(bool)
    def setMinimap(self, on: bool) -> None:
        self._set_user("editor.minimap.enabled", bool(on))
        self._keep()
        self._changed()

    # ---------------------------------------------------------------- debugging
    def _dbg_changed(self) -> None:
        pass

    def _landed(self, path: str, line: int) -> None:
        """The program stopped here: show the file at that line."""
        if not path or not Path(path).exists():
            return
        i = next((k for k, d in enumerate(self._docs) if d.path == path), -1)
        if i < 0:
            self.openFile(path, True, line, 0)
        else:
            self.select(i)
            self.jump.emit(i, line, 0)

    @Slot(int, int)
    def toggleBreakpoint(self, i: int, line: int) -> None:
        if 0 <= i < len(self._docs) and self._docs[i].path:
            self._dbg.toggle(self._docs[i].path, line)
            self._keep()
            self._changed()

    @Slot(int, result="QVariantList")
    def breakpointsOf(self, i: int) -> list:
        return self._dbg.lines_for(self._docs[i].path) if 0 <= i < len(self._docs) else []

    @Slot(int, result="QVariantList")
    def breakpointMarks(self, i: int) -> list:
        """The gutter's breakpoints: [{line, kind ("stop", "condition", "log", "off"), verified, condition, hit, log}]."""
        return self._dbg.marks_for(self._docs[i].path) if 0 <= i < len(self._docs) and self._docs[i].path else []

    @Slot(int, int, str, str, str)
    def editBreakpoint(self, i: int, line: int, condition: str, hit: str, log: str) -> None:
        """Set a breakpoint's condition, hit count or log message (a logpoint): made if there's none on the line."""
        if 0 <= i < len(self._docs) and self._docs[i].path:
            self._dbg.edit(self._docs[i].path, line, condition, hit, log)
            self._keep()
            self._changed()

    @Slot(str, int, bool)
    def enableBreakpoint(self, path: str, line: int, on: bool) -> None:
        self._dbg.enable(path, line, on)
        self._keep()
        self._changed()

    @Slot(str, int)
    def removeBreakpoint(self, path: str, line: int) -> None:
        self._dbg.remove(path, line)
        self._keep()
        self._changed()

    @Property("QVariantList", notify=changed)
    def breakpointList(self) -> list:
        """Every breakpoint for the Debug panel's list: [{path, rel, line, kind, condition, hit, log, on, verified}]."""
        return [dict(b, rel=self._name_of(b["path"])) for b in self._dbg.every()]

    @Slot(str, int)
    def openAt(self, path: str, line: int) -> None:
        """Open a file at a line (a breakpoint in the list, say)."""
        self._landed(path, line)

    @Slot()
    def refreshMarks(self) -> None:
        """The breakpoints changed from the debugger's side (all off, all removed): the gutters draw them again."""
        self._keep()
        self._changed()

    @Slot()
    def keepDebug(self) -> None:
        """The debugger's set-up (watch list, exception choices, function breakpoints) changed: keep it."""
        self._keep()

    @Slot(int, int)
    def runToCursor(self, i: int, line: int) -> None:
        """Carry on to this line (Ctrl+F10), while paused."""
        if not (0 <= i < len(self._docs) and self._docs[i].path):
            return
        if not self._dbg.active:
            self.said.emit("Run to the cursor works while debugging: start with F5.", True)
            return
        if not self._dbg.run_to(self._docs[i].path, line):
            self.said.emit("Pause the program first.", True)

    @Slot(int, result="QVariantList")
    def inlineValuesOf(self, i: int) -> list:
        """While paused, what the variables hold beside the lines of the function that stopped, up to its line:
        [{line, text}] (as VS Code's inline values)."""
        if not (0 <= i < len(self._docs)) or self._dbg.state != "stopped" or self._dbg.whereFile != self._docs[i].path:
            return []
        d, stop = self._docs[i], self._dbg.whereLine
        q, _ = self._qdoc(i)
        if q is not None:                                     # (only the lines it looks at, from the document)
            first = max(0, stop - 60)
            lines = [""] * first + [q.findBlockByNumber(n).text() for n in range(first, min(stop + 1, q.blockCount()))]
        else:
            lines = d.text.split("\n")
        return inline_values(lines, stop, self._dbg.local_values())

    @Slot(str)
    def startDebug(self, program: str = "") -> None:
        """F5: run the current file (or the project's program) under the debugger. Asks for the program once for
        compiled languages (Code guesses the newest one in the build folders)."""
        if self._dbg.active:
            self._dbg.resume()
            return
        chosen = next((c["name"] for c in self._get_launches() if c["chosen"]), "") if not program else ""
        if chosen:
            self.startLaunch(chosen)
            return
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        if d is None:
            self.said.emit("Open the file to debug first.", True)
            return
        if not self._save_first():
            return
        root = self._root or Path(d.path).parent
        if program:
            try:
                import huginn_store
                huginn_store.write_text(root / ".huginn-debug", program + "\n", mode=None, preserve_mode=True)
            except OSError:
                pass
        if (d.path.endswith((".gd", ".tscn"))) and self._root and (self._root / "project.godot").is_file():
            self.debugGame("godot-scene" if d.path.endswith(".tscn") else "godot")   # (GDScript runs inside Godot: debugged through its editor)
            return
        program = program or hd.saved_program(root)
        if d.lang == "C#":
            self._debug_csharp(root, program)
            return
        try:
            argv, launch, name = hd.adapter_for(d.lang, d.path, root, program, prefer=self.setting("huginn.debug.native").lower())
        except LookupError:
            self.askProgram.emit(hd.guess_program(root))
            return
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would debug {Path(d.path).name} with {name}.", False)
            return
        self._debug_start(argv, launch, name, str(root))

    # ---------------------------------------------------------------- C#: netcoredbg, after a build
    askNetcoredbg = Signal()                             # the window offers to fetch the C# debugger

    def _debug_csharp(self, root: Path, program: str = "", launch: dict = None) -> None:
        """C#: built first (dotnet build, its output in the Debug console), then run under netcoredbg: a Godot .NET
        game with its Godot, a .NET program as its .dll (or as a launch.json entry says)."""
        if not hd.netcoredbg():
            self.askNetcoredbg.emit()
            return
        if not shutil.which("dotnet"):
            self.said.emit("Debugging C# needs .NET: Forge's Languages › C# adds it.", True)
            return
        if self._demo:
            self.said.emit("Would build, then debug with netcoredbg.", False)
            return

        def built():
            try:
                if launch:
                    argv, lc, name = [hd.netcoredbg(), "--interpreter=vscode"], dict(launch), "netcoredbg"
                else:
                    argv, lc, name = hd.csharp_for(root, program)
            except (LookupError, ValueError) as err:
                self.said.emit(str(err) if isinstance(err, ValueError) else "netcoredbg went missing.", True)
                return
            self._debug_start(argv, lc, name, str(root), what=Path(lc["program"]).name if not (root / "project.godot").is_file() else "the game")
        self._dbg.build_first(["dotnet", "build", "-nologo", "-v", "quiet"], str(root), "the C# code", built)

    @Slot()
    def getNetcoredbg(self) -> None:
        """Fetch netcoredbg (the C# debugger) from its makers' releases on GitHub, then try F5 again."""
        if self._demo:
            self.said.emit("Would fetch netcoredbg.", False)
            return
        self.said.emit("Fetching netcoredbg from GitHub…", False)

        def work():
            try:
                ver = hd.get_netcoredbg()
                self._back.emit(lambda: (self.said.emit(f"netcoredbg is ready ({ver}). Press F5 again to debug.", False), self._changed()))
            except (OSError, ValueError) as err:
                self._back.emit(lambda err=err: self.said.emit(f"netcoredbg couldn't be fetched: {err}", True))
        threading.Thread(target=work, daemon=True).start()

    @Slot(str)
    def debugGame(self, how: str) -> None:
        """Debug the game this project makes: "godot" (its main scene, through Godot's editor), "godot-current" (the
        scene open in the editor), "godot-scene" (the .tscn file in front), "unreal-editor" (Unreal Editor with the
        project, under GDB) or "unreal-game" (the game on its own)."""
        if self._dbg.active:
            self.said.emit("The debugger is already running: stop it first.", True)
            return
        root = self._root
        if root is None:
            self.said.emit("Open the game's project folder first.", True)
            return
        if not self._save_first():
            return
        try:
            if how.startswith("godot"):
                scene = {"godot": "main", "godot-current": "current"}.get(how)
                if scene is None:
                    d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
                    scene = d.path if d is not None else ""
                argv, launch, name = hd.godot_for(root, scene or "main", reachable=(lambda h, p: True) if self._demo else hd.port_open)
                after, what = [], "the game in Godot" if launch["scene"] == "main" else f"{launch['scene']} in Godot"
            elif how in ("unreal-editor", "unreal-game"):
                up = hb.uproject_of(root)
                if up is None:
                    raise ValueError("This isn't an Unreal project (it has no .uproject).")
                engine = hb.unreal_root(up)
                if not engine:
                    raise ValueError("Unreal Engine wasn't found: choose its folder in the Build tab (Unreal: Choose the Engine Folder…).")
                argv, launch, name, after = hd.unreal_for(up, engine, how == "unreal-game")
                what = f"{up.stem} ({'the game' if how == 'unreal-game' else 'in Unreal Editor'})"
            else:
                return
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would debug {what} with {name}.", False)
            return
        self._dbg.start(argv, launch, name, str(root), "launch", what, after=after)

    @Property("QVariantMap", notify=changed)
    def gameDebug(self):
        """Which game debugging this project offers (the palette and the Build tab show these)."""
        root = self._root
        godot = bool(root) and (root / "project.godot").is_file()
        unreal = bool(root) and hb.uproject_of(root) is not None
        return {"godot": godot, "unreal": unreal}

    def _debug_start(self, argv: list, launch: dict, name: str, cwd: str, request: str = "launch", what: str = "") -> None:
        """Start the debugger where the project runs: here, or on the other computer / in the container, where the
        adapter itself is run (so the program, its libraries and its debugger are all the same machine's) and only
        its conversation comes here."""
        door, where, mount = self._place()
        if not where:
            self._dbg.start(argv, launch, name, cwd, request, what)
            return
        there, here = self._place_paths()
        tool = "gdb" if name == "GDB" else "python3"
        code, _out = door.probe(where, "command -v gdb >/dev/null" if tool == "gdb" else "python3 -c 'import debugpy'")
        place = f"in the container “{where['label']}”" if door is hc else f"on {where['spec']}"
        if code == 255:
            self.said.emit(f"Couldn't reach the debugger {place}." + ("" if door is hc else " Is it still connected? (Forge doesn't type passwords: the connection made in the terminal is the one reused.)"), True)
            return
        if code != 0:
            self.said.emit((f"Debugging {place} needs GDB 14 or later there (the gdb package)." if tool == "gdb" else f"Debugging Python {place} needs debugpy there (python3-debugpy, or pip install debugpy)."), True)
            return
        launch = dict(launch)
        for key in ("program", "cwd"):
            if isinstance(launch.get(key), str) and launch[key]:
                launch[key] = there(launch[key]) or launch[key]
        if isinstance(launch.get("args"), list):
            launch["args"] = [there(a) if isinstance(a, str) and a.startswith(str(mount)) else a for a in launch["args"]]
        remote_argv = ["gdb", "-q", "-i", "dap"] if tool == "gdb" else ["python3", "-m", "debugpy.adapter"]
        self._dbg.start(door.adapter_argv(where, remote_argv, there(cwd) if cwd else ""), launch, name, str(Path.home()), request,
                        (what or Path(str(launch.get("program", ""))).name) + f" ({place})", paths=(there, here))

    askProgram = Signal(str)

    # ---------------------------------------------------------------- one Code at a time
    bugAsked = Signal(str)                                    # a bug report to show beside the code (from the game bar, or Valhalla)

    def listen(self, path: str = "", bug: str = "") -> bool:
        """The one Forge: a second start hands what it was given (a folder, a file, a bug report) to the Forge that's
        open, and stops."""
        from PySide6.QtNetwork import QLocalServer, QLocalSocket
        name = f"huginn-code-{os.getuid()}"
        probe = QLocalSocket()
        probe.connectToServer(name)
        if probe.waitForConnected(300):
            probe.write(("open\n" + (str(Path(path).expanduser().resolve()) if path else "") + ("\n" + bug if bug else "")).encode("utf-8"))
            probe.waitForBytesWritten(1000)
            probe.disconnectFromServer()
            return False
        QLocalServer.removeServer(name)
        self._door = QLocalServer(self)
        self._door.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._door.listen(name)

        def came():
            sock = self._door.nextPendingConnection()

            def read():
                msg = bytes(sock.readAll()).decode("utf-8", "replace")
                parts = msg.split("\n")
                target = parts[1].strip() if len(parts) > 1 else ""
                bug_folder = parts[2].strip() if len(parts) > 2 else ""
                if target:
                    if Path(target).is_dir():
                        if not self._root or Path(target).resolve() != self._root.resolve():
                            self.openFolder(target)
                    else:
                        self.openFile(target)
                self.shown.emit()
                if bug_folder:
                    self.bugAsked.emit(bug_folder)
            sock.readyRead.connect(read)
        self._door.newConnection.connect(came)
        return True

    def leaving(self) -> None:
        if self._rep_thread is not None and self._rep_thread.is_alive():      # a Replace All: the file it's on is finished, and no other begun
            self._rep_stop.set()
            self._rep_thread.join(30)
            if self._rep_thread.is_alive() and self._rep["phase"] == "working":      # (a disk or a server that doesn't answer)
                self._state["replaced"] = {"title": "Forge closed while it was replacing", "rows": [], "text": f"It was on file {self._rep['done'] + 1} of "
                                           f"{self._rep['total']} ({self._rep['name']}) and the disk didn't answer. Each file holds either all of its "
                                           "changes or none: search again to see which."}
        if self._rep_told is not None:                        # (nobody has been told yet: said at the next start)
            self._state["replaced"] = dict(self._rep_told, title="When Forge closed: " + self._rep_told["title"][:1].lower() + self._rep_told["title"][1:])
        self._dbg.stop(quiet=True)
        self._keep()
        for s in list(self._servers.values()):          # (a helper stopping takes itself off the list)
            if s:
                s.stop()
        for t in list(self._terms):
            t.stop()
        self._game.close()
        self._shader.close()


class MinimapProvider(QQuickImageProvider):
    """image://minimap/<tab>/<version>: the whole file drawn small, a line every two pixels, words as little bars,
    comments and strings in their own colours: for seeing where you are in a long file."""

    def __init__(self, code: "Code"):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.code = code

    def requestImage(self, ident, size, requested):
        try:
            i = int(ident.split("/")[0])
            d = self.code._docs[i]
        except (ValueError, IndexError):
            return QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
        lines = d.text.split("\n")
        lines = lines[::max(1, -(-len(lines) // 3000))]          # (a long file: every so many lines, so the whole of it is there)
        w, step = 120, 2
        img = QImage(w, max(2, len(lines) * step), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        info = LANGS.get(d.lang)
        comment = info[1] if info else ""
        plain, faint, green, orange = QColor(170, 176, 190, 150), QColor(170, 176, 190, 90), QColor(110, 190, 120, 170), QColor(230, 160, 90, 170)
        p = QPainter(img)
        for n, line in enumerate(lines):
            text = line.expandtabs(4)
            stripped = text.lstrip()
            if not stripped:
                continue
            ink = green if comment and stripped.startswith(comment) else plain
            x = len(text) - len(stripped)
            for m in re.finditer(r"\S+", text[:w]):
                word = m.group()
                c = orange if word[:1] in "\"'`" else ink if ink is green or not word[:1].isalpha() or len(word) > 2 else faint
                p.fillRect(m.start(), n * step, len(word), step - 1 if step > 1 else 1, c)
            del x
        p.end()
        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        return img
