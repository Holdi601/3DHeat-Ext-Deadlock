---
title: "Abilities and items: catalog"
nav_order: 5.7
---

# Abilities and items: `catalog`

```bash
heat3d-deadlock catalog [-o <file.json>] [--game FOLDER] [--source2viewer EXE]
```

writes what the game's own scripts say about its heroes, abilities and shop items, so that 3DHeat can show an ability
with its real range, radius and timing. Without `-o` it goes to `$HEAT3D_LEVELS/deadlock/catalog.json`, else into the
current folder. The file stays on your machine. Code:
[`heat3d_ext_deadlock/catalog.py`](https://github.com/Holdi601/3DHeat-Ext-Deadlock/blob/main/heat3d_ext_deadlock/catalog.py).

`gameBuild` is the build the numbers are from. Numbers change with the game's updates: a demo of an older build may have
been played with others.

Each ability has, where the scripts say it:

| Field | Holds |
|---|---|
| `name`, `owner` | the English name; the hero it belongs to (empty for the moves all heroes share) |
| `numbers` | `castRange`, `radius`, `speed` in game units; `castPoint` (from the beginning until it goes off), `channelTime`, `duration`, `cooldown`, `delay` in seconds; `charges` |
| `numberKeys` | the script's own name for each number |
| `area` | the shape of the effect: `circle`, `line`, `cone` or `wall`, `at` the hero (`self`), the unit struck (`target`) or a `point`; its measures; `grows` for a circle that widens; `keys` |
| `scales` | what each upgrade adds: `level2` to `level4`; they add up |
| `scalesWith` | which of the hero's stats a number follows: `range`, `radius`, `duration`, `cooldown` |
| `behaviour`, `damageType` | the script's behaviour flags; `spirit`, `bullet` or `melee` |

Items have `gives`: by how many per cent they raise such a stat.

The scripts write lengths in metres. A metre is 39.37 game units (a unit is an inch), which is what the walls, turrets
and bombs in recorded matches measure. What the scripts do not say is left out: an ability that strikes one unit has no
`area`, one that is held until the player lets go has no `channelTime`.
