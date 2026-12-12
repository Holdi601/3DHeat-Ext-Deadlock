---
title: Maintaining
nav_order: 3
---

# Maintaining

## When a game update adds messages

Deadlock's own network messages are read from `heat3d_ext_deadlock/citadel_schema.py`,
a table of message fields generated from the protobuf definitions
SteamDatabase publishes (`GameTracking-Deadlock`, folder `Protobufs`):

```bash
python tools/gen_citadel_schema.py <folder with citadel_usermessages.proto and citadel_gameevents.proto>
```

Fields are only ever added, so older demos keep reading. A message the table
does not know is still kept whole in `<match>.packets.parquet` and counted
`raw` in the match document's self-check.

## When a game update changes the entity fields

`source2.py` sets what differs from Dota 2 in gem-dota's field decoding (hero
ids unsigned, 64-bit varints for the game's own types, lone `char` numbers,
lists of vectors). A demo that stops reading part way says so in its match
document (`incomplete`: the reason and the tick); the tables up to there are
still written.

## Checking a demo against its level

```bash
python tools/check_alignment.py dl_midtown.glb <match>.parquet
```

Looks straight down from 20,000 sampled hero positions for the level's
surfaces. A correct conversion has about three quarters of the heroes within
48 units above a surface (the rest jumping, dashing, on zip lines) and almost
none below everything; a wrong cell origin or axis puts nearly all of them off
the map or under it, and the script exits 1.

## Tests

```bash
python -m pip install -e .[test]
python -m pytest
```

Made-up data only; no game file and no demo is part of this repository.
