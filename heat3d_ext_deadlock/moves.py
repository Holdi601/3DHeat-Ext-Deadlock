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
#: What every hero does through a shared ability the demo records as a cast (a jump, a dash, a melee): the slot it is
#: bound to -> the game's animations for it, the first the hero has. Played as `cast:<the ability's id>`.
BY_SLOT: dict[str, tuple[str, ...]] = {
    "ESlot_Weapon_Melee": ("melee_quick_1", "melee_start"),
    "ESlot_Ability_Jump": ("jump_ground", "jump_start"),
    "ESlot_Ability_Mantle": ("mantle_64", "mantle_96", "mantle_32"),
    "ESlot_Ability_Slide": ("slide_loop",),
    "ESlot_Ability_ZipLine": ("zipline_attached_start", "zipline_attached_loop"),
    "ESlot_Ability_ZipLineBoost": ("zipline_attached_boosted_loop", "zipline_boosted_loop"),
    "ESlot_Ability_ClimbRope": ("rope_climb_up", "rope_climb_idle"),
}
#: The innate slots hold different abilities over time: these by the ability's own id.
BY_ABILITY: dict[str, tuple[str, ...]] = {
    "citadel_ability_dash": ("dash_ground",),
    "citadel_ability_melee_parry": ("parry",),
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
    named exactly as the action the scripts name for the ability, else (a jump, a dash, a melee) the slot's own."""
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
        if f"cast:{aid}" not in out:
            hit = next((n for n in BY_ABILITY.get(aid, BY_SLOT.get(a.get("slot", ""), ())) if n in have), None)
            if hit:
                out[f"cast:{aid}"] = (have[hit], False)
    return out
