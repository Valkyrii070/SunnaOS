"""Safe theme settings saves in apps/huginn_look.py (backlog item 84, audit F32).

Verifies:
- kdeglobals, kcminputrc, gtk-3.0/settings.ini, gtk-4.0/settings.ini, colors.css, gtk.css, qt.conf and
  ~/.icons/default/index.theme are saved atomically through huginn_store (temp file + fsync + replace + dir fsync).
- Everything Sunna OS didn't write is kept verbatim: comments, bare keys before sections, nested KDE
  [Group][Subgroup] sections, unknown sections, custom keys inside updated sections, and user-chosen fonts.
- File permissions and symlinks are preserved on every updated config file.
- Concurrent theme changes (across threads and across separate processes) cannot mix files from two different themes.
- Mid-write failures (ENOSPC / EIO / os.replace error) leave existing settings untouched, do not write the applied
  stamp, and are reported (raise OSError, stderr message, non-zero exit from CLI), never silently hidden.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/look_safe_save_test.py .
"""
import errno
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp_home = Path(tempfile.mkdtemp(prefix="look-safe-test-"))
share = tmp_home / "share"
cfg = tmp_home / ".config"
data = tmp_home / ".local" / "share"
state_home = tmp_home / ".local" / "state"

os.environ.update(
    HOME=str(tmp_home),
    XDG_CONFIG_HOME=str(cfg),
    XDG_DATA_HOME=str(data),
    XDG_STATE_HOME=str(state_home),
    HUGINN_LOOK_SHARE=str(share),
    QT_QPA_PLATFORM="offscreen",
)
sys.path.insert(0, str(ROOT / "apps"))

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra, flush=True)


try:
    # Generate real theme files from tokens/tokens.json into throwaway share/
    theme_out = tmp_home / "theme"
    gen = subprocess.run([sys.executable, str(ROOT / "tokens" / "gen_theme.py"),
                          str(ROOT / "tokens" / "tokens.json"), str(theme_out)],
                         capture_output=True, text=True)
    check("gen_theme produces colour schemes, Qt and GTK themes", gen.returncode == 0, gen.stderr[-300:])
    (share / "huginn-os").mkdir(parents=True, exist_ok=True)
    os.symlink(theme_out / "qt", share / "huginn-os" / "qt")
    os.symlink(theme_out / "gtk", share / "huginn-os" / "gtk")
    os.symlink(theme_out / "color-schemes", share / "color-schemes")
    for ptheme in ("Huginn", "Huginn-Bifrost", "Huginn-Muspelheim"):
        (share / "icons" / ptheme / "cursors").mkdir(parents=True, exist_ok=True)
        (share / "icons" / ptheme / "cursors" / "default").write_bytes(b"cur")

    import huginn_look as hl  # noqa: E402
    import huginn_store as store  # noqa: E402

    # Avoid invoking external desktop commands (gsettings/dbus-send/gdbus) during unit tests
    hl._run = lambda _cmd: None

    # ======================================================================================== 1. Preserves everything Sunna didn't write, permissions, and symlinks
    cfg.mkdir(parents=True, exist_ok=True)
    real_kde = tmp_home / "dotfiles" / "kdeglobals.real"
    real_kde.parent.mkdir(parents=True, exist_ok=True)
    kde_before = (
        "# Top-level user comment\n"
        "bareKey=keep-me\n"
        "\n"
        "[KFileDialog Settings]\n"
        "# Remember dialog layout\n"
        "Show hidden files=true\n"
        "\n"
        "[Custom][Subgroup]\n"
        "nested=yes\n"
        "\n"
        "[General]\n"
        "; user font comment\n"
        "TerminalApplication=kitty\n"
        "font=Noto Sans,11,-1,5,400,0,0,0,0,0,0,0,0,0,0,1\n"
        "ColorScheme=OldScheme\n"
        "\n"
        "[KDE]\n"
        "SingleClick=false\n"
        "widgetStyle=Breeze\n"
        "\n"
        "[Colors:Window]\n"
        "BackgroundNormal=1,2,3\n"
    )
    real_kde.write_text(kde_before, encoding="utf-8")
    os.chmod(real_kde, 0o640)
    kde_link = cfg / "kdeglobals"
    os.symlink(real_kde, kde_link)

    real_gtk3 = tmp_home / "dotfiles" / "gtk3-settings.ini"
    gtk3_before = (
        "# My GTK3 tweaks\n"
        "[Settings]\n"
        "gtk-enable-animations=0\n"
        "gtk-theme-name=Adwaita\n"
        "\n"
        "[CustomSection]\n"
        "user-key=42\n"
    )
    real_gtk3.write_text(gtk3_before, encoding="utf-8")
    os.chmod(real_gtk3, 0o600)
    (cfg / "gtk-3.0").mkdir(parents=True, exist_ok=True)
    gtk3_link = cfg / "gtk-3.0" / "settings.ini"
    os.symlink(real_gtk3, gtk3_link)

    # Also test ~/.icons/default/index.theme symlink + comments + permissions
    real_cursor = tmp_home / "dotfiles" / "cursor-index.theme"
    real_cursor.write_text("# Cursor choice\n[Icon Theme]\nName=Default\nComment=Keep me\nInherits=Huginn\n", encoding="utf-8")
    os.chmod(real_cursor, 0o640)
    (tmp_home / ".icons" / "default").mkdir(parents=True, exist_ok=True)
    cursor_link = tmp_home / ".icons" / "default" / "index.theme"
    os.symlink(real_cursor, cursor_link)
    (cfg / "kcminputrc").write_text("# Input settings\n[Mouse]\ncursorTheme=Huginn\nXLbInptAccelProfileFlat=true\n", encoding="utf-8")
    os.chmod(cfg / "kcminputrc", 0o640)

    # Track all writes going through huginn_store.write_text
    store_writes = []
    real_write_text = store.write_text

    def _trace_write_text(path, text, *a, **kw):
        store_writes.append((Path(path).name, kw.get("preserve_mode"), kw.get("follow_symlink")))
        return real_write_text(path, text, *a, **kw)

    with patch.object(store, "write_text", side_effect=_trace_write_text):
        changed = hl.apply("bifrost", True, force=True)

    check("apply() succeeds and routes all settings files through huginn_store.write_text with preserve_mode+follow_symlink",
          changed is True
          and ("kdeglobals", True, True) in store_writes
          and ("settings.ini", True, True) in store_writes
          and ("qt.conf", True, True) in store_writes
          and ("kcminputrc", True, True) in store_writes
          and ("index.theme", True, True) in store_writes,
          store_writes)

    kde_after = real_kde.read_text(encoding="utf-8")
    check("kdeglobals keeps symlink, 0o640 mode, comments, bare keys, nested [Custom][Subgroup], custom keys and user font",
          kde_link.is_symlink()
          and stat.S_IMODE(real_kde.stat().st_mode) == 0o640
          and "# Top-level user comment" in kde_after
          and "bareKey=keep-me" in kde_after
          and "# Remember dialog layout" in kde_after
          and "Show hidden files=true" in kde_after
          and "[Custom][Subgroup]\nnested=yes" in kde_after
          and "; user font comment" in kde_after
          and "TerminalApplication=kitty" in kde_after
          and "font=Noto Sans,11,-1,5,400,0,0,0,0,0,0,0,0,0,0,1" in kde_after
          and "SingleClick=false" in kde_after
          and "ColorScheme=HuginnBifrostDark" in kde_after
          and "widgetStyle=Huginn" in kde_after
          and "BackgroundNormal=1,2,3" not in kde_after,
          kde_after)

    gtk3_after = real_gtk3.read_text(encoding="utf-8")
    check("gtk-3.0/settings.ini keeps symlink, 0o600 mode, comments, user keys and custom sections",
          gtk3_link.is_symlink()
          and stat.S_IMODE(real_gtk3.stat().st_mode) == 0o600
          and "# My GTK3 tweaks" in gtk3_after
          and "gtk-enable-animations=0" in gtk3_after
          and "[CustomSection]\nuser-key=42" in gtk3_after
          and "gtk-theme-name=Huginn" in gtk3_after
          and "gtk-application-prefer-dark-theme=true" in gtk3_after
          and "gtk-cursor-theme-name=Huginn-Bifrost" in gtk3_after,
          gtk3_after)

    kcm_after = (cfg / "kcminputrc").read_text(encoding="utf-8")
    cur_after = real_cursor.read_text(encoding="utf-8")
    check("kcminputrc and ~/.icons/default/index.theme keep comments, extra keys, permissions and symlink",
          stat.S_IMODE((cfg / "kcminputrc").stat().st_mode) == 0o640
          and "# Input settings" in kcm_after
          and "XLbInptAccelProfileFlat=true" in kcm_after
          and "cursorTheme=Huginn-Bifrost" in kcm_after
          and cursor_link.is_symlink()
          and stat.S_IMODE(real_cursor.stat().st_mode) == 0o640
          and "# Cursor choice" in cur_after
          and "Comment=Keep me" in cur_after
          and "Inherits=Huginn-Bifrost" in cur_after,
          (kcm_after, cur_after))

    # ======================================================================================== 2. Failures at every step are reported, leave old file intact, don't stamp STATE
    kde_good = real_kde.read_text(encoding="utf-8")
    gtk3_good = real_gtk3.read_text(encoding="utf-8")
    state_good = hl.STATE.read_text(encoding="utf-8")

    for label, patch_target, exc in (
        ("fsync", "os.fsync", OSError(errno.EIO, "I/O error")),
        ("replace", "os.replace", OSError(errno.ENOSPC, "No space left on device")),
    ):
        err_buf = io.StringIO()
        raised = None
        with patch(patch_target, side_effect=exc), patch("sys.stderr", err_buf):
            try:
                hl.apply("aurora", False, force=True)
            except OSError as err:
                raised = err
        leftovers = [p.name for p in real_kde.parent.glob("*.saving")] + [p.name for p in cfg.glob("*.saving")]
        check(f"failure at {label} reports error (raises + stderr), keeps previous kdeglobals/gtk/STATE intact, no temp files",
              raised is not None and "Sunna OS couldn't save theme settings" in err_buf.getvalue()
              and real_kde.read_text(encoding="utf-8") == kde_good
              and real_gtk3.read_text(encoding="utf-8") == gtk3_good
              and hl.STATE.read_text(encoding="utf-8") == state_good
              and not leftovers,
              (raised, err_buf.getvalue(), leftovers))

    # CLI main() exits non-zero and prints an error when saving fails (e.g. read-only target dir)
    ro_home = tmp_home / "ro_case"
    ro_cfg = ro_home / ".config"
    ro_cfg.mkdir(parents=True)
    os.chmod(ro_cfg, 0o555)
    try:
        cli = subprocess.run(
            [sys.executable, str(ROOT / "apps" / "huginn_look.py"), "aurora", "--light", "--force"],
            env=dict(os.environ, HOME=str(ro_home), XDG_CONFIG_HOME=str(ro_cfg),
                     XDG_DATA_HOME=str(ro_home / ".local/share"), XDG_STATE_HOME=str(ro_home / ".local/state")),
            capture_output=True, text=True,
        )
    finally:
        os.chmod(ro_cfg, 0o755)
    check("CLI exits non-zero and reports error on stderr when theme settings cannot be written",
          cli.returncode != 0 and ("Couldn't apply" in cli.stderr or "couldn't save" in cli.stderr),
          (cli.returncode, cli.stdout, cli.stderr))

    # ======================================================================================== 3. Two changes at once cannot mix (threads AND processes)
    # 3a. Concurrent threads switching between Aurora Dark and Muspelheim Light
    thread_errs = []
    barrier = threading.Barrier(2)

    def _worker(realm, dark):
        try:
            barrier.wait(5)
            for _ in range(5):
                hl.apply(realm, dark, force=True)
        except Exception as err:  # noqa: BLE001
            thread_errs.append(err)

    t1 = threading.Thread(target=_worker, args=("aurora", True))
    t2 = threading.Thread(target=_worker, args=("muspelheim", False))
    t1.start()
    t2.start()
    t1.join(30)
    t2.join(30)

    kde_now = real_kde.read_text(encoding="utf-8")
    gtk3_now = real_gtk3.read_text(encoding="utf-8")
    qt_now = (cfg / "huginn" / "qt.conf").read_text(encoding="utf-8")
    is_aurora_dark = (
        "ColorScheme=HuginnAuroraDark" in kde_now
        and "gtk-application-prefer-dark-theme=true" in gtk3_now
        and "scheme=dark" in qt_now
    )
    is_muspel_light = (
        "ColorScheme=HuginnMuspelheimLight" in kde_now
        and "gtk-application-prefer-dark-theme=false" in gtk3_now
        and "scheme=light" in qt_now
    )
    check("concurrent thread theme switches never mix kdeglobals, gtk settings.ini and qt.conf",
          not thread_errs and (is_aurora_dark or is_muspel_light)
          and "# Top-level user comment" in kde_now and "# My GTK3 tweaks" in gtk3_now,
          (thread_errs, is_aurora_dark, is_muspel_light))

    # 3b. Concurrent processes switching between Aurora Dark and Bifrost Light
    proc_env = dict(os.environ)
    p1 = subprocess.Popen([sys.executable, str(ROOT / "apps" / "huginn_look.py"), "aurora", "--dark", "--force"],
                          env=proc_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p2 = subprocess.Popen([sys.executable, str(ROOT / "apps" / "huginn_look.py"), "bifrost", "--light", "--force"],
                          env=proc_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    o1, e1 = p1.communicate(timeout=30)
    o2, e2 = p2.communicate(timeout=30)
    kde_p = real_kde.read_text(encoding="utf-8")
    gtk3_p = real_gtk3.read_text(encoding="utf-8")
    qt_p = (cfg / "huginn" / "qt.conf").read_text(encoding="utf-8")
    p_aurora = "ColorScheme=HuginnAuroraDark" in kde_p and "gtk-application-prefer-dark-theme=true" in gtk3_p and "scheme=dark" in qt_p
    p_bifrost = "ColorScheme=HuginnBifrostLight" in kde_p and "gtk-application-prefer-dark-theme=false" in gtk3_p and "scheme=light" in qt_p
    check("concurrent process theme switches both succeed and never mix kdeglobals, gtk and qt.conf",
          p1.returncode == 0 and p2.returncode == 0 and (p_aurora or p_bifrost)
          and kde_link.is_symlink() and gtk3_link.is_symlink(),
          (p1.returncode, e1, p2.returncode, e2, p_aurora, p_bifrost))

    # 3c. Works on a filesystem without fchmod / flock (network share / USB)
    with patch("os.fchmod", side_effect=OSError(errno.ENOTSUP, "Operation not supported")), \
            patch("fcntl.flock", side_effect=OSError(errno.ENOLCK, "No locks available")):
        hl.apply("aurora", True, force=True)
    check("theme switch still works when fchmod and flock are unsupported",
          "ColorScheme=HuginnAuroraDark" in real_kde.read_text(encoding="utf-8"))

finally:
    shutil.rmtree(tmp_home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
