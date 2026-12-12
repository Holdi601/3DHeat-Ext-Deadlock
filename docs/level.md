---
title: "Building a level: level"
nav_order: 3
---

# Building a level: `level`

```bash
heat3d-deadlock level [<map>] -o <file.glb> [--game FOLDER] [--source2viewer EXE] [--detail UNITS]
```

writes a Deadlock map as level geometry for the 3DHeat viewer, in the frame and units the
[Deadlock tables](convert.md) are drawn in. Code:
[`heat3d_ext_deadlock/level.py`](https://github.com/Holdi601/3DHeat-Ext-Deadlock/blob/main/heat3d_ext_deadlock/level.py).

| Option | Does |
|---|---|
| `<map>` | the map's name as [`list`](list.md) prints it (default `dl_midtown`, the match map), or the path to a map's `.vpk` |
| `-o`, `--out FILE` | the `.glb` to write (required); its folder is made when missing |
| `--game FOLDER` | the `Deadlock` folder or its `game\citadel`, when Deadlock is in no Steam library |
| `--source2viewer EXE` | Source2Viewer's CLI, when it is not found on its own ([list](list.md) says where it looks) |
| `--detail UNITS` | merge the walls' and props' points within this many game units (default 0: every triangle kept) |

It prints one line when done:

```text
levels\deadlock\dl_midtown.glb: dl_midtown, 2,929,417 triangles (... ground) in 11 parts; 4 shrines
```

The match map takes a minute or two and about 250 MB; the hideout a few seconds and about 40 MB. Put the
file in the viewer's levels folder as `<levels>\deadlock\<map>.glb`: the viewer finds it by the table's map
name and loads it under a Deadlock table by itself.

## What it holds

The map's **collision geometry** (`maps/<map>/world_physics`) - what heroes walk on and bump into - read
from your install by Source2Viewer, plus the **Shrines**, placed with their models from `pak01_dir.vpk`
where the map's entities stand them. Split into parts by surface and by the faces' direction:

| Part | Holds |
|---|---|
| `ground:<surface>` | faces at most about 45 degrees off level: streets, floors, rooftops, stairs |
| `structure:<surface>` | walls and the rest |
| surfaces | `world` (the city), `props` (trees, lamps, fences the camera sees through), `foliage`, `glass`, `cover`; `structure:shrine` |

Invisible walls (player and NPC clips, sky clips) and the sky are left out. On `dl_midtown` so is
everything outside the play area (the skybox's far scenery); every other map is kept whole, as the
hideout's rooms lie far from the city's centre. No textures: the shapes alone, as the other Source 2 map
tools of 3DHeat draw them.

Coordinates: Source2Viewer writes glTF in metres with Y up; that is undone, and the level written in game
units (an inch) the way the viewer draws the Deadlock tables: (X, Z, -Y).

## How it was checked

`tools/check_alignment.py <level.glb> <match>.parquet` looks straight down from 20,000 sampled hero
positions of a converted demo for the level's ground. On a real match about three quarters of the heroes
stood within 48 units over a surface (median gap half a unit; the rest jumping, dashing, on zip lines),
0.03 % under everything and none off the map. A wrong cell origin puts 99.8 % off the map and swapped axes
29 % under it; the script exits 1 for both.
