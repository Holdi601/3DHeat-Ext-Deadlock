"""The command line on a made-up install: what it lists, and its exit status when there is nothing to read."""

import json

from heat3d_ext_deadlock import cli


def _install(tmp_path):
    citadel = tmp_path / "Deadlock" / "game" / "citadel"
    (citadel / "maps").mkdir(parents=True)
    (citadel / "gameinfo.gi").write_text("GameInfo {}", encoding="utf-8")
    (citadel / "steam.inf").write_text("ClientVersion=6899\n", encoding="utf-8")
    (citadel / "maps" / "dl_midtown.vpk").write_bytes(b"\x00" * 10)
    return citadel


def test_list_names_the_maps_and_the_replays_folder(tmp_path, capsys, monkeypatch):
    citadel = _install(tmp_path)
    tool = tmp_path / "Source2Viewer-CLI.exe"
    tool.write_bytes(b"")
    monkeypatch.setattr(cli, "main", cli.main)
    code = cli.main(["list", "--game", str(tmp_path / "Deadlock"), "--source2viewer", str(tool)])
    out = capsys.readouterr().out
    assert code == 0
    assert "build 6899" in out and "dl_midtown" in out
    assert str(citadel / "replays") in out and "not there yet" in out


def test_list_without_an_install(tmp_path, capsys):
    assert cli.main(["list", "--game", str(tmp_path)]) == 2
    assert "not a Deadlock folder" in capsys.readouterr().err


def test_convert_with_nothing_to_read(tmp_path, capsys):
    citadel = _install(tmp_path)
    assert cli.main(["convert", "--game", str(citadel), "-o", str(tmp_path / "out")]) == 2
    assert "no demo" in capsys.readouterr().err


def test_convert_refuses_what_is_not_a_demo(tmp_path, capsys):
    f = tmp_path / "x.dem"
    f.write_bytes(b"HL2DEMO\0junk")
    assert cli.main(["convert", str(f), "-o", str(tmp_path / "out")]) == 2
    assert "not a Source 2 demo" in capsys.readouterr().err


def test_is_demo(tmp_path):
    f = tmp_path / "a.dem"
    f.write_bytes(cli.DEMO_MAGIC + b"rest")
    assert cli.is_demo(f)
    assert not cli.is_demo(tmp_path / "missing.dem")


def test_level_without_a_map(tmp_path, capsys):
    _install(tmp_path)
    tool = tmp_path / "Source2Viewer-CLI.exe"
    tool.write_bytes(b"")
    code = cli.main(["level", "dl_nowhere", "-o", str(tmp_path / "x.glb"), "--game", str(tmp_path / "Deadlock"),
                     "--source2viewer", str(tool)])
    assert code == 2
    assert "dl_nowhere.vpk" in capsys.readouterr().err


def test_catalog_writes_what_the_scripts_say(tmp_path, capsys, monkeypatch):
    from heat3d_ext_deadlock import figures

    _install(tmp_path)
    tool = tmp_path / "Source2Viewer-CLI.exe"
    tool.write_bytes(b"")
    args = ["catalog", "-o", str(tmp_path / "out" / "catalog.json"), "--game", str(tmp_path / "Deadlock"), "--source2viewer", str(tool)]
    monkeypatch.setattr(figures, "read_scripts", lambda *a: ({}, {}, {}))
    assert cli.main(args) == 1 and "read no hero" in capsys.readouterr().err
    monkeypatch.setattr(figures, "read_scripts", lambda *a: (
        {"hero_inferno": {"m_mapBoundAbilities": {"ESlot_Signature_1": "burst"}}}, {}, {"burst": {}}))
    assert cli.main(args) == 0 and "1 heroes, 1 abilities, 0 items" in capsys.readouterr().out
    doc = json.loads((tmp_path / "out" / "catalog.json").read_text("utf-8"))
    assert doc["format"] == "3dheat-catalog" and doc["gameBuild"] == "6899"
