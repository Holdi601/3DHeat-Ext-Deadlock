"""
Which of the game's animation files belongs to what a hero does. Deadlock keeps each animation in a file of its own
(`<hero>/clips/<name>.vnmclip_c`), named alike for nearly all heroes; the names here are the game's. A hero without a
file for something gets no clip for it: nothing stands in.
"""

from __future__ import annotations

import re

#: Clip name in the pack -> the game's animation names, the first the hero has; and whether it loops.
STATES: dict[str, tuple[tuple[str, ...], bool]] = {
    "idle": (("weapon_stand_idle", "out_of_combat_stand_idle"), True),
    "run": (("weapon_run_n", "out_of_combat_run_n"), True),
    "crouch": (("weapon_crouch_idle",), True),
    "crouchRun": (("weapon_crouch_run_n",), True),
    "attack": (("shoot_idle",), False),
    "reload": (("reload_idle",), False),
    "melee": (("melee_quick_1",), False),
    "slide": (("slide_loop",), True),
    "zipline": (("zipline_attached_loop",), True),
    "climb": (("rope_climb_idle",), True),
    "death": (("death_idle_01", "death_idle_02", "death", "death_run_01", "death_in_air"), False),
}
CLIP = re.compile(r"^(?P<folder>.+)/clips/(?P<name>[^/+]+)\.vnmclip_c$")


def files(entries) -> dict[str, dict[str, str]]:
    """Model folder -> animation name -> its file, from a package's file names. The `+non_additive` twins the game
    derives from a file are left out."""
    out: dict[str, dict[str, str]] = {}
    for path in entries:
        m = CLIP.match(path)
        if m:
            out.setdefault(m["folder"], {})[m["name"]] = path
    return out


def plan(have: dict[str, str], abilities: dict[str, dict]) -> dict[str, tuple[str, bool]]:
    """Clip name -> (the game's file, loops) for one hero: his states, and `cast:`/`channel:<ability>` where a file is
    named exactly as the action the scripts name for the ability."""
    out = {}
    for name, (wanted, loop) in STATES.items():
        hit = next((n for n in wanted if n in have), None)
        if hit:
            out[name] = (have[hit], loop)
    for aid, a in abilities.items():
        for what in ("cast", "channel"):
            hit = have.get(a.get("actions", {}).get(what, ""))
            if hit:
                out[f"{what}:{aid}"] = (hit, what == "channel")
    return out
