"""
Which of the game's animation files belongs to what a hero does. Deadlock keeps each animation in a file of its own
(`<hero>/clips/<name>.vnmclip_c`), named alike for nearly all heroes; the names here are the game's. A hero without a
file for something gets no clip for it: nothing stands in.
"""

from __future__ import annotations

import re

from . import animgraph

#: Clip name in the pack -> the game's animation names, the first the hero has; and whether it loops.
STATES: dict[str, tuple[tuple[str, ...], bool]] = {
    "idle": (("weapon_stand_idle", "out_of_combat_stand_idle", "primary_idle_no_target", "idle_no_target", "primary_idle", "item_stand_idle"), True),
    "run": (("weapon_run_n", "out_of_combat_run_n", "primary_run_n", "no_target_run_n", "item_run_n"), True),
    "crouch": (("weapon_crouch_idle", "crouch_idle", "idle_crouch_has_target"), True),
    "crouchRun": (("weapon_crouch_run_n",), True),
    "attack": (("shoot_idle", "primary_shoot", "idle_shoot"), False),
    "reload": (("reload_idle", "primary_reload"), False),
    "melee": (("melee_quick_1", "melee_attack_01", "melee_attack", "melee_01"), False),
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
#: A signature ability with no animation of its own: the hero's own casting, as the game plays it for such.
GENERIC_CAST = ("ability_generic_cast", "cast_start")
#: The innate slots hold different abilities over time: these by the ability's own id.
BY_ABILITY: dict[str, tuple[str, ...]] = {
    "citadel_ability_dash": ("dash_ground",),
    "citadel_ability_melee_parry": ("parry",),
}
#: An animation file and the folder it belongs to (its "home": the model folder before `clips/`, `clip/` or
#: `dmx/animation/...`), as the game files them.
CLIP = re.compile(r"^(?P<folder>.+?)/(?:clips?|dmx/animation(?:/[^/]+)*?)/(?P<name>[^/+]+)\.vnmclip_c$")
#: A model's version in its folder's name (`yamato_v2`, `lash_v2`).
VERSION = re.compile(r"_v\d+$")


def files(entries) -> dict[str, dict[str, str]]:
    """Folder -> animation name -> its file, from a package's file names. The `+non_additive` twins the game derives
    from a file are left out; of two files of one name in a folder, the hero's own before one retargeted from another."""
    out: dict[str, dict[str, str]] = {}
    for path in entries:
        m = CLIP.match(path)
        if m:
            have = out.setdefault(m["folder"], {})
            if m["name"] not in have or "retarget" in have[m["name"]]:
                have[m["name"]] = path
    return out


def _stem(name: str) -> str:
    return VERSION.sub("", name.rsplit("/", 1)[-1].lower())


def folder_of(model: str, code: str, folders: dict[str, dict[str, str]]) -> str:
    """The folder of a model's animations: its own, else the one named as the model, its folder or the hero's code
    (`hero_ghost` -> `ghost`) without a version (`yamato_v2`, `yamato`), the one with the most animations; a Sapphire
    trooper takes the Amber one's. "" for none."""
    home = model.lower().rsplit("/", 1)[0]
    stems = {_stem(model.lower().rsplit(".", 1)[0]), _stem(home), _stem(code.lower().removeprefix("hero_"))} - {""}
    stems |= {x.replace("sapphire", "amber") for x in stems}
    near = [f for f in folders if _stem(f) in stems]
    if home in folders:
        near.append(home)
    return max(near, key=lambda f: (len(folders[f]), f == home), default="")


def came_from(name: str, file: str) -> str:
    """How a clip was found by its file's name: the hero's own casting for want of better, or a name that says it."""
    stem = file.rsplit("/", 1)[-1].split(".")[0]
    return "generic" if name.startswith("cast:") and stem.endswith(GENERIC_CAST) else "name"


def from_graph(found: dict[str, tuple[str, bool]], abilities: dict[str, dict], player: animgraph.Player, entries) \
        -> tuple[dict[str, tuple[str, bool]], dict[str, str], dict[str, str]]:
    """`found` (`plan`) with what the hero's own animation graph plays for his signature abilities and a stun instead
    of what file names suggest; also, per clip, the part of the body its layer moves and how it was found: `action`
    (the graph, by the action the scripts name), `name`, or `generic` (the graph plays nothing for the ability: the
    hero's own casting, so that something is seen)."""
    out, masks = dict(found), {}
    came = {name: came_from(name, f) for name, (f, _) in found.items()}

    def put(name: str, p: animgraph.Playing) -> None:
        if p.clip + "_c" in entries:
            out[name], came[name] = (p.clip + "_c", p.loop), "action"
            masks.pop(name, None)
            if p.mask:
                masks[name] = p.mask

    for aid, a in abilities.items():
        if not a.get("slot", "").startswith("ESlot_Signature"):
            continue
        played = animgraph.ability_clips(player, a.get("source") or aid, a.get("actions", {}), a.get("states", []))
        played = {phase: p for phase, p in played.items() if p.clip + "_c" in entries}
        if played:  # the graph knows it: nothing guessed stays beside it
            for phase in ("cast", "channel"):
                out.pop(f"{phase}:{aid}", None)
                came.pop(f"{phase}:{aid}", None)
        for phase, p in played.items():
            put(f"{phase}:{aid}", p)
    down = animgraph.under(player, base_action="knockdown_medium_loop")
    if down:
        put("stun", down[-1])
    return out, masks, came


def plan(have: dict[str, str], abilities: dict[str, dict]) -> dict[str, tuple[str, bool]]:
    """Clip name -> (the game's file, loops) for one hero: his states, and `cast:`/`channel:<ability>` where a file is
    named exactly as the action the scripts name for the ability, else (a jump, a dash, a melee) the slot's own."""
    out = {}
    # A hero's own animations may carry his name before the common one (`vampirebat_melee_quick_1`).
    named = {n.split("_", 1)[1]: f for n, f in sorted(have.items()) if "_" in n}
    have = {**named, **have}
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
            # A file named as the ability; a shared move's own; a signature ability's: the hero's own casting.
            own = (aid,) + BY_ABILITY.get(aid, BY_SLOT.get(a.get("slot", ""), ()))
            if a.get("slot", "").startswith("ESlot_Signature"):
                own += GENERIC_CAST
            hit = next((n for n in own if n in have), None)
            if hit:
                out[f"cast:{aid}"] = (have[hit], False)
    return out
