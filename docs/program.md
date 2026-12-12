---
title: "The program: status, extract, info"
nav_order: 6
---

# The program: `status`, `extract`, `convert`, `info`

The standalone program `heat3d-deadlock` opens its window when started without arguments. With
arguments it runs the tool's commands ([`list`](list.md), [`level`](level.md), [`layouts`](layouts.md),
[`convert`](convert.md)) and its own, which the window and the 3DHeat app use; they work the same for
scripts. They write into 3DHeat's levels folder (`HEAT3D_LEVELS` changes it), under `deadlock\`.

| Command | Does |
|---|---|
| `heat3d-deadlock --check --json` | what is found and what is missing: the install, Source2Viewer's CLI, free disk space |
| `heat3d-deadlock status [--json]` | each map: `new` (never exported), `changed` (the game updated it), `outdated` (exported by an older version of this tool), `current` |
| `heat3d-deadlock extract [--new] [--changed] [--outdated] [--all] [MAP...] [--progress-json]` | exports the maps chosen - each as `<map>.glb` and `<map>.layouts.json` - and records them, so a game update shows which changed |
| `heat3d-deadlock check-new [--json] [--auto-extract]` | the unattended check: low priority, no window, skips while Deadlock runs or updates |
| `heat3d-deadlock convert DEMO... -o OUT [--progress-json]` | demos into 3DHeat matches, one JSON line per demo with `--progress-json` |
| `heat3d-deadlock info DEMO --json` | what a demo says about its match without converting it: map, length, game build, match id (from the file name) |
| `heat3d-deadlock --update` | looks for a newer release and applies it (asks first) |

The maps `status` and the window list: `dl_midtown` (every match mode, Street Brawl too, is played on it),
`dl_hideout`, and any map a game update adds under a new name; the menu level, the hero test range and
the tutorial are left out.

In the program, `convert` takes demo files and `-o`, as every 3DHeat converter does. The command line's
own options (`--hz`, `--no-sidecars`, or no demo for the replays folder) are
`heat3d-deadlock heat3d-deadlock convert ...` there; in a pip install plain `heat3d-deadlock convert ...`
takes them.

`info` reads only the demo's first and last frames, so it is instant on a demo of any size. Deadlock's
demos carry no players or result in those frames; `convert` reads them.
