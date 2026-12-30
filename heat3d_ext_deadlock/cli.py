"""
heat3d-deadlock list                       where Deadlock and Source2Viewer's CLI are, the maps and the replays saved
heat3d-deadlock level [map] -o <file>      the map as a 3DHeat level (.glb): ground, walls, props, shrines
heat3d-deadlock layouts [map] -o <file>    objectives and spawns of both teams as <map>.layouts.json
heat3d-deadlock convert [DEMO|FOLDER] -o OUT  each demo as 3DHeat tables in OUT
heat3d-deadlock models [-o OUT]            heroes and troopers with their animations as a local model pack
heat3d-deadlock catalog [-o OUT]           heroes, abilities and items with their names and numbers as catalog.json

Exit status: 0 done, 1 failed, 2 nothing to read (no Deadlock install, no such
map, no Source2Viewer CLI, no demo, gem-dota not installed).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__, install

PROG = "heat3d-deadlock"
#: The first bytes of a Source 2 demo.
DEMO_MAGIC = b"PBDEMS2\0"


def say(text: str) -> None:
    print(f"{PROG}: {text}", file=sys.stderr)


def _replay_folders(game: str | None) -> list[Path]:
    try:
        return install.replay_folders(install.game_folder(game))
    except FileNotFoundError:
        return []


def demos_in(paths: list[str], game: str | None) -> tuple[list[Path], list[Path]]:
    """The demos to convert (each file given, each folder's `*.dem`), and the folders looked in."""
    folders = [Path(p) for p in paths] if paths else _replay_folders(game)
    found: list[Path] = []
    for p in folders:
        if p.is_file():
            found.append(p)
        elif p.is_dir():
            found += sorted(f for f in p.glob("*.dem") if f.is_file())
    return found, folders


def is_demo(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(len(DEMO_MAGIC)) == DEMO_MAGIC
    except OSError:
        return False


def cmd_list(args) -> int:
    try:
        folder = install.game_folder(args.game)
    except FileNotFoundError as e:
        say(str(e))
        return 2
    build = install.game_build(folder)
    print(f"Deadlock at {folder}" + (f" (build {build})" if build else ""))
    for vpk in install.maps(folder):
        print(f"  {vpk.stem:24s} {vpk.stat().st_size / 1e6:8.1f} MB")
    for replays in install.replay_folders(folder):
        found = sorted(replays.glob("*.dem")) if replays.is_dir() else []
        print(f"replays: {replays}{'' if replays.is_dir() else ' (not there yet: no replay downloaded)'}")
        for f in found:
            print(f"  {f.name:28s} {f.stat().st_size / 1e6:8.1f} MB")
    try:
        print(f"Source2Viewer CLI at {install.find_source2viewer(args.source2viewer)}")
    except FileNotFoundError as e:
        say(str(e))
        return 2
    return 0


def cmd_level(args) -> int:
    from . import level

    try:
        line = level.export_map(args.map, args.out, game=args.game, source2viewer=args.source2viewer,
                                detail=args.detail, say=say, textures=not args.no_textures,
                                lod_steps=not args.no_lod_steps)
    except FileNotFoundError as e:
        say(str(e))
        return 2
    except (OSError, RuntimeError, ValueError) as e:
        say(str(e))
        return 1
    print(line)
    return 0


def cmd_layouts(args) -> int:
    from . import layouts

    try:
        line = layouts.export_layouts(args.map, args.out, game=args.game, source2viewer=args.source2viewer,
                                      tool_name=f"{PROG} {__version__}", say=say)
    except FileNotFoundError as e:
        say(str(e))
        return 2
    except (OSError, RuntimeError, ValueError) as e:
        say(str(e))
        return 1
    print(line)
    return 0


def cmd_convert(args) -> int:
    files, folders = demos_in(args.demo, args.game)
    if not files:
        where = ", ".join(str(f) for f in folders) or "no Deadlock install found"
        say(f"no demo (.dem) found in {where}")
        return 2
    try:
        from . import heat3d_check, replay
    except ImportError as e:
        say(f"{e}: install the tool with its dependencies (pip install .)")
        return 2
    failed = unread = done = 0
    for path in files:
        if not is_demo(path):
            say(f"{path}: not a Source 2 demo")
            unread += 1
            continue
        try:
            data, doc = replay.convert(path, args.out, args.hz, keep=not args.no_sidecars, say=say, game=args.game)
        except ImportError as e:
            say(f"{e}: install the tool with its dependencies (pip install .)")
            return 2
        except Exception as e:  # noqa: BLE001 - one bad demo does not stop the next
            say(f"{path}: {type(e).__name__}: {e}")
            failed += 1
            continue
        print(data)
        print(doc)
        heat3d_check.report(data)
        done += 1
    if failed or (unread and done):
        return 1
    return 0 if done else 2


def cmd_models(args) -> int:
    from . import figures

    try:
        folder = install.game_folder(args.game)
        tool = install.find_source2viewer(args.source2viewer)
    except FileNotFoundError as e:
        say(str(e))
        return 2
    home = os.environ.get("HEAT3D_LEVELS")
    out = Path(args.out) if args.out else Path(home, "model-packs", "deadlock") if home else Path("deadlock")
    out.mkdir(parents=True, exist_ok=True)
    r = figures.write_pack(folder, tool, out, source=f"{PROG} {__version__}", only=args.only, fps=args.fps, say=say)
    size = sum(f.stat().st_size for f in out.glob("*.glb"))
    print(f"{out}: {len(r['units'])} models, {size / 1e6:.1f} MB")
    if r["failed"]:
        say(f"not made: {', '.join(r['failed'])}")
    return 0 if r["units"] else 1


def cmd_catalog(args) -> int:
    from . import catalog

    try:
        folder = install.game_folder(args.game)
        tool = install.find_source2viewer(args.source2viewer)
    except FileNotFoundError as e:
        say(str(e))
        return 2
    home = os.environ.get("HEAT3D_LEVELS")
    out = Path(args.out) if args.out else Path(home, "deadlock", "catalog.json") if home else Path("catalog.json")
    try:
        doc = catalog.write_catalog(folder, tool, out, source=f"{PROG} {__version__}")
    except (OSError, RuntimeError, ValueError) as e:
        say(str(e))
        return 1
    kinds = [i["kind"] for i in doc["items"]]
    print(f"{out}: {kinds.count('hero')} heroes, {kinds.count('ability')} abilities, {kinds.count('item')} items")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        from . import update

        update.startup("heat3d_ext_deadlock")
    except Exception:  # noqa: BLE001 - an update check never stops an export
        pass
    ap = argparse.ArgumentParser(prog=PROG, description="Deadlock's map and demos from your own install into 3DHeat")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="command", required=True)

    def where(p, tool: bool = True):
        p.add_argument("--game", help="the Deadlock folder or its game/citadel (default: found in your Steam libraries)")
        if tool:
            p.add_argument("--source2viewer",
                           help="Source2Viewer-CLI's path (default: HEAT3D_SOURCE2VIEWER, PATH, then the current folder)")

    p = sub.add_parser("list", help="where Deadlock and Source2Viewer's CLI are, the maps and the replays saved")
    where(p)
    p.set_defaults(run=cmd_list)

    p = sub.add_parser("level", help="the map as a level (.glb) under the demo tables")
    p.add_argument("map", nargs="?", default=install.DEFAULT_MAP,
                   help=f"the map's name as list prints it (default: {install.DEFAULT_MAP}) or the path to its .vpk")
    p.add_argument("-o", "--out", required=True, help="the .glb to write")
    where(p)
    p.add_argument("--detail", type=float, default=0.0,
                   help="vertex clustering cell in game units for walls and props (default 0: every triangle kept)")
    p.add_argument("--no-lod-steps", action="store_true",
                   help="keep the drawn map as one mesh (default: its structures in cells with simplified shapes for the distance, so 3DHeat's Level detail has steps; Full stays the map as written)")
    p.add_argument("--no-textures", action="store_true",
                   help="the collision mesh alone, untextured (before 0.4.0), not the world as the game draws it")
    p.set_defaults(run=cmd_level)

    p = sub.add_parser("layouts", help="walkers, guardians, patrons, shrines and spawns as <map>.layouts.json")
    p.add_argument("map", nargs="?", default=install.DEFAULT_MAP,
                   help=f"the map's name as list prints it (default: {install.DEFAULT_MAP})")
    p.add_argument("-o", "--out", required=True, help="the .layouts.json to write, or the folder of the map's level")
    where(p)
    p.set_defaults(run=cmd_layouts)

    p = sub.add_parser("convert", help="each demo as 3DHeat tables: <match>.parquet, .units.parquet, .match.json, sidecars")
    p.add_argument("demo", nargs="*", help="a .dem demo or a folder of them (default: Deadlock's replays folder)")
    p.add_argument("-o", "--out", required=True, help="the folder to write to")
    where(p, tool=False)
    p.add_argument("--hz", type=float, default=8.0, help="hero samples a second (default 8, every eighth tick)")
    p.add_argument("--no-sidecars", action="store_true",
                   help="skip the packets/entities/strings sidecars (faster; the table and match document only)")
    p.set_defaults(run=cmd_convert)

    p = sub.add_parser("models", help="heroes and troopers with their animations as a local model pack for the viewer")
    p.add_argument("-o", "--out", help="the folder to write (default $HEAT3D_LEVELS/model-packs/deadlock, else ./deadlock)")
    p.add_argument("--only", nargs="+", help="just the heroes or troopers whose id or name holds these")
    p.add_argument("--fps", type=float, default=15, help="keys per second of the animation clips (default 15)")
    where(p)
    p.set_defaults(run=cmd_models)

    p = sub.add_parser("catalog", help="heroes, abilities and items with their names, radii, ranges and times")
    p.add_argument("-o", "--out", help="the file to write (default $HEAT3D_LEVELS/deadlock/catalog.json, else ./catalog.json)")
    where(p)
    p.set_defaults(run=cmd_catalog)

    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
