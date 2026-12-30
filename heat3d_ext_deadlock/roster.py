"""
Who and what a Deadlock match shows, as the game's own scripts say it (`heroes.vdata`, `npc_units.vdata`,
`abilities.vdata`, read as KeyValues3): each hero's and trooper's model, the hero's four abilities and weapon, the
names of the actions the game plays for them, and the abilities' pictures. Units are named as `replay.py` names their
figures.
"""

from __future__ import annotations

import re

from . import heroes

#: A hero's own abilities and gun; the slots every hero shares (jump, slide, zip line) are left out.
SLOTS = ("ESlot_Weapon_Primary", "ESlot_Weapon_Secondary", "ESlot_Weapon_Melee", "ESlot_Signature_1", "ESlot_Signature_2",
         "ESlot_Signature_3", "ESlot_Signature_4", "ESlot_Ability_Jump", "ESlot_Ability_Mantle", "ESlot_Ability_Slide",
         "ESlot_Ability_ZipLine", "ESlot_Ability_ZipLineBoost", "ESlot_Ability_ClimbRope", "ESlot_Ability_Innate_1",
         "ESlot_Ability_Innate_2", "ESlot_Ability_Innate_3")
#: Script key -> what the action is.
ACTIONS = {"m_strAG2CastingAction": "cast", "m_strAG2ChannelingAction": "channel", "m_strAG2CastCompletedAction": "done"}
TROOPER = re.compile(r"^trooper_(normal|medic|melee)$")


def text(entry: dict, key: str) -> str:
    v = entry.get(key)
    return v if isinstance(v, str) else ""


def picture(entry: dict) -> str:
    """The ability's picture inside the game's `panorama/images`, without its ending; "" for none."""
    m = re.match(r"^file://\{images\}/(.+)\.\w+$", text(entry, "m_strAbilityImage"))
    return m.group(1).lower() if m else ""


def states(entry) -> list[str]:
    """What the ability's modifiers tell the animation graph the hero is in while they are on him (`hero_state`)."""
    out = []
    if isinstance(entry, dict):
        told = entry.get("m_AG2HeroState")
        if isinstance(told, dict) and text(told, "m_strParamName"):
            out.append(told["m_strParamName"])
        for v in entry.values():
            out += states(v)
    elif isinstance(entry, list):
        for v in entry:
            out += states(v)
    return list(dict.fromkeys(out))


def cast_point(entry: dict) -> float | None:
    """Seconds from the beginning of the cast until the ability goes off, as the scripts say it."""
    delay = (entry.get("m_mapAbilityProperties") or {}).get("AbilityCastDelay")
    try:
        v = float(delay["m_strValue"]) if isinstance(delay, dict) else 0.0
    except (KeyError, TypeError, ValueError):
        return None
    return v if v > 0 else None


def abilities(hero: dict, shared: dict) -> dict[str, dict]:
    """The hero's own abilities and gun by id: slot, the names of the actions the game plays, picture."""
    out = {}
    bound = hero.get("m_mapBoundAbilities")
    for slot in SLOTS:
        aid = bound.get(slot) if isinstance(bound, dict) else None
        entry = shared.get(aid) if isinstance(aid, str) else None
        if isinstance(entry, dict):
            out[aid] = {"slot": slot, "icon": picture(entry), "source": text(entry, "m_strAG2SourceName") or aid,
                        "states": states(entry), "castPoint": cast_point(entry),
                        "actions": {what: text(entry, key) for key, what in ACTIONS.items() if text(entry, key)}}
    return out


def collect(hero_file: dict, unit_file: dict, ability_file: dict) -> list[dict]:
    """Every hero of the table with a model, and the lane troopers of both teams."""
    out, seen = [], set()
    for hero_id, (code, name, _playable) in heroes.HEROES.items():
        entry = hero_file.get(code)
        model = text(entry, "m_strModelName") if isinstance(entry, dict) else ""
        if not model or not heroes.figure_name(hero_id):
            continue
        uid = heroes.figure_name(hero_id)
        if uid in seen:
            continue
        seen.add(uid)
        out.append({"id": uid, "name": name, "kind": "hero", "model": model, "aliases": [code, name],
                    "scale": scale(entry), "abilities": abilities(entry, ability_file)})
    for key, entry in unit_file.items():
        m = TROOPER.match(key)
        if not m or not isinstance(entry, dict):
            continue
        for team, field in (("amber", "m_sAmberModelName"), ("sapphire", "m_sSapphireModelName")):
            model = text(entry, field) or text(entry, "m_sModelName")
            if model:
                out.append({"id": f"deadlock-trooper-{m.group(1)}-{team}", "name": f"Trooper ({m.group(1)}, {team})",
                            "kind": "unit", "model": model, "aliases": [f"{key}_{team}"], "scale": scale(entry),
                            "abilities": {}})
    return out


def scale(entry: dict) -> float:
    try:
        return float(entry.get("m_flModelScale", 1) or 1)
    except (TypeError, ValueError):
        return 1.0
