"""Shared language catalog, including grammars contributed by extensions."""
import os
import re
from pathlib import Path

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


SHEBANG = {"python": "Python", "bash": "Shell", "sh": "Shell", "zsh": "Shell", "node": "JavaScript", "godot": "GDScript"}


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


LSP_RESTARTS = 3   # Bound retries when a language helper repeatedly exits.
