"""
What is on each hero and unit: the buffs, debuffs, shields and stuns the
game calls modifiers, from the demo's string table `ActiveModifiers`.

An entry is a small protobuf, one per effect on one unit; it is written again
as the effect changes, and with kind 2 as it ends. Worked out here from a
demo, field number by field number:

     1  1 on, 2 gone          2  the unit it is on (an entity handle)
     3  its serial number     4  what it is (a hash of `ability/modifier`)
     5  how many stacked      6  the most that stack
     7  when it was put on (game seconds; set again as it is renewed)
     8  how long it lasts (none, or a huge number: until something ends it)
     9  who caused it        10  with which ability (handles)
    13  the ability's name (a hash)
    15  when it began

A hash is MurmurHash2 of the lower-case name with the engine's seed. The
abilities' names stand in the demo itself (`EntityNames`), so every effect
says which ability or item it is from. What one ability's several effects
are called is only in the game's files; those stay numbers (`effectId`).

Of the effects seen to end, those with a length end when it is over.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .source2 import handle_index

TABLE = "ActiveModifiers"
SEED = 0x31415926
#: Lengths from here on mean "until something ends it" (the game writes 999999).
ENDLESS = 9999.0


def token(name: str) -> int:
    """The engine's number for a name: MurmurHash2, lower case."""
    data = name.lower().encode("utf-8")
    m, mask = 0x5BD1E995, 0xFFFFFFFF
    h = (SEED ^ len(data)) & mask
    whole = len(data) & ~3
    for (k,) in struct.iter_unpack("<I", data[:whole]):
        k = k * m & mask
        h = (h * m & mask) ^ ((k ^ k >> 24) * m & mask)
    rest = data[whole:]
    if rest:
        h = (h ^ int.from_bytes(rest, "little")) * m & mask
    h = (h ^ h >> 13) * m & mask
    return h ^ h >> 15


def fields(data: bytes) -> dict[int, Any]:
    """An entry's fields by number: ints, floats (4 bytes) and bytes. ValueError when it is no protobuf."""
    out: dict[int, Any] = {}
    i, n = 0, len(data)

    def varint() -> int:
        nonlocal i
        value = shift = 0
        while True:
            if i >= n or shift > 63:
                raise ValueError("cut off")
            b = data[i]
            i += 1
            value |= (b & 0x7F) << shift
            if b < 0x80:
                return value
            shift += 7

    while i < n:
        key = varint()
        kind = key & 7
        if kind == 0:
            value: Any = varint()
        else:
            size = {1: 8, 5: 4}.get(kind) if kind != 2 else varint()
            if size is None or i + size > n:
                raise ValueError("cut off")
            value = data[i : i + size]
            i += size
            if kind == 5:
                value = struct.unpack("<f", value)[0]
        out[key >> 3] = value
    return out


@dataclass
class Effect:
    unit: int  # entity index
    serial: int
    start: int  # tick
    kind: int  # hash of what it is
    ability: int  # hash of the ability or item it is from, 0: not said
    caster: int | None  # entity index
    length: float | None  # seconds, None: until something ends it
    stacks: int
    end: int | None = None  # tick; None: still on, or its end not told, as the demo stops
    renewed: int = 0


class Effects:
    """Fed every change of the table in stream order; `all` holds each effect once."""

    def __init__(self) -> None:
        self.all: list[Effect] = []
        self.unread = 0
        self._open: dict[tuple[int, int], Effect] = {}
        self._slot: dict[int, tuple[int, int]] = {}  # table slot -> the effect in it
        self._applied: dict[tuple[int, int], Any] = {}

    def seen(self, tick: int, slot: int, value: bytes | None) -> None:
        if not value:
            return
        try:
            f = fields(value)
            unit, serial = handle_index(f[2]), int(f[3])
        except (KeyError, ValueError):
            self.unread += 1
            return
        if unit is None:
            return
        key = (int(f[2]), serial)
        if f.get(1) == 2:
            self._end(key, tick)
            return
        before = self._slot.get(slot)
        if before is not None and before != key:  # its place was given to another effect: it had ended
            self._end(before, tick)
        self._slot[slot] = key
        length = f.get(8)
        length = float(length) if isinstance(length, float) and 0 < length < ENDLESS else None
        e = self._open.get(key)
        if e is None:
            e = self._open[key] = Effect(unit, serial, tick, int(f.get(4, 0)), int(f.get(13, 0)),
                                         handle_index(f[9]) if 9 in f else None, length, 1)
            self.all.append(e)
        elif f.get(7) != self._applied.get(key):
            e.renewed += 1
            e.length = length
        e.stacks = max(e.stacks, int(f.get(5, 1)))
        self._applied[key] = f.get(7)

    def _end(self, key: tuple[int, int], tick: int) -> None:
        e = self._open.pop(key, None)
        if e is not None:
            e.end = tick
        self._applied.pop(key, None)


def hook(parser: Any, effects: Effects) -> Callable[[], None]:
    """`effects` sees every change of the table `parser` reads. Returns what undoes it (as `keep.hook`)."""
    import gem.state.string_table as gst

    apply_items = gst._apply_items

    def applying(table: Any, items: Any) -> None:
        items = list(items)
        apply_items(table, items)
        if table.name == TABLE:
            for item in items:
                effects.seen(int(parser.tick), item.index, item.value)

    gst._apply_items = applying

    def restore() -> None:
        gst._apply_items = apply_items

    return restore


def names(parser: Any) -> dict[int, str]:
    """The hash of every name the demo's entities have (`EntityNames`): the abilities and items among them."""
    table = parser.string_tables.get_by_name("EntityNames")
    return {token(v[0]): v[0] for v in table.items.values() if v and v[0]} if table is not None else {}


def table(effects: Iterable[Effect], by_hash: dict[int, str], at: Callable[[int], float], slots: dict[int, int],
          players: dict[int, str], match: str) -> Any:
    """`<match>.effects.parquet`: one row an effect, on heroes and every other unit."""
    import json

    import pyarrow as pa

    rows = sorted(effects, key=lambda e: (e.start, e.unit, e.serial))

    def text(values: list[str]) -> Any:
        return pa.array(values, type=pa.string()).dictionary_encode()

    def slot(index: int | None) -> int:
        return slots.get(index, -1) if index is not None else -1

    return pa.table({
        "time": pa.array([at(e.start) for e in rows], type=pa.float64()),
        "end": pa.array([None if e.end is None else at(e.end) for e in rows], type=pa.float64()),
        "tick": pa.array([e.start for e in rows], type=pa.int32()),
        "unit": pa.array([e.unit for e in rows], type=pa.int32()),
        "slot": pa.array([slot(e.unit) for e in rows], type=pa.int8()),
        "player": text([players.get(slot(e.unit), "") for e in rows]),
        "from": text([by_hash.get(e.ability, "") for e in rows]),
        "by": pa.array([e.caster for e in rows], type=pa.int32()),
        "byPlayer": text([players.get(slot(e.caster), "") for e in rows]),
        "length": pa.array([e.length for e in rows], type=pa.float32()),
        "stacks": pa.array([e.stacks for e in rows], type=pa.int32()),
        "renewed": pa.array([e.renewed for e in rows], type=pa.int32()),
        "effectId": pa.array([e.kind for e in rows], type=pa.uint32()),
        "fromId": pa.array([e.ability for e in rows], type=pa.uint32()),
    }).replace_schema_metadata({"heat3d": json.dumps({"kind": "deadlock-demo-effects", "match": match})})


def write(path: Path, *args: Any) -> Path:
    import pyarrow.parquet as pq

    pq.write_table(table(*args), path, compression="snappy")
    return path
