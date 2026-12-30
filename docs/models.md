---
title: "Heroes and troopers: models"
nav_order: 5.5
---

# Heroes and troopers: `models`

```bash
heat3d-deadlock models [-o <folder>] [--only NAME ...] [--fps N] [--game FOLDER] [--source2viewer EXE]
```

writes a **model pack** for the 3DHeat viewer from your own install: every hero and the lane troopers of both
teams (normal, medic, melee; Amber and Sapphire), so a replay shows who is who and what each one is doing.
Without `-o` it goes to `$HEAT3D_LEVELS/model-packs/deadlock`, where the viewer looks for it. The pack stays
on your machine.

Each figure is `<id>.glb` (`deadlock-<hero>`, `deadlock-trooper-<kind>-<team>`):

- its model in the game's materials, in three levels of detail (the game's own coarser meshes where it has
  them), standing in the first frame of its idle with the weapon in hand;
- its skeleton (the game's bone names, up to four joints a vertex, on every level);
- a `rig` (head, shoulders, hips, hands, feet), a portrait (`portraits/<id>.webp`) and `look.rim` where its
  material adds a rim light.

Its animations are in `<id>.clips.glb`, read from the game's own animation files (each in a file of its
own in Deadlock, named alike for nearly all heroes):

| Clip | The game's animation |
|---|---|
| `idle`, `run` | `weapon_stand_idle`, `weapon_run_n` (else the out-of-combat ones) |
| `crouch`, `crouchRun` | `weapon_crouch_idle`, `weapon_crouch_run_n` |
| `attack`, `reload`, `melee` | `shoot_idle`, `reload_idle`, `melee_quick_1` |
| `slide`, `zipline`, `climb` | `slide_loop`, `zipline_attached_loop`, `rope_climb_idle` |
| `death` | `death_idle_01`, else `death_idle_02`, `death`, `death_run_01`, `death_in_air` |
| `stun` | what the hero's animation graph plays for a knockdown |
| `cast:<ability>` | what his animation graph plays when the ability's casting action begins |
| `channel:<ability>`, `release:<ability>`, `active:<ability>`, `end:<ability>` | the same while it channels, when it goes off, while its effect is on the hero, and after it; only where the graph has an animation of its own |
| `cast:<ability>` of the moves every hero has | jump `jump_ground`, dash `dash_ground`, mantle `mantle_64`, melee `melee_quick_1`, parry `parry`, zip line `zipline_attached_start`, rope `rope_climb_up` |

Deadlock's scripts name an ability's *actions*, not files; which file an action plays is written in the hero's animation
graph, which this command reads. An ability the graph plays nothing for (a quick throw that only moves a finger) has the
hero's ordinary casting instead. `from` at each clip in the index says which it was: `action` (the graph), `name` (a file
name that says it) or `generic`. `eventAt` is the ability's own cast time: the moment in `cast:` it goes off. `layer`
names the bones a clip moves when it does not move all of the body.

The ability ids are the ones the demo tables write in `text`, so a recorded jump or melee plays its clip. A hero without a file for something has no clip for it; nothing stands in. The index says how long each
clip is, whether it loops, how fast a run travels (`speed`, m/s: the game moves the figure, the clip runs on
the spot) and how a death ends (`end`: `lies`, `stands`, `sinks` or `falls`). Every ability, gun and shop item
has its picture as `icons/<name>.webp` (`icons` in the index); one without a picture in the game (a jump, a
dash) shows the plain sign `icons/_sign.webp`, also the entry `_sign`; `iconKinds` marks the shop items (`item`).

`--only infernus seven` makes those alone and keeps the pack's other figures in its index; `--fps` sets the
keys per second of the clips (default 15).

Source2Viewer's CLI reads the models and animations (the same one the `level` command needs). A full run
reads a few hundred models and a few hundred animation files; it takes a while and a few GB of temporary
space, which is removed afterwards.
