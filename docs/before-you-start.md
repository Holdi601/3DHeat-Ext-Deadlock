---
title: Before you start
nav_order: 1.5
---

# Before you start

New to the command line? This page takes you from nothing to a first run. It takes about fifteen minutes,
once. With the [standalone program](index.md#the-standalone-program-no-python-needed) you skip steps 1, 2
and 4: unpack it, put Source2Viewer's CLI beside it (step 3), and start it.

## 1. Install Python

This tool needs **Python 3.10 or later**.

- **Windows:** download Python from [python.org/downloads](https://www.python.org/downloads/) and run the
  installer. On its first screen, tick **Add python.exe to PATH**, then click **Install Now**.
- **macOS and Linux:** Python 3 is often there already. Where these pages say `python`, type `python3`.

## 2. Install this tool

Open a terminal (step 4) and type:

```bash
python -m pip install https://github.com/Holdi601/3DHeat-Ext-Deadlock/archive/refs/tags/v0.3.0.zip
```

It also installs gem-dota, the Source 2 demo reader the tool reads demos through. No Git is needed.

## 3. Get Source2Viewer's command line (for the maps)

Source2Viewer (ValveResourceFormat, MIT licence) reads Deadlock's packed map files. Open its
[releases page](https://github.com/ValveResourceFormat/ValveResourceFormat/releases), download the **CLI**
build for your system and unzip `Source2Viewer-CLI.exe` (on macOS and Linux `Source2Viewer-CLI`) into the
folder you run the commands in. [Finding things: list](list.md) says where else it looks. Only the maps
need it: for demos alone, skip this step.

## 4. Open a terminal

A terminal is a window where you type commands.

- **Windows:** open the folder in Explorer, click into the address bar, type `cmd` and press Enter.
- **macOS:** Terminal (in Applications > Utilities), then `cd` into the folder.
- **Linux:** your terminal, then `cd` into the folder.

## 5. A first run

```bash
heat3d-deadlock list
```

You should see `Deadlock at ...` with its build, a line per map, the replays folder and
`Source2Viewer CLI at ...`. Then [build a level](level.md) and [convert a demo](convert.md).
