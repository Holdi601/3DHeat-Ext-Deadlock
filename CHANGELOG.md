# Changelog

## 0.6.0 (unreleased)

- **The big street map comes out on more PCs.** Extracting it is faster and needs about a third of the memory it
  needed before.

### Details

- `level`: only the vertices a piece of the world uses are read. A big map's pieces share buffers of 250,000 vertices
  each, and every piece read them whole: 45 minutes on the street map, now minutes.
- `level`: the exported world is let go once its triangles are taken, and thinned pieces take the place of the whole
  ones one by one, so nothing of it is in memory twice.

## 0.5.0

- **The map looks like the game's.** It has its textures and colours and stays smooth from far away. Extract the map
  again to get this.
- **See every ability as it is used.** When a cast starts and whether it is broken off, where it was aimed and at
  whom, and every buff, stun and slow on a hero. Convert older matches again to get it.
- **The third and fourth ability have their right name.** They were shown as "other".
- **Every conversion tells you whether it is complete.** It looks for missing players, impossible positions, missing
  kills and a missing end, and says what is not right.
- **Converted matches show up in the Library by themselves.** A folder you chose yourself stays as it is, and
  matches converted before stay where they are.
- **Coming from 0.3.0 or older:** updating inside the old program does not work on Windows. Close it, click the file
  that ends in `windows-x64.zip` under **Assets** on this page, unpack it into a new folder and start it from there.
  Your settings stay. You do this only once: after that, updates install themselves. If you use the 3DHeat app, it
  updates its tools for you.

### Details

- Every conversion checks itself: are all people of the replay there, inside the map, moving at a plausible speed,
  for the whole length, with their kills and the winner? The answer, `good` or `incomplete` with the reason, is in the
  table's footer (`heat3d_check`), in the match document (`selfCheck.check`) and on one `HEAT3D_CHECK` line per file
  (https://github.com/Holdi601/3DHeat/blob/main/docs/converters.md#the-verdict).
- Buffs and debuffs: every effect on every unit in `<match>.effects.parquet` (which ability or item it is from, who
  caused it, how long, how many stacked), and what others put on a hero, or what runs out by itself, as `modifier` and
  `modifier_end` rows in the table.
- A dead hero has no positions once the game has taken the body away (four seconds after the death): it keeps them, dead,
  at their base until they are back, and they were shown lying there.
- Who won is on every row: `won`, `matchWon`, `round`, `roundEndReason`.
- `catalog`: a new command. Heroes, their abilities and the shop's items from the game's own scripts, with their
  English names, as `catalog.json`: cast range, cast time, channel, duration, cooldown, projectile speed, the shape of
  what an ability does (circle, line, cone, wall, a circle that grows) with the script's own value named behind each
  number, what each upgrade adds, and which items raise range, radius or duration. Metres become game units at an inch a
  unit, as the demos' own walls and ranges have them. What the scripts do not say is left out.
- `convert`: casts whole. `cast_start` when a hero begins, `ability` when it goes off, `cast_stop` when it does not,
  `channel_end` with the seconds channelled; where it was aimed (`toX..Z`) and at whom (`target`), said to be recorded by
  the demo or paired with the hit that followed; what an ability puts into the world (`ability_object` until
  `ability_object_end`); melee swings (`attack`); stunned, slowed, rooted, silenced and more (`status`, `status_end`);
  a hero in another form (`transform`). The status bits differ between game builds, so they are proved against what the
  demo says otherwise (riding a zip line, sliding, in the shop); without that proof the rows are left out and the match
  document says so.
- `convert`: an `ability` row's `value` is the ability's level (1 to 4). It was the slot, and read doubled: third and
  fourth abilities were called `other` instead of `ability`. A channelled ability's row stands where the channel begins.
- `models`: an ability's clips are those the hero's own animation graph plays for it (`cast:`, `channel:`, `release:`,
  `active:` while its effect is on the hero, `end:`), no longer guessed from file names, with the part of the body they
  move (`layer`) and the moment it goes off (`eventAt`); `stun` is a new clip. Each clip says how it was found (`from`:
  `action`, `name`, or `generic` for the hero's ordinary casting where the graph plays nothing).
- Detail steps for maps: after the textured map is written its structures are cut into cells, each a placed kind
  whose finest shape is the map exactly as before and whose coarser shapes (about 1/4, 1/16, 1/64 of the triangles)
  are drawn with distance (3DHeat-GameFiles 1.7.0 `lod-steps`, now a dependency). 3DHeat's Level detail has real
  steps: Full is the map as before, triangle for triangle. `level --no-lod-steps` keeps one mesh. The collision scene
  is unchanged; maps written before keep working (not outdated), `python -m heat3d_gamefiles lod-steps <map.glb>`
  gives them steps.
- A check for new maps reads a game's item lists and hashes its big archives again only when the game or the tool changed,
  and no longer holds the PC up while it runs.
- Converted matches go to the 3DHeat library's own folder for the game by default, so they show up in the Library by
  themselves. Matches converted before stay where they are.
- Everything since 0.3.0 is in this version too; the changes of 0.4.0 are listed in `CHANGELOG.md`.

## 0.4.0

- `level`: the map as the game draws it, in its textures. The world (`world.vwrld_c`) is exported by Source2Viewer
  with its materials (as .gltf: the world is larger than a .glb holds), its sky and 3D skybox left out, cut to the
  play area as before, and written as textured parts (ground, structure, water; decals and cut-out foliage kept)
  in scene 0, with the shrines; the collision mesh stays in the file as a second scene, `collision`. Before, the
  level was the untextured collision mesh. `--no-textures` writes the collision mesh alone, as before. Levels made before 0.4.0 count as outdated.
- `level`: props, foliage and signs in the colour the map gives them. The world nodes' tints (`m_vTintColor`: one
  per draw call of a merged mesh, one per scene object), which the glTF export leaves out, are read from the map's
  world nodes and written as the parts' vertex colour, which the material says multiplies its image
  (`extras.tintByVertexColor`, drawn by 3DHeat since its viewer change of 2026-12-23): one image per material
  however many tints. Leaves the game keeps white in their texture and colours per tree were white.
- A tint mask resized to its colour image keeps its weight where its alpha is 0 or low: each channel is
  resized on its own (Pillow weights an RGBA picture's colour by its alpha, which dropped the tint there).
- An extract that writes an empty or broken .glb (or any other empty file) is no longer recorded as
  installed: the map fails with "<file>: empty or broken glTF, not installed", and the status shows such a
  file already in the levels folder as `changed`, so the program offers to extract it again.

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
