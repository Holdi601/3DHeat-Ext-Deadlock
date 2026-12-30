---
title: "Converting demos: convert"
nav_order: 5
---

# Converting demos: `convert`

```bash
heat3d-deadlock convert [<demo.dem> or <folder> ...] -o <folder> [--game FOLDER] [--hz N] [--no-sidecars]
```

reads each demo and writes it as 3DHeat tables into the `-o` folder, named by the match id. Without a demo
it converts every `.dem` in Deadlock's replays folder ([list](list.md) shows which); a folder given converts
each `.dem` in it. Code:
[`heat3d_ext_deadlock/replay.py`](https://github.com/Holdi601/3DHeat-Ext-Deadlock/blob/main/heat3d_ext_deadlock/replay.py).

| Option | Does |
|---|---|
| `<demo.dem>` or `<folder>` | what to convert; several may be given (default: Deadlock's replays folder) |
| `-o`, `--out FOLDER` | where the tables go (required); made when missing |
| `--game FOLDER` | the `Deadlock` folder, when no demo is given and Deadlock is in no Steam library |
| `--hz N` | hero samples a second (default 8: every eighth of the demo's 64 ticks) |
| `--no-sidecars` | skip the packets, entities and strings side tables (the table and match document only) |

For each demo it prints the two main files it wrote:

```text
tables\123456789.parquet
tables\123456789.match.json
```

A 25-minute match takes about ten minutes; with `--no-sidecars` about four. Getting a demo: in Deadlock,
open a match in your match history and click **Download Replay**; it lands in
`<Deadlock>\game\citadel\replays\`, where `convert` finds it by itself.

## What comes out

| File | Holds |
|---|---|
| `<match>.parquet` | the table to open: every hero 8 times a second (`position` rows) and every event where it happened |
| `<match>.effects.parquet` | every buff, debuff and shield on a hero or unit, one row each: `time`, `end`, `player` or `unit` it is on, `from` (the ability or item, by the game's name), `byPlayer`, `length` in seconds, `stacks`, `renewed`; an effect the demo gives no ability for has only its number (`effectId`) |
| `<match>.units.parquet` | every other unit once a second: troopers, neutrals, the objectives (the lane Guardians too, which only demos have), summons |
| `<match>.match.json` | the match: teams, winner, every player's line (name, hero, lane, souls, kills, deaths, assists, damage), deaths and objectives, and a self-check |
| `<match>.packets.parquet`, `.entities.parquet`, `.strings.parquet` | everything else the demo holds, kept whole: every network message with what its protobuf says, every entity property change, every string table entry |

**Columns** of `<match>.parquet`: `match`, `map`, `time` (the game clock, seconds; negative before the
start, standing while paused), `tick`, `event`, `slot`, `player`, `figure` (the hero's 3DHeat figure),
`hero`, `team` (Amber or Sapphire), `life`, `x`, `y`, `z`, `health`, `maxHealth`, `level`, `other`,
`value`, `text`, `dirX..Z`, the hero's numbers (souls, kills, deaths, assists, last hits, denies,
damage), and how the hero moves: `crouch` (1 while ducked or sliding), `airborne` (1 with no ground
under the feet), `zipline` (1 while riding one, which is not `airborne`). 3DHeat's figures crouch and
jump by them ([the columns every game shares](https://github.com/Holdi601/3DHeat/blob/main/docs/stances.md)). The [command reference](cli-reference.md#output) lists them from the code.

**Events:**

| `event` | Where | Says |
|---|---|---|
| `position` | the hero | place, facing, health, level, souls, score |
| `death` | the hero that fell | the killer's hero in `other` |
| `kill`, `assist` | the killer, each assisting enemy | the victim in `other` |
| `respawn` | where the hero comes back | |
| `vanish`, `reappear` | a hero gone for less than six seconds (carried, teleporting) | no death |
| `objective_kill` | where the objective stood | Guardian, Walker, Base Guardian, Shrine, Patron, base sentry, Mid-Boss; credited to the last hero that damaged it |
| `patron_phase`, `mid_boss_spawn`, `rejuvenator` | | the Patron's phases, the Mid-Boss, a team's Rejuvenator |
| `cast_start` | the caster | he begins to cast the ability in `text`; only abilities with a cast time have one |
| `ability` | the caster | it goes off: the ability's game name in `text`, what it is in `other` (`ability`, `item`, `movement`, `weapon`), its level (1 to 4) in `value`, his look in `dirX..Z` |
| `cast_stop` | the caster | a cast that ended without going off |
| `channel_end` | the caster | a channelled ability ends, after `value` seconds; its `ability` row is where the channel begins |
| `attack` | the hero | a melee swing, hit or not; `light` or `heavy` in `other` |
| `status`, `status_end` | the hero | what is on him, in `text`: `stunned`, `slowed`, `rooted`, `silenced`, `disarmed`, `invisible`, `shielded`, ... |
| `transform`, `transform_end` | the hero | he takes another form |
| `ability_object`, `ability_object_end` | the object, as a row of its caster | something an ability put into the world (a projectile, an area, a wall, a turret): its number in `value`, its ability in `text`; one row whenever it moves |
| `shot` | the muzzle | the bullet's direction in `dirX..Z`: tracers |
| `damage`, `damaged` | attacker, victim | between heroes |
| `souls`, `item_buy`, `item_sell`, `upgrade`, `chat`, `ping`, `map_line` | the player | the game's own messages |

**Where and at whom.** `toX`, `toY`, `toZ` are the point an ability was aimed at and `target` the hero it was meant for.
`toFrom` and `targetFrom` say how that is known: `recorded` by the demo with the ability, or `paired`, the first
object or hit of that ability within three seconds of the cast. Most abilities record neither, so most are paired; a cast
that hit nothing has none.

**Casts checked.** For a hero's own four abilities the game also sends a message when one is used.
`selfCheck.casts` in the match document says how many of these messages have their `ability` row in the same tick.

**Status.** A demo sends a hero's states as bits, and the game may renumber them with any update. The converter
takes the numbers of your installed build (else those of the last build known to it) and compares them with what the
demo says in other ways: riding a zip line, sliding, being in the shop. When these do not agree it writes no `status`
rows and says so; `selfCheck.states` in the match document has the figures.

Positions are Deadlock's world units (an inch): x, y level, z up. A demo's heroes stand on the level
[`level`](level.md) writes.

## How kills are known

A death is the moment a hero's life state leaves "alive". The killer is the game's kill message where the
demo has one; Deadlock sends few of them, so otherwise it is the last enemy hero that damaged the victim in
the 15 seconds before, and every other enemy hero that damaged it in that time gets an `assist`. The match
document's `selfCheck.crossCheck` counts the deaths and kills found against the game's own scoreboard. On
the match it was checked on, 12 of 12 deaths and 12 of 12 kills matched.

## The self-check

`selfCheck` in `<match>.match.json` says where every kind of thing the demo holds went (`completeness`:
read, kept whole, or lost - 0 lost on the demos checked) and the scoreboard cross-check. A demo that stops
reading part way says so (`incomplete`: the reason and the tick); the tables up to there are still written.

## Exit status

0 every demo converted; 1 one failed (the others are still converted) or a file was no demo; 2 nothing to
read - no demo found, no Source 2 demo, or the tool's dependencies not installed. The message says which.
