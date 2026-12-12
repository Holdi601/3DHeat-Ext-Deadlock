"""
Deadlock's heroes by the id a demo gives them (`m_nHeroID`): the game's own
code name and the name players know. The table is what the game's files say
(build 6899); a hero added later is named from the install's own name list
when the game is installed (`names_from_install`), else `Hero <id>`.

`playable` marks the heroes in the normal hero pool at that build; the rest
are in development or retired, and appear only in old or private matches.
"""

from __future__ import annotations

import re
from pathlib import Path

#: id -> (code name, name, playable)
HEROES: dict[int, tuple[str, str, bool]] = {
    1: ('hero_inferno', 'Infernus', True),
    2: ('hero_gigawatt', 'Seven', True),
    3: ('hero_hornet', 'Vindicta', True),
    4: ('hero_ghost', 'Lady Geist', True),
    6: ('hero_atlas', 'Abrams', True),
    7: ('hero_wraith', 'Wraith', True),
    8: ('hero_forge', 'McGinnis', True),
    10: ('hero_chrono', 'Paradox', True),
    11: ('hero_dynamo', 'Dynamo', True),
    12: ('hero_kelvin', 'Kelvin', True),
    13: ('hero_haze', 'Haze', True),
    14: ('hero_astro', 'Holliday', True),
    15: ('hero_bebop', 'Bebop', True),
    16: ('hero_nano', 'Calico', True),
    17: ('hero_orion', 'Grey Talon', True),
    18: ('hero_krill', 'Mo & Krill', True),
    19: ('hero_shiv', 'Shiv', True),
    20: ('hero_tengu', 'Ivy', True),
    21: ('hero_kali', 'Kali', False),
    25: ('hero_warden', 'Warden', True),
    27: ('hero_yamato', 'Yamato', True),
    31: ('hero_lash', 'Lash', True),
    35: ('hero_viscous', 'Viscous', True),
    38: ('hero_gunslinger', 'Gunslinger', False),
    39: ('hero_yakuza', 'The Boss', False),
    48: ('hero_wrecker', 'Wrecker', False),
    49: ('hero_rutger', 'Rutger', False),
    50: ('hero_synth', 'Pocket', True),
    51: ('hero_thumper', 'Thumper', False),
    52: ('hero_mirage', 'Mirage', True),
    53: ('hero_slork', 'Fathom', False),
    54: ('hero_cadence', 'Cadence', False),
    56: ('hero_bomber', 'Bomber', False),
    57: ('hero_shieldguy', 'Shield Guy', False),
    58: ('hero_viper', 'Vyper', True),
    59: ('hero_vandal', 'Vandal', False),
    60: ('hero_magician', 'Sinclair', True),
    61: ('hero_trapper', 'Trapper', False),
    62: ('hero_operative', 'Raven', False),
    63: ('hero_vampirebat', 'Mina', True),
    64: ('hero_drifter', 'Drifter', True),
    65: ('hero_priest', 'Venator', True),
    66: ('hero_frank', 'Victor', True),
    67: ('hero_bookworm', 'Paige', True),
    68: ('hero_boho', 'Boho', False),
    69: ('hero_doorman', 'The Doorman', True),
    70: ('hero_skyrunner', 'Skyrunner', False),
    71: ('hero_swan', 'Swan', False),
    72: ('hero_punkgoat', 'Billy', True),
    73: ('hero_druid', 'Druid', False),
    74: ('hero_graf', 'Graf', False),
    75: ('hero_fortuna', 'Fortuna', False),
    76: ('hero_necro', 'Graves', True),
    77: ('hero_fencer', 'Apollo', True),
    78: ('hero_deadpack', 'Deadman Danny', True),
    79: ('hero_familiar', 'Rem', True),
    80: ('hero_werewolf', 'Silver', True),
    81: ('hero_unicorn', 'Celeste', True),
    82: ('hero_opera', 'Opera', False),
    84: ('hero_ratking', 'Rat King', True),
    85: ('hero_chessmaster', 'Solomon', True),
    86: ('hero_artist', 'Violet', False),
    87: ('hero_nurse', 'Nurse Harrow', True),
    88: ('hero_baba', 'Baba', False),
}

#: Where the install keeps the heroes' names, under `game/citadel`.
NAMES_FILE = Path("resource/localization/citadel_gc_hero_names/citadel_gc_hero_names_english.txt")


def slug(name: str) -> str:
    """A hero's name as a figure name part: `Mo & Krill` -> `mo-krill`, `The Doorman` -> `the-doorman`."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def hero_name(hero_id: int | None, names: dict[str, str] | None = None) -> str:
    """The name players know a hero by; `Hero <id>` for one the table does not have."""
    if hero_id is None or hero_id <= 0:
        return ""
    row = HEROES.get(int(hero_id))
    if row is None:
        return f"Hero {hero_id}"
    if names and row[0] in names:
        return names[row[0]]
    return row[1]


def hero_code(hero_id: int | None) -> str:
    row = HEROES.get(int(hero_id)) if hero_id else None
    return row[0] if row else ""


def figure_name(hero_id: int | None) -> str:
    """The viewer's figure for a hero: `deadlock-<slug of its name>`; '' for none."""
    name = hero_name(hero_id)
    return f"deadlock-{slug(name)}" if name and not name.startswith("Hero ") else ""


def names_from_install(citadel: Path) -> dict[str, str]:
    """Code name -> name, from the install's own English name list; {} when it is not there."""
    try:
        text = (citadel / NAMES_FILE).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return {}
    out: dict[str, str] = {}
    for code, name in re.findall(r'"(hero_[a-z0-9_]+):n"\s+"([^"]+)"', text):
        out.setdefault(code, name)
    return out
