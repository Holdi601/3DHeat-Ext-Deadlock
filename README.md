# 3DHeat Deadlock: Deadlock's map and demos for 3DHeat

**What is it?** This tool reads Deadlock from your own install and writes two
things the [3DHeat](https://github.com/Holdi601/3DHeat) viewer opens:

- the maps (`dl_midtown`, where every match is played, and `dl_hideout`) as
  3D levels: streets, buildings, walls, props and the Shrines, with a layout
  file naming every Walker, Base Guardian, Shrine, Patron, base sentry, the
  Mid-Boss pit, the shops and the spawns;
- demos (`.dem`, the game's replay downloads) as tables: every hero's track,
  who played it, and what happened where - kills, deaths, objectives,
  abilities, shots, souls, item buys, pings.

**Why would I use it?** To see a Deadlock match - yours or any you have the
demo of - as a heatmap and a replay on the map in 3DHeat: where a hero spent
the game, where fights happened, which lanes were pushed.

**Example:**

```bash
heat3d-deadlock level -o levels/deadlock/dl_midtown.glb
heat3d-deadlock layouts -o levels/deadlock
heat3d-deadlock convert 123456789.dem -o tables
```

Each game reader is its own small project with its own licence file, releases
and issue tracker, so it can be installed, updated and maintained on its own,
without affecting the viewer or the other tools. The levels and tables it
writes stay on your machine; this repository holds no game file, no level, no
demo and no table made from one.

Documentation, a page per command: **[holdi601.github.io/3DHeat-Ext-Deadlock](https://holdi601.github.io/3DHeat-Ext-Deadlock/)**.

## The standalone program (no Python needed)

Each [release](https://github.com/Holdi601/3DHeat-Ext-Deadlock/releases/latest)
has a ready-to-run program for Windows (`heat3d-deadlock-<version>-windows-x64.zip`),
Linux (`...-linux-x64.tar.gz`, also for Steam Deck) and macOS
(`...-macos-arm64.tar.gz`), with a `SHA256SUMS` file to check the download.
Unpack it anywhere and start `heat3d-deadlock`: a window finds Deadlock, shows
its maps (new ones after a game update marked), exports the ones you pick into
3DHeat's levels folder and converts demos. Unzip Source2Viewer's CLI next to it
for the maps. The 3DHeat app's Extractors panel installs, updates and starts it
for you. The same program runs every command below, and for scripts
`status`, `extract`, `convert`, `info` and `--check`
([The program](https://holdi601.github.io/3DHeat-Ext-Deadlock/program.html)).

## Quick start with Python

You need: Windows, Linux or macOS, [Python](https://www.python.org/downloads/) 3.10 or
later, Deadlock installed through Steam, and for the level
[Source2Viewer's command line build](https://github.com/ValveResourceFormat/ValveResourceFormat/releases)
(`Source2Viewer-CLI`), which reads the game's map files.

1. Install the tool (it also installs gem-dota, the Source 2 demo reader it
   reads demos through):

   ```bash
   python -m pip install https://github.com/Holdi601/3DHeat-Ext-Deadlock/archive/refs/tags/v0.3.0.zip
   ```

2. See what it finds:

   ```bash
   heat3d-deadlock list
   ```

   It prints the install, its build, the maps and the replays folder.
   Deadlock outside your Steam libraries: add `--game "<...>\Deadlock"`.
3. The map as a level and its layout, into the viewer's levels folder
   (`<levels>\deadlock\`, where the viewer finds them by the table's map name):

   ```bash
   heat3d-deadlock level -o "<levels>\deadlock\dl_midtown.glb"
   heat3d-deadlock layouts -o "<levels>\deadlock"
   ```

   The level takes a minute or two and about 250 MB.
4. Demos: in Deadlock, open a match in your match history and download its
   replay; it lands in `...\Deadlock\game\citadel\replays\`. Then

   ```bash
   heat3d-deadlock convert -o tables              # every demo in the replays folder
   heat3d-deadlock convert 123456789.dem -o tables # one demo
   ```

   A 25-minute match takes about ten minutes; with
   `--no-sidecars` (no packets, entities and strings side tables) about four.
5. Open `tables\<match>.parquet` in the viewer (**Source -> Files...**, or drop
   it on the Source panel). The level under it loads by itself when it is in
   the levels folder.

When a new release is out, the tool says so when it starts and offers to
update itself (`python -m heat3d_ext_deadlock.update` does the same).

## Commands

| Command | Does |
|---|---|
| `list [--game FOLDER]` | where Deadlock and Source2Viewer's CLI are, the maps and the replays saved |
| `level [MAP] -o FILE.glb` | the map as a level: ground, walls, props, glass, foliage and the Shrines |
| `layouts [MAP] -o FILE-or-FOLDER` | objectives and spawns of both teams as `<map>.layouts.json` |
| `convert [DEMO or FOLDER ...] -o OUT` | each demo as tables in `OUT`; without a demo, every one in the replays folder |
| `models [-o FOLDER]` | heroes and troopers with their animations as a local model pack ([details](docs/models.md)) |
| `catalog [-o FILE.json]` | heroes, abilities and items with their names, ranges, radii and times ([details](docs/catalog.md)) |

| Option | Does |
|---|---|
| `--game FOLDER` | the Deadlock folder or its `game/citadel`, when it is in no Steam library |
| `--source2viewer FILE` | Source2Viewer-CLI's path (else `HEAT3D_SOURCE2VIEWER`, `PATH`, the current folder) |
| `--detail N` (`level`) | merge the walls' and props' points within N game units (default 0: every triangle kept) |
| `--hz N` (`convert`) | hero samples a second (default 8: every eighth tick) |
| `--no-sidecars` (`convert`) | skip the packets, entities and strings side tables |
| `--only NAME ...` (`models`) | just the heroes or troopers whose id or name holds these |
| `--fps N` (`models`) | keys per second of the animation clips (default 15) |

Exit status: 0 done; 1 something failed; 2 nothing to read - no install, no
such map, no Source2Viewer CLI, no demo, a file that is not a Source 2 demo,
or the tool's dependencies not installed. The message says which.

## What comes out

**The level** (`dl_midtown.glb`, `dl_hideout.glb`): the map's collision geometry - what heroes
walk on and bump into - in game units, drawn in the viewer's frame (X, Z up,
-Y), split into parts by surface: `ground:*` (faces turned up) and
`structure:*` (walls) for the world, props, foliage, glass and the Shrines.
Invisible walls and the sky are left out, and on `dl_midtown` the skybox
scenery outside the play area. No textures: the other Source 2
map tools of 3DHeat draw shapes too. The `.layouts.json` beside it names the
objectives and spawns, by team and lane.

**The tables**, per demo, named by its match id:

- `<match>.parquet`: every hero 8 times a second (`position` rows: place,
  facing, health, level, souls, kills, deaths, assists, last hits, denies,
  damage) and every event where it happened: `death` (with the killer's hero
  in `other`), `kill`, `assist`, `respawn`, `objective_kill` (Guardian,
  Walker, Base Guardian, Shrine, Patron, base sentry, Mid-Boss),
  `patron_phase`, `mid_boss_spawn`, `ability` (each cast: the ability's game
  name in `text`, what it is in `other`), `shot` (each bullet, with its
  direction: tracers), `damage` / `damaged` between heroes, `souls`,
  `item_buy`, `item_sell`, `upgrade`, `chat`, `ping`, `map_line`. Columns:
  `match`, `map`, `time` (the game clock, seconds), `tick`, `event`, `slot`,
  `player`, `figure`, `hero`, `team` (Amber or Sapphire), `life`, `x`, `y`,
  `z`, `health`, `maxHealth`, `level`, `other`, `value`, `text`, `dirX..Z`,
  the hero's numbers, and `crouch`, `airborne`, `zipline` (1 while so).
- `<match>.effects.parquet`: every buff, debuff and shield, one row each -
  on whom, from which ability or item, by whom, from when to when. The ones
  on heroes that others caused, or that run out, are also `modifier` and
  `modifier_end` rows in the table.
- `<match>.units.parquet`: every other unit once a second - troopers,
  neutrals, the objectives (with the lane Guardians, which only demos have),
  summons.
- `<match>.match.json`: the match - teams, winner, every player's line
  (name, hero, lane, souls, kills, deaths, assists, damage), deaths and
  objectives, and a self-check: the deaths and kills counted from the stream
  against the game's own scoreboard, and where every kind of thing the demo
  holds went.
- `<match>.packets.parquet`, `.entities.parquet`, `.strings.parquet`:
  everything else the demo holds, kept whole (every network message with what
  its protobuf says, every entity property change, every string table entry).

Positions are Deadlock's world units (an inch): x, y level, z up; a demo's
heroes stand on the level the `level` command writes - checked with
`tools/check_alignment.py <level.glb> <match.parquet>`, which looks straight
down from each sampled hero for the level's ground.

**The model pack** (`models`, in `$HEAT3D_LEVELS/model-packs/deadlock`): each hero and lane trooper as
`<id>.glb` in the game's materials with its skeleton, its animations (idle, run, crouch, attack, reload,
melee, slide, zipline, climb, death and the abilities' casts the game has files for) in `<id>.clips.glb`,
a portrait and the abilities' pictures; `model-pack.json` lists them. It stays on your machine.

## Completeness

What the converter reads from a demo, and what it does not:

| Thing | Read | How |
|---|---|---|
| Heroes' places, facing, health, level | yes | the hero entities, 8 times a second |
| Players' names, heroes, teams, lanes, scoreboard | yes | the player controllers |
| Deaths and respawns | yes | the heroes' life state |
| Kills and assists | yes | the game's kill message where the demo has one, else the hero damage in the 15 s before |
| Objectives (Guardians to Patron, Shrines, Mid-Boss) | yes | the objective entities falling; the game's boss kill message for the killer |
| Abilities and active items | yes | the ability entities' cast times; begin, going off, breaking off and channel |
| Where and at whom an ability went | where known | recorded for a few, else the first hit or object that followed |
| What abilities put into the world | yes | the projectile, area and object entities, by the ability that made them |
| Stuns, slows and other states | yes, when proven | the heroes' state bits, checked against the demo itself |
| Shots | yes | the game's bullet messages |
| Souls, items, upgrades, chat, pings, map lines | yes | the game's own messages |
| Other units | yes | once a second |
| Everything else | kept whole | the sidecars |

Deadlock's demos are read with [gem-dota](https://github.com/whanyu1212/gem-dota)
(MIT), a Source 2 demo reader written for Dota 2; `source2.py` sets the few
things that differ for Deadlock. The game's own message definitions
(`citadel_schema.py`) are generated from the published protobuf definitions
by `tools/gen_citadel_schema.py`.

## Install from a checkout

```bash
git clone https://github.com/Holdi601/3DHeat-Ext-Deadlock
cd 3DHeat-Ext-Deadlock
python -m pip install -e .[test]
python -m pytest
```

The tests run on made-up data only: no game file and no demo is part of this
repository.

## Terms

3DHeat Deadlock is not affiliated with or endorsed by Valve. Deadlock and
related names and trademarks belong to their owners. The tool reads files on
your machine - the game's installed files and demo files - and talks to no
server except GitHub, for its own release check.

## Licence

MIT ([`LICENSE`](LICENSE)). Third-party software it uses: [`LICENSES.md`](LICENSES.md).
