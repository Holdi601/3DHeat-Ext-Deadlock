"""
A map's entity lumps (`maps/<map>/entities/*.vents_c`), as Source2Viewer
decompiles them to text: each entity's class, model, place, turn and scale,
and every other key. Shared with the 3DHeat Dota tool, whose maps are written
the same way.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np


def rotation(pitch: float, yaw: float, roll: float) -> np.ndarray:
    """Source's angles in degrees (pitch about Y, yaw about Z, roll about X) as a matrix: columns forward, left, up."""
    p, y, r = (math.radians(a) for a in (pitch, yaw, roll))
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    return np.array(
        [
            [cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy],
            [cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy],
            [-sp, sr * cp, cr * cp],
        ]
    )


# ------------------------------------------------------------------ entities


@dataclass
class Entity:
    classname: str
    model: str = ""
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)
    angles: tuple[float, float, float] = (0.0, 0.0, 0.0)
    scales: tuple[float, float, float] = (1.0, 1.0, 1.0)
    keys: dict[str, str] = field(default_factory=dict)

    def place(self, points: np.ndarray) -> np.ndarray:
        """Model-space points (game units) where this entity puts them in the world."""
        return (points * np.array(self.scales)) @ rotation(*self.angles).T + np.array(self.origin)


_VECTOR = re.compile(r"^\[\s*([-\d.eE+]+)\s*,\s*([-\d.eE+]+)\s*,\s*([-\d.eE+]+)\s*\]$")


def _text(value: str) -> str:
    """A key's value without its quotes or `resource_name:` tag."""
    value = value.strip()
    if value.startswith("resource_name:"):
        value = value[len("resource_name:"):]
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    return value


def _vector(value: str | None, default: tuple[float, float, float]) -> tuple[float, float, float]:
    if value is None:
        return default
    m = _VECTOR.match(value.strip())
    if m:
        return (float(m.group(1)), float(m.group(2)), float(m.group(3)))
    parts = _text(value).split()  # older lumps write "x y z"
    try:
        return (float(parts[0]), float(parts[1]), float(parts[2])) if len(parts) == 3 else default
    except ValueError:
        return default


def read_entities(text: str) -> list[Entity]:
    """
    An entity lump as Source2Viewer decompiles it: blocks headed `====<n>====`,
    one `key value` per line. Lines starting with `@` are outputs and skipped.
    """
    out: list[Entity] = []
    for block in re.split(r"^====\d+====\s*$", text, flags=re.M):
        keys: dict[str, str] = {}
        for line in block.splitlines():
            line = line.strip()
            if not line or line.startswith("@"):
                continue
            head, _, rest = line.partition(" ")
            keys[head] = rest.strip()
        if "classname" not in keys:
            continue
        out.append(
            Entity(
                classname=_text(keys["classname"]),
                model=_text(keys.get("model", "")),
                origin=_vector(keys.get("origin"), (0.0, 0.0, 0.0)),
                angles=_vector(keys.get("angles"), (0.0, 0.0, 0.0)),
                scales=_vector(keys.get("scales"), (1.0, 1.0, 1.0)),
                keys=keys,
            )
        )
    return out


def shown_layers(entities: list[Entity]) -> set[str]:
    """The world layers shown when a match starts: an `info_world_layer` whose spawn flags have bit 1."""
    shown = set()
    for e in entities:
        if e.classname == "info_world_layer":
            try:
                flags = int(_text(e.keys.get("spawnflags", "0")))
            except ValueError:
                flags = 0
            if flags & 1:
                shown.add(_text(e.keys.get("layername", "")))
    return shown


def entities_of(lumps: dict[str, str]) -> list[Entity]:
    """
    The entities present when a match starts, from the lumps by name (without
    folder or extension): `default_ents`, and each world layer that starts shown.
    The layers that start hidden hold what appears when a base falls.
    """
    base = read_entities(lumps.get("default_ents", ""))
    shown = shown_layers(base)
    out = list(base)
    for name, text in sorted(lumps.items()):
        if name != "default_ents" and name in shown:
            out += read_entities(text)
    return out
