"""The map's layout from its entities: objectives and spawns of both sides, in the level's frame."""

from heat3d_ext_deadlock import layouts
from heat3d_ext_deadlock.entities import read_entities

LUMP = """====0====
classname "npc_boss_tier2"
origin "100 -2000 300"
teamnumber "2"
targetname "amber_walker_yellow"
====1====
classname "destroyable_building"
model "models/npc/shrine_sapphire.vmdl"
origin "10 20 30"
targetname "sapphire_t3_generator_purple"
====2====
classname "trigger_midboss_shield"
origin "0 0 -592"
====3====
classname "info_team_spawn"
origin "0 -10000 1500"
teamnumber "2"
====4====
classname "info_neutral_trooper_camp"
origin "3248 -1888 2499"
====5====
classname "prop_static"
origin "1 2 3"
"""


def test_layout_from_entities():
    doc = layouts.layout(read_entities(LUMP), "dl_midtown", "test")
    assert doc["format"] == "3dheat-layouts" and doc["game"] == "deadlock"
    lay = doc["layouts"][0]
    objs = {o["kind"]: o for o in lay["objectives"]}
    assert objs["walker"]["team"] == 1 and objs["walker"]["lane"] == "yellow"
    # Game (X, Y, Z) -> the level's frame (X, Z, -Y).
    assert objs["walker"]["position"] == [100.0, 300.0, 2000.0]
    assert objs["shrine"]["team"] == 2 and objs["shrine"]["lane"] == "purple"
    assert objs["mid_boss"]["team"] is None
    spawns = lay["spawns"]
    assert {s["vehicle"] for s in spawns} == {"hero", "neutrals"}
    hero = next(s for s in spawns if s["vehicle"] == "hero")
    assert hero["team"] == 1 and hero["type"] == "spawn"
    assert next(s for s in spawns if s["vehicle"] == "neutrals")["team"] is None
