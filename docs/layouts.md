---
title: "Objectives and spawns: layouts"
nav_order: 4
---

# Objectives and spawns: `layouts`

```bash
heat3d-deadlock layouts [<map>] -o <file-or-folder> [--game FOLDER] [--source2viewer EXE]
```

writes `<map>.layouts.json` beside the level: the map's objectives and spawns of both teams, in the
level's frame, which the viewer draws as markers on the level. Given a folder, the file goes into it as
`<map>.layouts.json`. Code:
[`heat3d_ext_deadlock/layouts.py`](https://github.com/Holdi601/3DHeat-Ext-Deadlock/blob/main/heat3d_ext_deadlock/layouts.py).

| Kind | From the map's entity |
|---|---|
| Walker | `npc_boss_tier2` |
| Base Guardian | `npc_barrack_boss` |
| Patron | `npc_boss_tier3` |
| Shrine | `destroyable_building` |
| Base sentry | `npc_base_defense_sentry` |
| Mid-Boss (no side) | `trigger_midboss_shield` |
| Shop | `trigger_item_shop` |
| Hero spawn | `info_team_spawn` |
| Trooper and base trooper spawns, by lane | `info_trooper_spawn`, `info_super_trooper_spawn` |
| Neutral camps | `info_neutral_trooper_camp` |

Sides: Amber (the game's team 2) is team 1, Sapphire (team 3) team 2. The lane Guardians are not in the
map's files: the game places them when a match starts, so they come from a demo (they are units of its
tables). On `dl_midtown`: 6 Walkers, 12 Base Guardians, 2 Patrons, 4 Shrines, 8 sentries, the Mid-Boss
pit, the shops, and the hero, trooper and neutral spawns by team and lane. The hideout has a shop and two
hero spawns.

Exit status: 0 written; 1 the map's entities did not read; 2 no install, no such map or no Source2Viewer
CLI.
