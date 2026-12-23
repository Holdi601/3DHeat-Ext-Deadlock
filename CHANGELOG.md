# Changelog

## Unreleased

- An extract that writes an empty or broken .glb (or any other empty file) is no longer recorded as
  installed: the map fails with "<file>: empty or broken glTF, not installed", and the status shows such a
  file already in the levels folder as `changed`, so the program offers to extract it again.
- A tint mask resized to its colour image keeps its weight where its alpha is 0 or low: each channel is
  resized on its own (Pillow weights an RGBA picture's colour by its alpha, which dropped the tint there).

## 0.3.0

- `models`: every hero and the lane troopers of both teams as a local model pack for the viewer: the model in its
  materials and three levels of detail, its skeleton, a `rig`, a portrait, and its animations from the game's own
  animation files (`idle`, `run`, `crouch`, `crouchRun`, `attack`, `reload`, `melee`, `slide`, `zipline`, `climb`,
  `death`, and `cast:`/`channel:<ability>` where the game has a file named as the ability's action), with how fast a
  run travels and how a death ends; the abilities' pictures as icons. The moves every hero has (jump, dash, mantle, melee, parry,
  zip line, rope) are clips of their abilities too, as the demo tables name them. The program offers it as content of its own.

## 0.2.0

- `crouch`, `airborne` and `zipline` columns: whether a hero is ducked, has no
  ground under the feet, or rides a zip line, from the demo's own pawn state,
  in the columns every 3DHeat converter shares. The figures crouch and jump by
  them. A demo converted before has none; convert it again.

## 0.1.0

- First version. `level`: Deadlock's map (`dl_midtown`) from your own install
  as a 3DHeat level - ground, walls, props, glass, foliage and the Shrines,
  from the map's collision mesh, read by Source2Viewer's CLI. `layouts`: the
  Walkers, Base Guardians, Shrines, Patrons, base sentries, the Mid-Boss pit,
  the shops and the spawns of both teams. `convert`: a demo (.dem) as 3DHeat
  tables - every hero 8 times a second, kills, deaths, assists, objectives,
  abilities, shots, souls, items, chat and pings where they happened; every
  other unit once a second; the match document with a self-check against the
  game's scoreboard; everything else kept whole in sidecars. `list`: the
  install, its maps and the replays folder.
- `tools/check_alignment.py`: do a demo's heroes stand on the level.
- The standalone program `heat3d-deadlock` for Windows, Linux and macOS (no
  Python needed): a window that finds Deadlock, lists its maps (`dl_midtown`,
  `dl_hideout`; new ones after a game update marked), exports them with their
  layouts into 3DHeat's levels folder and converts demos; `status`, `extract`,
  `convert`, `info` and `--check` for scripts and the 3DHeat app. `info`: a
  demo's map, length and game build from its first and last frames.
- Maps other than `dl_midtown` are kept whole (the hideout's rooms lie outside
  the match map's play area).
