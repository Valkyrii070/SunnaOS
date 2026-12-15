"""Compatibility imports for Forge callers while the QML frontend is in use."""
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
from PySide6.QtCore import Property, QFileSystemWatcher, QKeyCombination, QObject, QProcess, QSizeF, QStandardPaths, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextLayout
from PySide6.QtQuick import QQuickImageProvider
from forge_core import build as hb
import huginn_code_ai as hca
from forge_core import game as hgame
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

from forge_qml.code_languages import (
    ASSOCIATIONS, BORROWED, BUILT, CPP_MARKS, CSHARP_DIR, CSHARP_LS_SHA512, CSHARP_LS_URL, CSHARP_LS_VERSION, EXTRA_BIN,
    GRAMMAR_LANGS, HASH_LINES, HEAVY, LANGS, LANG_PACKS, LIST_LIMIT, LSP_RESTARTS, NEW_NAMES,
    NPM_GROUPS, NPM_LOCK_DIR, NPM_LOCK_PATH, NPM_LOCK_SHA256, NPM_REGISTRY, RUNNERS, SHEBANG,
    STASH_LIMIT, STATE, TEMPLATES, TEXT_LIMIT, TOOLS_HOME, TYPES, TYPESCRIPT_DIR, UNSAVED, _NuGetRedirect, _VEC,
    _fetch_csharp_ls, _install_csharp_ls, _install_npm_tools, _install_tool_snapshot, _language_of, _run_tool_install,
    built_program, cpp_header, fuzzy, grammar_languages, language_of, rank_symbols, which,
)
from forge_core.files import as_float, as_int, make_new
from forge_qml.code_document import Doc, LONG_LINE, SHOWN_OF_LONG, cut_long, indent_of
from forge_qml.code_styling import CodeStyler, _Formats, _rule_settings
from forge_core.lsp import LSP_MAX, LSP_WAIT_MS, SEM_MODS, SEM_TYPES, SERVER_SETTINGS
from forge_qml.code_client import LspClient
from forge_core.lsp_text import doc_text, SEM_KIND, decode_semantic
from forge_core.git_data import VCS_EMPTY, ago, diff_rows, git, lane_graph, parse_blame, parse_hunks, parse_log, parse_status, show_rows
from forge_qml.code_test_data import (
    _read, budget_results, junit_for, parse_cargo, parse_go, parse_junit, parse_pytest_collect, test_framework,
    test_frameworks, test_line, test_wants,
)
from forge_core.expressions import DEBUG_EXPR, INLINE_FLOW, INLINE_HEAD, INLINE_OBJECT, INLINE_WORD, debug_expression, inline_values, lsp_edit_ok
from forge_core.run_command import run_command
from forge_core.search_files import (
    CHANGED_SINCE, LeftAlone, _braces, file_stamp, in_scope, list_files, replace_in_file, same_case, scope_globs,
    search_files, search_text,
)
from forge_qml.code_minimap import MinimapProvider
from forge_qml.code import Code
from forge_qml.code import Code as Backend  # Legacy fallback in code_round9_test.

__all__ = (
    "ASSOCIATIONS", "BORROWED", "BUILT", "Backend", "CHANGED_SINCE", "CPP_MARKS", "CSHARP_DIR", "CSHARP_LS_SHA512", "CSHARP_LS_URL",
    "CSHARP_LS_VERSION", "Code", "CodeStyler", "DEBUG_EXPR", "Doc", "EXTRA_BIN", "GRAMMAR_LANGS", "HASH_LINES", "HEAVY",
    "INLINE_FLOW", "INLINE_HEAD", "INLINE_OBJECT", "INLINE_WORD", "LANGS", "LANG_PACKS", "LIST_LIMIT", "LONG_LINE", "LSP_MAX",
    "LSP_RESTARTS", "LSP_WAIT_MS", "LeftAlone", "LspClient", "MinimapProvider", "NEW_NAMES", "NPM_GROUPS", "NPM_LOCK_DIR",
    "NPM_LOCK_PATH", "NPM_LOCK_SHA256", "NPM_REGISTRY", "Path", "Property", "QColor", "QFileSystemWatcher", "QFont", "QImage",
    "QKeyCombination", "QKeySequence", "QObject", "QPainter", "QProcess", "QQuickImageProvider", "QSizeF", "QStandardPaths",
    "QSyntaxHighlighter", "QTextCharFormat", "QTextCursor", "QTextLayout", "QTimer", "QUrl", "Qt", "RUNNERS", "SEM_KIND",
    "SEM_MODS", "SEM_TYPES", "SERVER_SETTINGS", "SHEBANG", "SHOWN_OF_LONG", "STASH_LIMIT", "STATE", "Signal", "Slot", "TEMPLATES",
    "TEXT_LIMIT", "TOOLS_HOME", "TYPES", "TYPESCRIPT_DIR", "UNSAVED", "VCS_EMPTY", "_Formats", "_NuGetRedirect", "_VEC", "_braces",
    "_fetch_csharp_ls", "_install_csharp_ls", "_install_npm_tools", "_install_tool_snapshot", "_language_of", "_read",
    "_rule_settings", "_run_tool_install", "ago", "as_float", "as_int", "base64", "bisect", "budget_results", "built_program",
    "cpp_header", "ct", "cut_long", "debug_expression", "decode_semantic", "diff_rows", "doc_text", "emmet", "file_stamp",
    "fnmatch", "fuzzy", "git", "grammar_languages", "hashlib", "hb", "hbud", "hc", "hca", "hcrash", "hd", "hdeck", "hgame", "hr",
    "hsp", "hstudio", "huginn_store", "hx", "in_scope", "indent_of", "inline_values", "itertools", "json", "junit_for",
    "lane_graph", "language_of", "list_files", "lsp_edit_ok", "make_new", "more", "nbk", "os", "parse_blame", "parse_cargo",
    "parse_go", "parse_hunks", "parse_junit", "parse_log", "parse_pytest_collect", "parse_status", "rank_symbols", "re",
    "replace_in_file", "run_command", "same_case", "scope_globs", "search_files", "search_text", "shlex", "show_rows", "shutil",
    "subprocess", "sys", "tempfile", "test_framework", "test_frameworks", "test_line", "test_wants", "threading", "time", "tmg",
    "urllib", "urlsplit", "vcs", "vsc", "which",
)
