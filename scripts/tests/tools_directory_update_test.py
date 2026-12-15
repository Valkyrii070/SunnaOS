"""Check installer rollback and crash recovery with throwaway tool packages."""
import hashlib
import io
import os
import sys
import tarfile
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]


def zipped(name):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, b"new")
    return buf.getvalue()


def tarred(name):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        entry = tarfile.TarInfo(name)
        entry.size = 3
        tar.addfile(entry, io.BytesIO(b"new"))
    return buf.getvalue()


class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp):
    import huginn_debug as debug
    import huginn_games as games
    from forge_core import godot
    import huginn_ship as ship
    import huginn_store as store

    folder = Path(tmp)
    old_rename, old_replace = os.rename, os.replace

    def check_install(dest, binary, install):
        dest.mkdir(parents=True)
        (dest / binary).write_bytes(b"working")
        renamed = False

        def fail_once(method, source, target, *args, **kwargs):
            nonlocal renamed
            if Path(target) == dest and not renamed:
                renamed = True
                raise OSError("test: tool replacement interrupted")
            return method(source, target, *args, **kwargs)

        with patch.object(os, "rename", side_effect=lambda *a, **k: fail_once(old_rename, *a, **k)), patch.object(
            os, "replace", side_effect=lambda *a, **k: fail_once(old_replace, *a, **k)
        ):
            try:
                install()
            except OSError as err:
                assert "interrupted" in str(err)
            else:
                raise AssertionError("Injected rename failure was not returned")
        assert renamed and (dest / binary).read_bytes() == b"working", dest
        install()
        assert (dest / binary).read_bytes() == b"new", dest

    for name, getter, binary, package in (
        ("butler", ship.get_butler, "butler", zipped("butler")),
        ("steamcmd", ship.get_steamcmd, "steamcmd.sh", tarred("steamcmd.sh")),
        ("netcoredbg", debug.get_netcoredbg, "netcoredbg", tarred("netcoredbg/netcoredbg")),
    ):
        dest = folder / name
        check_install(dest, binary, lambda: getter(dest=dest, fetch=lambda _url: package, sha256=hashlib.sha256(package).hexdigest()))

    editor_name = "Godot_v4.3-stable_linux.x86_64"
    editor = zipped(editor_name)
    release = {"tag": "4.3-stable", "sums": "sum", "editions": {"standard": {"url": "archive", "file": editor_name + ".zip"}}}
    editor_sum = f"{hashlib.sha512(editor).hexdigest()}  {editor_name}.zip".encode()
    editors = folder / "godot"
    check_install(editors / godot.ident(release["tag"], "standard"), editor_name,
                  lambda: godot.install_release(release, "standard", editors, get=lambda url, _timeout: Response(editor_sum if url == "sum" else editor)))

    tag, proton_home = "GE-Proton9-1", folder / "proton"
    proton = tarred(tag + "/proton")
    sums = hashlib.sha512(proton).hexdigest().encode()
    with patch.object(games, "_get", side_effect=lambda url, _timeout: Response(sums if url == "sum" else proton)):
        check_install(proton_home / tag, "proton", lambda: games.ge_install({"tag": tag, "sum": "sum", "tar": "archive"}, proton_home))

    # A stopped process can leave only the old directory, or both the old and the uncommitted replacement.
    old = (proton_home / tag).with_name(f".{tag}.rollback-tool")
    dest = proton_home / tag
    dest.rename(old)
    assert games.ge_installed(proton_home) == [tag] and (dest / "proton").read_bytes() == b"new"
    dest.rename(old)
    dest.mkdir()
    external = folder / "outside"
    external.mkdir()
    (external / "untouched").touch()
    (dest / "link").symlink_to(external, target_is_directory=True)
    assert games.ge_installed(proton_home) == [tag] and (dest / "proton").is_file()
    assert not old.exists() and not (dest / "link").exists() and (external / "untouched").is_file()

    first, second = proton_home / ".first", proton_home / ".second"
    for stage, value in ((first, b"a"), (second, b"b")):
        stage.mkdir()
        (stage / "tool").write_bytes(value)
        (stage / "other").write_bytes(value)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(store.replace_directory, dest, stage, wait=5) for stage in (first, second)]
        for future in futures:
            future.result()
    assert (dest / "tool").read_bytes() == (dest / "other").read_bytes()
    assert not old.exists() and (external / "untouched").is_file()

print("Tool directory replacement, recovery, and concurrent updates passed")
