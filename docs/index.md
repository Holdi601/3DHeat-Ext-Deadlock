---
title: Home
nav_order: 1
---

# 3DHeat Deadlock

**What is it?** One program for Deadlock in the [3DHeat](https://github.com/Holdi601/3DHeat) viewer
([documentation](https://holdi601.github.io/3DHeat/)). It turns Deadlock's maps, read from **your own
install**, into 3D levels - models of the map you can fly over: the streets, buildings, walls, props and
the Shrines, with a layout file naming every Walker, Base Guardian, Shrine, Patron, base sentry, the
Mid-Boss pit, the shops and the spawns. And it reads Deadlock demos (`.dem`, the game's replay downloads)
into tables: every hero's track, who played it, and what happened where - kills, deaths, objectives,
abilities, shots, souls, item buys, pings.

**Why would I use it?** To see a Deadlock match - yours or any you have the demo of - as a heatmap and a
replay on the game's own map in 3D: where a hero spent the game, where the fights were, which lanes were
pushed.

**Example:** `heat3d-deadlock level -o levels/deadlock/dl_midtown.glb` -> the match map as a level, in the
units and axes of the Deadlock tables: no placing or scaling in the viewer.
`heat3d-deadlock convert 123456789.dem -o tables` -> `tables/123456789.parquet`, the table to open in the
viewer, with the match and the side tables beside it.

**Its own project:** each game reader is its own small project with its own licence file, releases and
issue tracker, so it can be installed, updated and maintained on its own, without affecting the viewer or
the other tools. The levels and tables it writes stay on your machine.

## The standalone program (no Python needed)

Each [release](https://github.com/Holdi601/3DHeat-Ext-Deadlock/releases/latest) has a ready-to-run program
for Windows (`heat3d-deadlock-<version>-windows-x64.zip`), Linux (`...-linux-x64.tar.gz`, also for Steam
Deck) and macOS (`...-macos-arm64.tar.gz`), with a `SHA256SUMS` file to check the download. Unpack it
anywhere and start `heat3d-deadlock` (on macOS the first start may need *Open* from the right-click menu,
as the program is not notarised). Unzip Source2Viewer's CLI next to it for the maps (demos do not need it).
Without arguments it opens a window that finds Deadlock, shows the maps (new ones after a game update
marked), exports the ones you pick into 3DHeat's levels folder and converts demos. The 3DHeat app's
Extractors panel installs, updates and starts it for you.

The same program runs every command: `heat3d-deadlock list`, `heat3d-deadlock level ...`, and for scripts
the [program's own commands](program.md): `status`, `extract`, `convert`, `info`, `--check`.

## Quick start with Python

You need Python 3.10 or later, Deadlock installed through Steam, and for the maps Source2Viewer's command
line ([Before you start](before-you-start.md) walks through all three). One command installs the tool:

```bash
python -m pip install https://github.com/Holdi601/3DHeat-Ext-Deadlock/archive/refs/tags/v0.3.0.zip
heat3d-deadlock list                                          # the install, its maps and replays folder
heat3d-deadlock level -o "<levels>\deadlock\dl_midtown.glb"   # the match map as a level
heat3d-deadlock layouts -o "<levels>\deadlock"                # its objectives and spawns
heat3d-deadlock convert -o tables                             # every demo in the replays folder
```

`<levels>` is the viewer's levels folder, where it finds a level by the table's map name. Then open
`tables\<match>.parquet` in the viewer (**Source -> Files...**, or drop it on the Source panel); the level
under it loads by itself.

When a new release is out, the tool says so when it starts and offers to update itself
(`python -m heat3d_ext_deadlock.update` does the same).

## Pages

| Page | What it covers |
|---|---|
| [Before you start](before-you-start.md) | Python, Source2Viewer, a terminal, a first run |
| [Finding things: list](list.md) | where Deadlock, its maps, its replays and Source2Viewer's CLI are found |
| [Building a level: level](level.md) | the map as a level: options, parts, how it was checked |
| [Objectives and spawns: layouts](layouts.md) | the layout file beside the level |
| [Converting demos: convert](convert.md) | demos as tables: options, every file and event, how it was checked |
| [Abilities and items: catalog](catalog.md) | names, ranges, radii and times from the game's scripts |
| [The program: status, extract, info](program.md) | the standalone program's own commands, for the window and scripts |
| [Command reference](cli-reference.md) | every option, generated from the code |
| [Terms and licence](terms.md) | the game's files, Source2Viewer's and gem-dota's licences |
| [Maintaining](maintaining.md) | game updates, checks, tests |
