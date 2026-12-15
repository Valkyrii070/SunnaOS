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
                 "gdscript", [["python3", str(more.APPS_DIR / "huginn_lsp_tcp.py"), "127.0.0.1", "6005"]]),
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
