"""
The standalone app's description of this tool (app/spec.py): the Deadlock
install it reads, Source2Viewer-CLI as the check before a map can be exported,
the install's maps (new ones after a game update are found by app/manifest.py),
the demo conversion as a task, and the demos (`convert`, `info`).
`python -m heat3d_ext_deadlock.standalone_spec` runs the app from a checkout;
the release executables run the same.

In the app, `heat3d-deadlock convert DEMO... -o OUT` is the converter contract
(demo files, an output folder); the command line's own options (`--hz`,
`--no-sidecars`, no demo for the replays folder) are
`heat3d-deadlock heat3d-deadlock convert ...` there, and plain
`heat3d-deadlock convert ...` in a pip install.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import __version__
from .app import paths
from .app.spec import Check, GameSpec, Input, MapSource, Replays, Spec, Task, game_folders

#: The install's folder name in a Steam library.
STEAM_FOLDER = "Deadlock"
#: The tool's command line (cli.py): list, level, layouts, convert.
TOOL = "heat3d-deadlock"


def _as_root(p: Path) -> Path | None:
    """The install's top folder from it, its `game` or its `game/citadel` folder."""
    for r in (p, p.parent, p.parent.parent):
        if (r / "game" / "citadel" / "gameinfo.gi").is_file():
            return r
    return None


def _find(given: str | None) -> Path | None:
    if given:
        return _as_root(Path(given).expanduser())
    from .steam import steam_libraries

    for c in [*paths.steam_game_dirs(STEAM_FOLDER), *(common / STEAM_FOLDER for common in steam_libraries())]:
        root = _as_root(c)
        if root is not None:
            return root
    return None


#: In the maps folder but no map matches are played on or a player walks: the empty menu level, the hero
#: test range, the tutorial and any other test.
NOT_MAPS = re.compile(r"start|hero_testing|new_player_basics|.*test.*|.*tutorial.*")


def _maps(game: Path) -> list[MapSource]:
    """The maps: `dl_midtown` (every match mode is played on it, Street Brawl too), `dl_hideout`, and any map a
    game update adds under a new name."""
    from . import install

    out = []
    for p in install.maps(game / "game" / "citadel"):
        if NOT_MAPS.fullmatch(p.stem.lower()):
            continue
        note = "the match map" if p.stem.lower() == install.DEFAULT_MAP else ""
        out.append(MapSource(p.stem, p.stem, [p], note=note))
    return out


def _extract(game: Path, m: MapSource, out: Path, log) -> list[Path]:
    from . import layouts, level

    out.mkdir(parents=True, exist_ok=True)
    glb = out / f"{m.id}.glb"
    log(level.export_map(m.id, glb, game=str(game), say=log))
    # Objectives and spawns beside it; a map without them is not an error.
    try:
        log(layouts.export_layouts(m.id, out, game=str(game), tool_name=f"{TOOL} {__version__}", say=log))
    except (OSError, RuntimeError, ValueError) as e:
        log(f"{m.id}: no layouts ({e})")
    return [p for p in (glb, out / f"{m.id}.layouts.json") if p.is_file()]


def _existing(out: Path, m: MapSource) -> list[Path]:
    return [out / f"{m.id}.glb"]


def _build(game: Path) -> str | None:
    from .install import game_build

    return game_build(game / "game" / "citadel") or None


def _checks(found: dict, levels: Path) -> list[Check]:
    from .install import SOURCE2VIEWER_URL, find_source2viewer

    try:
        detail, ok = str(find_source2viewer()), True
    except FileNotFoundError:
        detail, ok = (f"not found; the map needs it (demos do not). Download its command-line build for this "
                      f"system from {SOURCE2VIEWER_URL} and unzip it next to this program, put it on PATH, or set "
                      "HEAT3D_SOURCE2VIEWER to it."), False
    return [Check("source2viewer", "Source2Viewer-CLI (reads the map of your own Deadlock install)", ok, detail)]


def _replays(levels: Path) -> str:
    """Where the game saves the replays a player downloads: `game/citadel/replays` in the install."""
    game = game_folders(SPEC).get("deadlock")
    folder = game / "game" / "citadel" / "replays" if game else None
    return str(folder) if folder and folder.is_dir() else ""


def _replay_info(path: Path) -> dict:
    """`info <demo> --json`: the header only (replay_info.py)."""
    from .replay_info import info

    return info(path)


SPEC = Spec(
    id=TOOL,
    name="3DHeat Deadlock",
    repo="Holdi601/3DHeat-Ext-Deadlock",
    version=__version__,
    tools={TOOL: "heat3d_ext_deadlock.cli:main"},
    default_tool=TOOL,
    description="Deadlock's map from your own install as a 3DHeat level, and Deadlock demos (.dem) as 3DHeat tables",
    module="heat3d_ext_deadlock.standalone_spec",
    games=[GameSpec(
        key="deadlock", label="Deadlock", find=_find, subdir="deadlock", build=_build,
        maps=_maps, extract=_extract, existing_outputs=_existing,
        output_version="0.1.0",
        platforms=("windows-x64", "linux-x64", "macos-arm64"),
    )],
    checks=_checks,
    tasks=[Task(
        "replays", "Convert demos",
        [Input("src", "Folder with .dem demos", "folder", default=_replays),
         Input("out", "Where the matches go", "folder",
               default=lambda levels: str(paths.data_dir() / "matches" / "deadlock"))],
        lambda v, levels: [TOOL, "convert", v["src"], "-o", v["out"]],
        help="each demo becomes the tables of one match the viewer opens",
    )],
    min_free_gb=2.0,
    replays=Replays("deadlock", (".dem",), lambda r, out: [TOOL, "convert", str(r), "-o", str(out)],
                    info=_replay_info),
    notice="Not affiliated with or endorsed by Valve Corporation.",
)


def main(argv: list[str] | None = None) -> int:
    """The window without arguments, else the command line (app/entry.py)."""
    from . import update
    from .app.entry import main as app_main

    return app_main(SPEC, argv, apply_source=update.apply)


if __name__ == "__main__":
    raise SystemExit(main())
