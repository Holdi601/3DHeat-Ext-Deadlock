"""
The map's layout for the viewer (`<map>.layouts.json`, beside its level): the
Walkers, Base Guardians, Shrines, Patrons, base sentries, the Mid-Boss pit and
the shops as objectives; where heroes start, where the lane troopers come
from and the neutral camps as spawns. All from the map's entity lumps, in the
level's frame: game units (X, Z, -Y), as the level is written.

The lane Guardians are not in the map's files: the game places them when a
match starts. A demo has them (they are units of its tables).

Sides: Amber (the game's team 2, the Hidden King) is team 1, Sapphire (team 3,
the Archmother) team 2.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from . import install, level
from .entities import Entity, _text

FORMAT = "3dheat-layouts"
TEAMS = {"2": 1, "3": 2}
TEAM_NAMES = {"1": "Amber", "2": "Sapphire"}

#: Entity class -> (layout type, objective kind, what it is called).
OBJECTIVES = {
    "npc_boss_tier2": ("objective", "walker", "Walker"),
    "npc_barrack_boss": ("objective", "base_guardian", "Base Guardian"),
    "npc_boss_tier3": ("objective", "patron", "Patron"),
    "destroyable_building": ("objective", "shrine", "Shrine"),
    "npc_base_defense_sentry": ("objective", "sentry", "Base sentry"),
    "trigger_midboss_shield": ("objective", "mid_boss", "Mid-Boss"),
    "trigger_item_shop": ("objective", "shop", "Shop"),
}
#: Entity class -> (layout type, what spawns, the figure kind).
SPAWNS = {
    "info_team_spawn": ("spawn", "Heroes", "hero"),
    "info_trooper_spawn": ("vehicle_spawn", "Troopers", "troopers"),
    "info_super_trooper_spawn": ("vehicle_spawn", "Base troopers", "troopers"),
    "info_neutral_trooper_camp": ("vehicle_spawn", "Neutral camp", "neutrals"),
}
LANES = ("yellow", "green", "blue", "purple")
#: Objectives that belong to no side.
NEUTRAL = {"mid_boss"}


def _key(e: Entity, k: str) -> str:
    return _text(e.keys.get(k, ""))


def _team(e: Entity) -> int | None:
    t = TEAMS.get(_key(e, "teamnumber"))
    if t is None:
        low = (_key(e, "targetname") + " " + e.model).lower()
        t = 1 if re.search(r"amber|rebels", low) else 2 if re.search(r"sapphire|combine", low) else None
    return t


def _lane(e: Entity) -> str:
    low = (_key(e, "targetname") + " " + _key(e, "lane")).lower()
    return next((lane for lane in LANES if lane in low), "")


def _pos(e: Entity) -> list[float]:
    x, y, z = e.origin
    return [round(x, 1), round(z, 1), round(-y, 1)]


def layout(entities: list[Entity], map_name: str, tool: str) -> dict[str, Any]:
    objectives: list[dict[str, Any]] = []
    spawns: list[dict[str, Any]] = []
    for e in entities:
        cls = e.classname
        if cls in OBJECTIVES:
            typ, kind, name = OBJECTIVES[cls]
            lane = _lane(e)
            target = _key(e, "targetname").replace("[PR#]", "")
            obj = {"type": typ, "kind": kind, "name": f"{name} {lane}".strip(), "team": None if kind in NEUTRAL else _team(e),
                   "position": _pos(e), "entity": cls, **({"lane": lane} if lane else {}),
                   **({"targetname": target} if target else {})}
            objectives.append(obj)
        elif cls in SPAWNS:
            typ, base, vehicle = SPAWNS[cls]
            lane = _lane(e)
            spawns.append({"type": typ, "team": None if vehicle == "neutrals" else _team(e),
                           "base": f"{base} {lane}".strip(), "vehicle": vehicle, "position": _pos(e)})
    return {"format": FORMAT, "version": 1, "game": "deadlock", "level": map_name, "source": tool, "units": "game units",
            "up": "y", "coordinates": "the level's frame: game units (X, Z, -Y)", "teams": TEAM_NAMES,
            "layouts": [{"id": "default", "name": "Standard", "mode": "default", "aliases": ["normal", "ranked", "unranked"],
                         "objectives": objectives, "zones": [], "spawns": spawns}]}


def export_layouts(name: str, out: str | Path, game: str | None = None, source2viewer: str | None = None,
                   tool_name: str = "", say: Callable[[str], None] = lambda _: None) -> str:
    """Writes the map's layouts to `out` (a .json, or a folder for `<map>.layouts.json`); returns what it holds."""
    folder = install.game_folder(game)
    vpk = install.find_vpk(name, folder)
    tool = install.find_source2viewer(source2viewer)
    with tempfile.TemporaryDirectory() as tmp:
        say(f"reading {vpk.name}: entities")
        lumps = level.read_lumps(tool, vpk, Path(tmp))
    if "default_ents" not in lumps:
        raise RuntimeError(f"{vpk.stem} has no entity lump Source2Viewer could read")
    target = Path(out)
    map_name = target.name[: -len(".layouts.json")] if target.name.endswith(".layouts.json") else vpk.stem
    if not target.name.endswith(".json"):
        target = target / f"{map_name}.layouts.json"
    doc = layout(level.all_entities(lumps), map_name, tool_name)
    doc["gameBuild"] = install.game_build(folder)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    lay = doc["layouts"][0]
    return f"{target}: {len(lay['objectives'])} objectives, {len(lay['spawns'])} spawns"
