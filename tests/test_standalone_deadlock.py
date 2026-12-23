"""The standalone spec on a made-up Deadlock install (tiny fake files, no game data), and `info` on a made-up demo."""

from __future__ import annotations

import dataclasses
import json
import struct
from pathlib import Path

import pytest

from heat3d_ext_deadlock import layouts, level, replay_info, standalone_spec as S
from heat3d_ext_deadlock.app import entry
from heat3d_ext_deadlock.cli import DEMO_MAGIC

ROOT = Path(__file__).resolve().parents[1]


def glb(payload: bytes = b"") -> bytes:
    """A whole glTF 2.0 binary carrying `payload` (the app refuses an empty or broken .glb)."""
    js = b'{"asset":{"version":"2.0"}}' + b" " * 1
    b = payload + b"\0" * (-len(payload) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(b), 0x004E4942) + b
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "appdata"))
    monkeypatch.setenv("HEAT3D_LEVELS", str(tmp_path / "levels"))
    monkeypatch.setenv("HEAT3D_NO_UPDATE", "1")


def install(tmp_path: Path) -> Path:
    root = tmp_path / "Deadlock"
    citadel = root / "game" / "citadel"
    (citadel / "maps").mkdir(parents=True)
    (citadel / "gameinfo.gi").write_text("GameInfo {}")
    (citadel / "steam.inf").write_text("ClientVersion=6899\n")
    for name in ("dl_midtown", "dl_hideout", "start", "hero_testing", "new_player_basics"):
        (citadel / "maps" / f"{name}.vpk").write_bytes(name.encode())
    return root


@pytest.fixture
def no_source2viewer(monkeypatch):
    """The exports without Source2Viewer: each writes a placeholder."""

    def lvl(name, out, game=None, say=print, **kw):
        assert (Path(game) / "game" / "citadel" / "gameinfo.gi").is_file()
        Path(out).write_bytes(glb(name.encode()))
        return f"{out}: {name}"

    def lay(name, out, game=None, **kw):
        (Path(out) / f"{name}.layouts.json").write_text("{}")
        return name

    monkeypatch.setattr(level, "export_map", lvl)
    monkeypatch.setattr(layouts, "export_layouts", lay)


def test_find_maps_build(tmp_path):
    root = install(tmp_path)
    assert S._find(str(root)) == root
    assert S._find(str(root / "game" / "citadel")) == root
    assert S._find(str(tmp_path / "nowhere")) is None
    # The menu level, the hero test range and the tutorial are no maps.
    maps = {m.id: m.note for m in S._maps(root)}
    assert maps == {"dl_hideout": "", "dl_midtown": "the match map"}
    assert S._build(root) == "6899"


def test_install_that_gains_a_map(tmp_path, no_source2viewer, capsys):
    root = install(tmp_path)
    g = dataclasses.replace(S.SPEC.games[0], find=lambda given: root)
    spec = dataclasses.replace(S.SPEC, games=[g])

    def status():
        entry.main(spec, ["status", "--json"])
        game = json.loads(capsys.readouterr().out)["games"][0]
        return game, {m["id"]: m["state"] for m in game["maps"]}

    game, states = status()
    assert game["found"] and game["build"] == "6899" and set(states.values()) == {"new"}
    assert entry.main(spec, ["extract", "--new", "--progress-json"]) == 0
    capsys.readouterr()
    man = json.loads((tmp_path / "levels" / "deadlock" / ".heat3d-extract.json").read_text())
    assert man["entries"]["dl_midtown"]["outputs"] == ["deadlock/dl_midtown.glb", "deadlock/dl_midtown.layouts.json"]
    assert "game/citadel/maps/dl_midtown.vpk" in man["entries"]["dl_midtown"]["sources"]

    # A game update brings a map: it is the only new one; a new test map is no map.
    (root / "game" / "citadel" / "maps" / "dl_streets.vpk").write_bytes(b"n")
    (root / "game" / "citadel" / "maps" / "test_lane.vpk").write_bytes(b"n")
    _, states = status()
    assert states == {"dl_hideout": "current", "dl_midtown": "current", "dl_streets": "new"}


def test_the_replays_folder_is_the_convert_tasks_default(tmp_path, monkeypatch):
    root = install(tmp_path)
    monkeypatch.setattr(S, "game_folders", lambda spec: {"deadlock": root})
    assert S._replays(tmp_path) == ""  # no replay downloaded yet: no folder
    (root / "game" / "citadel" / "replays").mkdir()
    assert S._replays(tmp_path) == str(root / "game" / "citadel" / "replays")


def test_plugin_manifest_names_this_program():
    m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    main = m["programs"][0]
    assert main["id"] == S.SPEC.id and main["repo"] == S.SPEC.repo
    assert {"maps", "replays"} <= set(m["capabilities"])
    assert m["replays"][0]["converter"]["names"][0] == S.SPEC.id


# ---------------------------------------------------------------- info


def _varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def _frame(command: int, tick: int, data: bytes) -> bytes:
    return _varint(command) + _varint(tick) + _varint(len(data)) + data


def demo(path: Path, *, game_dir: str = "/opt/srcds/deadlock/citadel_v6895/citadel", map_name: str = "start",
         playback: float | None = 1518.25) -> Path:
    """A demo of two frames: the file header and (unless `playback` is None) the file info at the end."""
    from gem.proto import demo_pb2

    header = demo_pb2.CDemoFileHeader(demo_file_stamp="PBDEMS2\0", map_name=map_name, game_directory=game_dir,
                                      server_name="test", client_name="SourceTV Demo")
    body = _frame(replay_info.DEM_FILE_HEADER, 0, header.SerializeToString()) + _frame(7, 1, b"\x00" * 40)
    info_at = replay_info.HEAD + len(body)
    if playback is not None:
        fi = demo_pb2.CDemoFileInfo(playback_time=playback, playback_ticks=int(playback * 64))
        body += _frame(replay_info.DEM_FILE_INFO, 2, fi.SerializeToString())
    else:
        info_at = 0
    path.write_bytes(DEMO_MAGIC + info_at.to_bytes(4, "little", signed=True) + b"\0\0\0\0" + body)
    return path


def test_info_reads_the_header_and_the_file_info(tmp_path):
    got = replay_info.info(demo(tmp_path / "123456789-6895.dem"))
    assert got["game"] == "Deadlock" and got["match_id"] == "123456789"
    assert got["map"] == "dl_midtown"  # the server records from its menu level; matches are on the match map
    assert got["game_version"] == "6895" and got["duration_s"] == 1518.25
    assert replay_info.info(demo(tmp_path / "1.dem", map_name="dl_hideout"))["map"] == "dl_hideout"


def test_info_on_a_demo_cut_short(tmp_path):
    got = replay_info.info(demo(tmp_path / "5.dem", playback=None))
    assert got["duration_s"] is None and got["game_version"] == "6895"


def test_info_refuses_other_files(tmp_path):
    (tmp_path / "x.dem").write_bytes(b"HL2DEMO\0" + b"\0" * 40)
    with pytest.raises(replay_info.FormatError):
        replay_info.info(tmp_path / "x.dem")
    with pytest.raises(replay_info.FormatError, match="another game"):
        replay_info.info(demo(tmp_path / "dota.dem", game_dir="/opt/srcds/dota/dota_v6000/dota"))


def test_info_verb_as_json(tmp_path, capsys):
    path = demo(tmp_path / "123456789.dem")
    assert entry.main(S.SPEC, ["info", str(path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["game"] == "Deadlock" and doc["complete"] and doc["converter"]["id"] == "heat3d-deadlock"
