"""
What a Deadlock demo (.dem) says about its match, read without converting it.

A Source 2 demo starts with its magic (`PBDEMS2\\0`) and two little-endian
int32s: the byte offset of the DEM_FileInfo frame near the end of the file, and
that of the spawn groups. The first frame is DEM_FileHeader. Both frames are
read here and nothing else, so this stays fast on a demo of any length:

* DEM_FileHeader: the server's game folder (`.../citadel_v<build>/citadel`),
  so the game's build (`game_version`), and the map;
* DEM_FileInfo: the demo's length (`duration_s`).

Deadlock's file info carries no game info (players, winner): those come with
`convert`. The match id is the file's name, as the game names its downloads
(`<match id>.dem`). A frame is a varint command (bit 64 set:
Snappy-compressed), a varint tick, a varint size and the protobuf. A demo still
being written, or cut short, has no file info yet: its length comes back empty.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .cli import DEMO_MAGIC
from .install import DEFAULT_MAP

#: EDemoCommands: the two frames read here, and the compression flag.
DEM_FILE_HEADER, DEM_FILE_INFO, DEM_IS_COMPRESSED = 1, 2, 64
#: The fixed header: magic, then the file info's and the spawn groups' offsets.
HEAD = len(DEMO_MAGIC) + 8
#: The level a server records before the match map loads (the header names it then).
MENU_MAP = "start"


class FormatError(ValueError):
    """Not a Deadlock demo, or one whose header does not read."""


def _varint(buf: bytes, at: int) -> tuple[int, int]:
    x = s = 0
    while True:
        if at >= len(buf):
            raise FormatError("the demo ends inside a frame header")
        b = buf[at]
        at += 1
        x |= (b & 0x7F) << s
        s += 7
        if not b & 0x80 or s >= 35:
            return x, at


def _frame(f: Any, at: int, size: int) -> tuple[int, bytes] | None:
    """The frame at byte `at`: its command (compression flag cleared) and its payload, uncompressed."""
    if at < HEAD or at >= size:
        return None
    f.seek(at)
    head = f.read(15)
    command, i = _varint(head, 0)
    _tick, i = _varint(head, i)
    length, i = _varint(head, i)
    if at + i + length > size:
        return None
    f.seek(at + i)
    data = f.read(length)
    if command & DEM_IS_COMPRESSED:
        import snappy

        try:
            data = snappy.decompress(data)
        except Exception as e:  # noqa: BLE001 - a frame that does not unpack is not one this reader knows
            raise FormatError("a compressed frame does not unpack") from e
    return command & ~DEM_IS_COMPRESSED, data


def _parse(cls: Any, data: bytes) -> Any:
    m = cls()
    try:
        m.ParseFromString(data)
    except Exception as e:  # noqa: BLE001 - protobuf's DecodeError
        raise FormatError(f"its {cls.__name__} does not decode") from e
    return m


def build_of(game_directory: str) -> str | None:
    """The build in a Deadlock server's game folder (`/opt/srcds/deadlock/citadel_v6895/citadel` -> 6895)."""
    m = re.search(r"citadel_v(\d+)", game_directory or "")
    return m.group(1) if m else None


def match_id_of(path: Path) -> str | None:
    """The match id the game names its downloads by (`123456789.dem`, `123456789-6895.dem`)."""
    m = re.match(r"(\d+)", path.stem)
    return m.group(1) if m else None


def info(path: Path) -> dict[str, Any]:
    """
    The match as the demo's header and file info describe it. Keys are None
    (or empty) where the demo does not say. Raises `FormatError` (a
    ValueError) for a file that is not a Source 2 demo.
    """
    from gem.proto import demo_pb2

    path = Path(path)
    size = path.stat().st_size
    with path.open("rb") as f:
        head = f.read(HEAD)
        if len(head) < HEAD or head[: len(DEMO_MAGIC)] != DEMO_MAGIC:
            raise FormatError(f"{path.name} is not a Source 2 demo (a .dem.bz2 must be unpacked first)")
        info_at = int.from_bytes(head[8:12], "little", signed=True)
        first = _frame(f, HEAD, size)
        if first is None or first[0] != DEM_FILE_HEADER:
            raise FormatError(f"{path.name} does not start with a demo file header")
        header = _parse(demo_pb2.CDemoFileHeader, first[1])
        try:
            last = _frame(f, info_at, size)
            file_info = _parse(demo_pb2.CDemoFileInfo, last[1]) if last is not None and last[0] == DEM_FILE_INFO \
                else None
        except FormatError:
            file_info = None  # cut short or still being written: the header alone
    if "citadel" not in (header.game_directory or "").lower():
        raise FormatError(f"{path.name} is a Source 2 demo of another game ({header.game_directory or 'unnamed'})")
    # The server starts recording on its menu level; every match is played on the match map.
    map_name = header.map_name if header.map_name and header.map_name != MENU_MAP else DEFAULT_MAP
    return {
        "game": "Deadlock",
        "match_id": match_id_of(path),
        "map": map_name,
        "map_title": None,
        "mode": None,
        "date": None,
        "duration_s": round(float(file_info.playback_time), 3) if file_info is not None and file_info.playback_time
        else None,
        "players": [],
        "teams": [],
        "outcome": None,
        "game_version": build_of(header.game_directory),
    }
