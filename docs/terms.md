---
title: Terms and licence
nav_order: 8
---

# Terms and licence

## The game's files and demos

3DHeat Deadlock is not affiliated with or endorsed by Valve. Deadlock and related names and trademarks
belong to their owners. This tool ships nothing of the game: it reads the files of the copy **you**
installed, on your machine, through Source2Viewer, outside the game. It changes nothing in the game. The
demos it reads are files on your machine - replays you downloaded in the game, or ones someone sent you.
The levels and tables it writes stay on your machine, for you to view in the 3DHeat viewer. It talks to no
server except GitHub, for its own release check.

## Source2Viewer

Reading Source 2's compiled map files is done by Source2Viewer's command line (ValveResourceFormat, MIT
licence, [github.com/ValveResourceFormat/ValveResourceFormat](https://github.com/ValveResourceFormat/ValveResourceFormat)).
It is not part of this tool and not bundled with it: you download it yourself, and this tool only runs it.

## gem-dota

Demos are read with [gem-dota](https://github.com/whanyu1212/gem-dota) (MIT), a Source 2 demo reader
written for Dota 2, used as a library; `source2.py` sets the few things that differ for Deadlock. The game's
message definitions (`citadel_schema.py`) are generated from the protobuf definitions SteamDatabase
publishes.

## This tool

MIT licence ([`LICENSE`](https://github.com/Holdi601/3DHeat-Ext-Deadlock/blob/main/LICENSE)). Everything it
uses: [`LICENSES.md`](https://github.com/Holdi601/3DHeat-Ext-Deadlock/blob/main/LICENSES.md).
