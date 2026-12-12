"""Games edits only make-believe Steam settings and keeps unrelated VDF text."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


assert os.geteuid() != 0
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))

with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp)
    import huginn_games as games
    import huginn_store as store

    root = Path(tmp) / "Steam"
    config = root / "config/config.vdf"
    config.parent.mkdir(parents=True)
    config.write_text(
        '"InstallConfigStore" { "Software" { "Valve" { "Steam" { "CompatToolMapping" {\n'
        '// Keep this comment, including the "quotes"\n'
        '"42" { "name" "proton_old" "config" "extra" "future" "unchanged" }\n'
        '"0" { "name" "default" }\n'
        '} } } } }\n', encoding="utf-8")
    old_config = config.read_bytes()
    config.chmod(0o640)
    with patch.object(games, "steam_running", side_effect=[False, True]):
        try:
            games.set_compat_tools(root, {"42": "proton_new"})
        except games.SteamOpen:
            pass
        else:
            raise AssertionError("Proton was changed after Steam started")
    assert config.read_bytes() == old_config

    with patch.object(games, "steam_running", return_value=False):
        with games._steam_settings_lock(root):
            try:
                games.set_compat_tools(root, {"42": "proton_new"})
            except store.Busy:
                pass
            else:
                raise AssertionError("Two Steam settings writes ran at once")
        games.set_compat_tools(root, {"42": "proton_new"})
        assert config.read_bytes() == old_config.replace(b'"proton_old"', b'"proton_new"')
        assert config.stat().st_mode & 0o777 == 0o640
        assert games.compat_tools(root)["42"] == "proton_new"
        assert config.with_name("config.vdf.before-huginn").read_bytes() == old_config

        local = root / "userdata/1/config/localconfig.vdf"
        local.parent.mkdir(parents=True)
        local.write_text('"UserLocalConfigStore" { "Software" { "Valve" { "Steam" { "apps" {\n'
                         '"42" { "LaunchOptions" "A=1 %command% --kept" "future" "a" "future" "b" }\n'
                         '} } } } }\n', encoding="utf-8")
        old_local = local.read_bytes()
        assert games.hook_games(root, ["42"], "/test/huginn-game") == 1
        assert local.read_bytes() == old_local.replace(b"%command%", b"/test/huginn-game %command%")

        accounts = root / "config/loginusers.vdf"
        accounts.write_text('"users" { "1" { "AccountName" "one" "MostRecent" "1" } '
                            '"2" { "AccountName" "two" "MostRecent" "0" "AllowAutoLogin" "0" "future" "kept" } }\n', encoding="utf-8")
        registry = root.parent / "registry.vdf"
        registry.write_text('// "AutoLoginUser" "comment"\n"Registry" { "AutoLoginUser" "one" "Other" "untouched" }\n', encoding="utf-8")
        before_registry = registry.read_bytes()
        assert games.switch_account(root, "2", Path(tmp)) == "two"
        selected = games.read_vdf(accounts.read_text(encoding="utf-8"))["users"]
        assert selected["1"]["MostRecent"] == "0" and selected["2"]["MostRecent"] == selected["2"]["AllowAutoLogin"] == "1"
        assert selected["2"]["future"] == "kept"
        assert registry.read_bytes() == before_registry.replace(b'"AutoLoginUser" "one"', b'"AutoLoginUser" "two"')

    app = games.Games(demo=True)
    app._demo, app._roots = False, [root]
    app._steam = [{"appid": "42"}]
    app._profiles = {"42": {"proton": "proton_pending"}}
    app._file = root / "games.json"
    app._compat = {"42": "proton_new"}
    assert app._keep()
    jobs, messages = [], []
    app.bg = lambda work, done: jobs.append((work, done))
    app.said.connect(lambda text, bad: messages.append((text, bad)))
    app._apply_steam()
    app._apply_steam()
    assert len(jobs) == 1
    work, done = jobs[0]
    with patch.object(games, "steam_running", return_value=True):
        try:
            work()
        except games.SteamOpen as err:
            done(err)
        else:
            raise AssertionError("The background job ran with Steam open")
    assert not app._busy and store.read_json(app._file)["steam"]["42"]["proton"] == "proton_pending"
    assert any("Close Steam and Set Up" in text and not bad for text, bad in messages)
    assert config.read_bytes() == old_config.replace(b'"proton_old"', b'"proton_new"')
    print("Games checks Steam again before saving, serializes changes, and preserves unrelated settings")
