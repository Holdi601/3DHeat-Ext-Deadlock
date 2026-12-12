---
title: "Finding things: list"
nav_order: 2
---

# Finding things: `list`

```bash
heat3d-deadlock list [--game FOLDER] [--source2viewer EXE]
```

prints where Deadlock is installed and its build, each map in its `game\citadel\maps` folder with its size,
the replays folder with each demo there, and where Source2Viewer's CLI is. Run it first: when it ends with
`Source2Viewer CLI at ...` and exits with 0, [`level`](level.md) has all it needs.

```text
Deadlock at C:\Program Files (x86)\Steam\steamapps\common\Deadlock\game\citadel (build 6899)
  dl_hideout                  321.1 MB
  dl_midtown                 1167.0 MB
  hero_testing                181.4 MB
  new_player_basics           304.1 MB
  start                         0.2 MB
replays: C:\...\Deadlock\game\citadel\replays
  123456789.dem                 250.0 MB
Source2Viewer CLI at C:\Tools\Source2Viewer-CLI.exe
```

`dl_midtown` is the map every match is played on (Street Brawl too); `dl_hideout` is the hideout between
matches. `hero_testing` (the hero test range), `new_player_basics` (the tutorial) and `start` (the menu)
are not shown by the window and `status`, but `level` exports them when asked by name.

## Where Deadlock is looked for

`--game` first: the `Deadlock` folder or its `game\citadel` folder. Without it, `steamapps\common\Deadlock`
in every Steam library: Steam's own folder (from the registry, else `C:\Program Files (x86)\Steam`,
`~/.steam/steam` or `~/.local/share/Steam`) and each library its `steamapps\libraryfolders.vdf` lists. The
first install found is used.

## Where the replays are

Deadlock saves a match's replay you download (match history -> the match -> **Download Replay**) to
`<Deadlock>\game\citadel\replays\<match id>.dem`. The folder appears with the first download; until then
`list` says `not there yet`.

## Where Source2Viewer's CLI is looked for

1. `--source2viewer <path>`;
2. the `HEAT3D_SOURCE2VIEWER` environment variable;
3. `Source2Viewer-CLI` on `PATH`;
4. the current folder, then the tool's own folder.

## Exit status

0 found everything; 2 no Deadlock install (or `--game` is no Deadlock folder), or no Source2Viewer CLI. The
message says which.
