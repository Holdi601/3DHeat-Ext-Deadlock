---
title: Command reference
nav_order: 90
---

# Command reference

Generated from the code by `tools/gen_docs_reference.py`: do not edit by hand.
The other pages explain each command step by step. The standalone program's own commands (`status`, `extract`, `convert`, `info`, `--check`) are on [The program](program.md).

## `heat3d-deadlock`

```text
usage: heat3d-deadlock [-h] [--version]
                       {list,level,layouts,convert,models,catalog} ...

Deadlock's map and demos from your own install into 3DHeat

positional arguments:
  {list,level,layouts,convert,models,catalog}
    list                where Deadlock and Source2Viewer's CLI are, the maps and the
                        replays saved
    level               the map as a level (.glb) under the demo tables
    layouts             walkers, guardians, patrons, shrines and spawns as
                        <map>.layouts.json
    convert             each demo as 3DHeat tables: <match>.parquet, .units.parquet,
                        .match.json, sidecars
    models              heroes and troopers with their animations as a local model
                        pack for the viewer
    catalog             heroes, abilities and items with their names, radii, ranges
                        and times

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
```

### `heat3d-deadlock list`

```text
usage: heat3d-deadlock list [-h] [--game GAME] [--source2viewer SOURCE2VIEWER]

options:
  -h, --help            show this help message and exit
  --game GAME           the Deadlock folder or its game/citadel (default: found in
                        your Steam libraries)
  --source2viewer SOURCE2VIEWER
                        Source2Viewer-CLI's path (default: HEAT3D_SOURCE2VIEWER, PATH,
                        then the current folder)
```

### `heat3d-deadlock level`

```text
usage: heat3d-deadlock level [-h] -o OUT [--game GAME] [--source2viewer SOURCE2VIEWER]
                             [--detail DETAIL] [--no-lod-steps] [--no-textures]
                             [map]

positional arguments:
  map                   the map's name as list prints it (default: dl_midtown) or the
                        path to its .vpk

options:
  -h, --help            show this help message and exit
  -o, --out OUT         the .glb to write
  --game GAME           the Deadlock folder or its game/citadel (default: found in
                        your Steam libraries)
  --source2viewer SOURCE2VIEWER
                        Source2Viewer-CLI's path (default: HEAT3D_SOURCE2VIEWER, PATH,
                        then the current folder)
  --detail DETAIL       vertex clustering cell in game units for walls and props
                        (default 0: every triangle kept)
  --no-lod-steps        keep the drawn map as one mesh (default: its structures in
                        cells with simplified shapes for the distance, so 3DHeat's
                        Level detail has steps; Full stays the map as written)
  --no-textures         the collision mesh alone, untextured (before 0.4.0), not the
                        world as the game draws it
```

### `heat3d-deadlock layouts`

```text
usage: heat3d-deadlock layouts [-h] -o OUT [--game GAME]
                               [--source2viewer SOURCE2VIEWER]
                               [map]

positional arguments:
  map                   the map's name as list prints it (default: dl_midtown)

options:
  -h, --help            show this help message and exit
  -o, --out OUT         the .layouts.json to write, or the folder of the map's level
  --game GAME           the Deadlock folder or its game/citadel (default: found in
                        your Steam libraries)
  --source2viewer SOURCE2VIEWER
                        Source2Viewer-CLI's path (default: HEAT3D_SOURCE2VIEWER, PATH,
                        then the current folder)
```

### `heat3d-deadlock convert`

```text
usage: heat3d-deadlock convert [-h] -o OUT [--game GAME] [--hz HZ] [--no-sidecars]
                               [demo ...]

positional arguments:
  demo           a .dem demo or a folder of them (default: Deadlock's replays folder)

options:
  -h, --help     show this help message and exit
  -o, --out OUT  the folder to write to
  --game GAME    the Deadlock folder or its game/citadel (default: found in your Steam
                 libraries)
  --hz HZ        hero samples a second (default 8, every eighth tick)
  --no-sidecars  skip the packets/entities/strings sidecars (faster; the table and
                 match document only)
```

## Output

### `.glb` parts

`ground:<surface>` and `structure:<surface>` for the surfaces `world`, `props`, `foliage`, `glass`, `cover`; `structure:shrine` (the Shrines, placed). Maps cut to the play area: `dl_midtown`.

`asset.generator`: `heat3d_ext_deadlock`.

### `<map>.layouts.json`

`format` `3dheat-layouts`; objectives: `walker` (Walker), `base_guardian` (Base Guardian), `patron` (Patron), `shrine` (Shrine), `sentry` (Base sentry), `mid_boss` (Mid-Boss), `shop` (Shop); spawns: `spawn` (Heroes), `vehicle_spawn` (Troopers), `vehicle_spawn` (Base troopers), `vehicle_spawn` (Neutral camp).

### `<match>.parquet`

`time`, `tick`, `event`, `slot`, `player`, `figure`, `hero`, `team`, `life`, `x`, `y`, `z`, `health`, `maxHealth`, `level`, `other`, `value`, `text`, `dirX`, `dirY`, `dirZ`, `target`, `targetFrom`, `toX`, `toY`, `toZ`, `toFrom`, `pitch`, `souls`, `unspentSouls`, `kills`, `deaths`, `assists`, `lastHits`, `denies`, `heroDamage`, `heroHealing`, `selfHealing`, `objectiveDamage`, `abilityPoints`, `killStreak`, `crouch`, `airborne`, `zipline`.

Footer `heat3d` hints: kind `deadlock-demo`, axes {'up': 'z', 'flipX': False, 'flipY': True, 'flipZ': False, 'scale': 1}, entity size 32.

### `<match>.units.parquet`

Footer kind `deadlock-demo-units`; extra columns `name`, `class`, `team`, `health`, `owner`, `match`.

### Kept whole

`<match>.packets.parquet`, `<match>.entities.parquet`, `<match>.strings.parquet`.

### `<match>.effects.parquet`

Every effect the game put on a unit: when it began and ended, on whom, by whom, its ability, stacks and stated length.

### `<match>.match.json`

`selfCheck.completeness` counts what was read and kept, `selfCheck.crossCheck` the deaths and kills against the game's own scoreboard.
