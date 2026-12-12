"""
Where things are: the Deadlock install, its maps and replays, and
Source2Viewer's command line (ValveResourceFormat, MIT,
https://github.com/ValveResourceFormat/ValveResourceFormat), which decodes
Source 2's compiled resources offline. Nothing here ships or downloads
anything of the game.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .steam import steam_libraries

GAME_FOLDER = "Deadlock"
#: The map matches are played on.
DEFAULT_MAP = "dl_midtown"
SOURCE2VIEWER_URL = "https://github.com/ValveResourceFormat/ValveResourceFormat/releases"


def citadel_folders() -> list[Path]:
    """`<library>/steamapps/common/Deadlock/game/citadel` wherever Deadlock is installed."""
    return [lib / GAME_FOLDER / "game" / "citadel" for lib in steam_libraries()
            if (lib / GAME_FOLDER / "game" / "citadel" / "gameinfo.gi").exists()]


def game_folder(game: str | None = None) -> Path:
    """Deadlock's `game/citadel` folder: `--game` (the install or that folder itself), else the first install found."""
    if game:
        given = Path(game)
        for candidate in (given, given / "game" / "citadel", given / "citadel"):
            if (candidate / "gameinfo.gi").exists():
                return candidate
        raise FileNotFoundError(f"{game} is not a Deadlock folder (no game/citadel/gameinfo.gi under it)")
    found = citadel_folders()
    if not found:
        raise FileNotFoundError(
            "Deadlock not found in any Steam library: install it through Steam, or pass --game <the Deadlock folder>"
        )
    return found[0]


def game_build(folder: Path) -> str:
    """The install's build (`ClientVersion` in steam.inf), '' when it does not say."""
    try:
        for line in (folder / "steam.inf").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("ClientVersion="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def maps(folder: Path) -> list[Path]:
    """The maps of an install: each `.vpk` straight in `game/citadel/maps`."""
    return sorted((folder / "maps").glob("*.vpk"), key=lambda p: p.name.lower())


def find_vpk(name: str, folder: Path) -> Path:
    """The map's .vpk: a path as given, or `<name>.vpk` in the install's maps folder."""
    given = Path(name)
    if given.suffix.lower() == ".vpk" and given.exists():
        return given
    candidate = folder / "maps" / f"{given.stem}.vpk"
    if candidate.exists():
        return candidate
    raise FileNotFoundError(f"no {given.stem}.vpk in {folder / 'maps'} (`heat3d-deadlock list` shows the maps installed)")


def replay_folders(folder: Path | None) -> list[Path]:
    """Where the game saves downloaded replays: `game/citadel/replays` (the folder may not exist yet)."""
    return [folder / "replays"] if folder is not None else []


def find_source2viewer(given: str | None = None) -> Path:
    """
    Source2Viewer's CLI: `given`, the HEAT3D_SOURCE2VIEWER environment variable,
    PATH, then a copy unzipped into the current folder or this tool's own folder.
    """
    here = [folder / name for folder in (Path.cwd(), Path(__file__).resolve().parents[1])
            for name in ("Source2Viewer-CLI.exe", "Source2Viewer-CLI")]
    for candidate in (given, os.environ.get("HEAT3D_SOURCE2VIEWER"), shutil.which("Source2Viewer-CLI"),
                      shutil.which("Source2Viewer-CLI.exe"), *here):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    if given:
        raise FileNotFoundError(f"--source2viewer {given}: no such file")
    raise FileNotFoundError(
        "Source2Viewer-CLI not found: download the command line build for your system from "
        f"{SOURCE2VIEWER_URL}, then unzip it into this folder, put it on PATH, set HEAT3D_SOURCE2VIEWER, or pass --source2viewer"
    )


def run(tool: Path, vpk: Path, files: list[str], out: Path, extensions: str | None = None) -> subprocess.CompletedProcess:
    """Source2Viewer decompiling `files` (paths or folders in the archive) to `out`; models as .glb."""
    args = [str(tool), "-i", str(vpk), "-d", "-f", ",".join(files), "-o", str(out)]
    # With a glTF format given, it exports models and leaves other resources undecompiled.
    args += ["-e", extensions] if extensions else ["--gltf_export_format", "glb"]
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}  # CREATE_NO_WINDOW: no console flashes
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
