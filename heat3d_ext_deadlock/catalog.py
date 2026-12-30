"""
Deadlock's catalogue from your own install: heroes, abilities and shop items with their English names and the numbers
of the game's scripts, in the viewer's catalogue format (`3dheat-catalog`, version 1).

Read from `scripts/heroes.vdata_c` and `scripts/abilities.vdata_c` (written out by Source2Viewer) and the English
names in `resource/localization`. Every length is in the units of the match table. The scripts say lengths in metres
("5.5m"); one metre is `UNITS_PER_METRE` units, an inch per unit: a demo's time wall for "8m" is 314.96 units wide,
its sentry's reach for "30m" 1181.10, its doorman bomb's radius for "5.5m" 216.54. A number without the `m` is in
units already. What the scripts do not say is left out; `keys` names the script's own value behind each number.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from . import figures, heroes, kv, roster
from .install import game_build

FORMAT = "3dheat-catalog"
GAME = "deadlock"
#: Game units in a metre of the scripts.
UNITS_PER_METRE = 1 / 0.0254
#: English names, under the install's `resource/localization`.
NAMES = ("citadel_heroes/citadel_heroes_english.txt", "citadel_gc_mod_names/citadel_gc_mod_names_english.txt",
         "citadel_gc_hero_names/citadel_gc_hero_names_english.txt", "citadel_mods/citadel_mods_english.txt")

#: Our number -> the script's values that say it, the first the ability has.
NUMBERS = {
    "castRange": ("AbilityCastRange",), "castPoint": ("AbilityCastDelay",), "channelTime": ("AbilityChannelTime",),
    "duration": ("AbilityDuration",), "cooldown": ("AbilityCooldown",), "charges": ("AbilityCharges",),
    "chargeRestore": ("AbilityCooldownBetweenCharge",),
    "delay": ("DetonationDelay", "ExplodeDelay", "ArmTime", "ArmingDuration", "PreDetonateDuration"),
}
#: The radius of what an ability does, the plainest name first.
RADII = ("Radius", "ExplosionRadius", "ExplodeRadius", "ImpactRadius", "BlastRadius", "StompRadius", "VacuumRadius",
         "ShockRadius", "CaptureRadius", "HealRadius", "FlameAuraRadius", "AuraRadius", "SigilRadius",
         "ShrapnelSphereRadius", "BallHitRadius", "ActiveRadius", "ModifierRadius", "TimeWarpRadius",
         "OnLandDamageRadius", "DamagePulseRadius", "SphereRadius", "ChargeRadius", "LeapRadius")
#: A wall: how wide it stands.
WALLS = ("TimeWallWidth", "ZombieWallLength")
#: A line: its length, and its width or (True) the radius it sweeps, which is half its width.
LINES = (("BeamLength", "BeamWidth", False), ("PathLength", "PathWidth", False), ("StompRange", "StompWidth", False),
         ("SlashLength", "SlashRadius", True), ("DashRange", "DashRadius", True), ("AbilityCastRange", "BeamWidth", False),
         ("AbilityCastRange", "KnightChargeWidth", False), ("AbilityCastRange", "RatSwarmWidth", False))
#: A cone the ability itself strikes (not the aim help `m_flTargetingConeAngle` most abilities have).
CONES = ("ConeAngle", "TargetingConeAngle")
#: A circle that widens: from, to, and what says how long that takes.
GROWS = (("StartRadius", "EndRadius", "SpreadDuration"), ("WaveStartRadius", "WaveEndRadius", "WaveDuration"),
         ("InitialRadius", "Radius", "ExpandTime"))
#: Written for "until the player lets go" and "no range of its own": no number of the ability.
ENDLESS, NOWHERE = 9999, 1
#: The speed the game gives a projectile nobody set one for; abilities that throw nothing have it too.
UNSET_SPEED = 3500
#: Abilities whose effect the names above would misread: a list of the shape's own values (our name -> the script's),
#: or None where the scripts give no shape of an effect (one unit is struck, or the reach is an aim help).
SPECIAL: dict[str, dict | None] = {
    # One unit is struck; the radius looks for a next one, or for the unit itself.
    "ability_chessmaster_knightbuff": None, "ability_vampirebat_batswarm": None, "ability_unicorn_dazzlingorb": None,
    "ability_unicorn_prismaticguard": {"shape": "circle", "at": "self", "radius": "ExplodeRadius"},
    "ability_werewolf_kickflip": None, "ability_nano_dash": {"shape": "circle", "at": "target", "radius": "SlashRadius"},
    "ability_priest_knockback": {"shape": "cone", "at": "self", "length": "AbilityCastRange", "angle": "TargetingConeAngle"},
    "ability_ice_dome": {"shape": "circle", "at": "self", "radius": "Radius"},
    "citadel_ability_healing_slash": {"shape": "circle", "at": "self", "radius": "Radius"},
    "ability_familiar_ability01": {"shape": "circle", "at": "self", "radius": "Radius"},
    "ability_lash_flog": {"shape": "cone", "at": "self", "length": "AbilityCastRange", "angle": "TargetingConeAngle"},
    "ability_nurse_fear": {"shape": "cone", "at": "self", "length": "AbilityCastRange", "angle": "ConeAngle"},
    "ability_punkgoat_tether": None,
    # Its radius is another moment's: where the carrier lands, a shard of the path, a bullet's own bubble.
    "citadel_ability_tengu_airlift": None, "ability_icepath": None, "citadel_ability_chrono_kinetic_carbine": None,
    "ability_priest_weaponswap": None,
    "citadel_ability_uppercut": {"shape": "cone", "at": "self", "length": "MeleeAttackLength", "angle": "MeleeHalfAngle"},
    "ability_bullet_flurry": {"shape": "circle", "at": "self", "radius": "Radius"},
}
#: What a script's value is only half of.
HALVES = ("MeleeHalfAngle",)
#: Damage by the class the scripts give the number that says it.
DAMAGE = {"tech_damage": "spirit", "bullet_damage": "bullet", "melee_damage": "melee"}
#: A stat an ability's number grows with -> our name, and the item value that raises it (per cent).
STATS = {"ETechRange": "range", "ETechRadius": "radius", "ETechDuration": "duration", "ETechCooldown": "cooldown"}
ITEM_STATS = {"MODIFIER_VALUE_TECH_RANGE_PERCENT": "range", "MODIFIER_VALUE_TECH_RADIUS_PERCENT": "radius",
              "MODIFIER_VALUE_BONUS_ABILITY_DURATION_PERCENTAGE": "duration",
              "MODIFIER_VALUE_COOLDOWN_REDUCTION_PERCENTAGE": "cooldown"}
OWN_TYPES = ("EAbilityType_Signature", "EAbilityType_Ultimate")
_VALUE = re.compile(r"^\s*(-?\d*\.?\d+)\s*(m|s)?\s*$")


def tidy(v: float) -> float | int:
    v = round(v, 4)
    return int(v) if v == int(v) else v


def number(raw) -> float | None:
    """A script's value in game units or seconds: "5.5m" -> 216.5354, "3s" -> 3, 41 -> 41; None for anything else
    (a list per tier, an empty one)."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    m = _VALUE.match(str(raw))
    if not m:
        return None
    return float(m.group(1)) * (UNITS_PER_METRE if m.group(2) == "m" else 1.0)


class Values:
    """An ability's own values by their name in the scripts."""

    def __init__(self, entry: dict):
        found = entry.get("m_mapAbilityProperties")
        self.all = {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}
        self.entry = entry

    def get(self, key: str) -> float | None:
        """A value above zero (the scripts write 0 and -1 for "none")."""
        v = number(self.all.get(key, {}).get("m_strValue"))
        return v if v is not None and v > 0 else None

    def first(self, keys) -> str | None:
        return next((k for k in keys if self.get(k) is not None), None)


def _bits(entry: dict, key: str, prefix: str) -> list[str]:
    return [b.strip().removeprefix(prefix).lower() for b in str(entry.get(key) or "").split("|") if b.strip()]


def place(entry: dict, behaviour: list[str]) -> str:
    """Where an ability's effect stands: at the hero, at the unit struck, or at a point of the world."""
    where = str(entry.get("m_eAbilityTargetingLocation") or "").rsplit("LOCATION_", 1)[-1]
    if "projectile" in behaviour or (speed(entry) and where != "UNIT") or where in ("GROUND", "DEPLOYED_OBJECT", "MINIMAP_GROUND", "CUSTOM"):
        return "point"
    return "target" if where == "UNIT" else "self"


def area(aid: str, values: Values, at: str) -> tuple[dict | None, dict[str, tuple[str, float]]]:
    """The shape of what an ability does, and per number of it the script's value and what it is multiplied by."""
    of: dict[str, tuple[str, float]] = {}
    grows = None
    if aid in SPECIAL:
        s = SPECIAL[aid]
        if s is None or any(values.get(k) is None for n, k in s.items() if n not in ("shape", "at")):
            return None, {}
        shape, at = s["shape"], s["at"]
        of = {n: (k, 2.0 if k in HALVES else 1.0) for n, k in s.items() if n not in ("shape", "at")}
    elif wall := values.first(WALLS):
        shape, of = "wall", {"width": (wall, 1.0)}
    elif line := next((x for x in LINES if values.get(x[0]) and values.get(x[1])), None):
        shape, at = "line", "self"
        of = {"length": (line[0], 1.0), "width": (line[1], 2.0 if line[2] else 1.0)}
    elif (cone := values.first(CONES)) and (reach := values.first(("Radius", "AbilityCastRange"))):
        shape, at, of = "cone", "self", {"length": (reach, 1.0), "angle": (cone, 1.0)}
    elif wide := next((g for g in GROWS if values.get(g[0]) and values.get(g[1])), None):
        shape, of = "circle", {"radius": (wide[0], 1.0)}
        grows = {"to": tidy(values.get(wide[1]))}
        if wide[2] and values.get(wide[2]):
            grows["seconds"] = tidy(values.get(wide[2]))
    elif radius := values.first(RADII):
        shape, of = "circle", {"radius": (radius, 1.0)}
    else:
        return None, {}
    out: dict = {"shape": shape, "at": at}
    for name, (key, times) in of.items():
        out[name] = tidy(values.get(key) * times)
    keys = {name: key for name, (key, _) in of.items()}
    if grows:
        out["grows"] = grows
        keys["grows.to"] = wide[1]
        if "seconds" in grows:
            keys["grows.seconds"] = wide[2]
        of = {**of, "grows.to": (wide[1], 1.0)}
    elif shape == "circle" and values.get("RadiusIncreasePerPulse") and values.get("PulseInterval"):
        out["grows"] = {"by": tidy(values.get("RadiusIncreasePerPulse")), "every": tidy(values.get("PulseInterval"))}
        keys |= {"grows.by": "RadiusIncreasePerPulse", "grows.every": "PulseInterval"}
    out["keys"] = keys
    return out, of


def speed(entry: dict) -> float | None:
    """The speed of the ability's projectile, where it has exactly one or one called `primary`."""
    found = entry.get("m_mapProjectileInfos")
    found = {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}
    one = found.get("primary") or (next(iter(found.values())) if len(found) == 1 else {})
    v = number(one.get("m_flSpeed"))
    return v if v is not None and v > 0 else None


def scales(entry: dict, of: dict[str, tuple[str, float]]) -> dict:
    """What each upgrade of the ability adds to a number: `level2` (the first bought) to `level4`; they add up. Only
    plain additions: the game's other kinds change how damage grows, not these numbers."""
    out: dict = {}
    for n, step in enumerate(entry.get("m_vecAbilityUpgrades") or []):
        for change in (step.get("m_vecPropertyUpgrades") or []) if isinstance(step, dict) else []:
            by = number(change.get("m_strBonus"))
            if by is None or change.get("m_eUpgradeType") not in (None, "", "EAddToBase"):
                continue
            for name, (key, times) in of.items():
                if key == change.get("m_strPropertyName"):
                    out.setdefault(f"level{n + 2}", {})[name] = {"add": tidy(by * times)}
    return out


def grows_with(values: Values, of: dict[str, tuple[str, float]]) -> dict[str, str]:
    """Which of the hero's stats (range, radius, duration, cooldown) a number follows, as the scripts bind it."""
    out = {}
    for name, (key, _) in of.items():
        f = values.all[key].get("m_subclassScaleFunction")
        if not isinstance(f, dict) or f.get("m_bFunctionDisabled") or f.get("m_flStatScale") == 0:
            continue
        stat = STATS.get(f.get("m_eSpecificStatScaleType"))
        if stat and f.get("_class") == "scale_function_single_stat":
            out[name] = stat
    return out


def damage_type(values: Values) -> str:
    """The one kind of damage the ability's values are, else ""."""
    kinds = {DAMAGE[v["m_strCSSClass"]] for k, v in values.all.items()
             if v.get("m_strCSSClass") in DAMAGE and values.get(k) is not None}
    return kinds.pop() if len(kinds) == 1 else ""


def ability(aid: str, entry: dict, names: dict[str, str], owner: str, slot: str = "") -> dict:
    """One ability's (or item's) entry of the catalogue."""
    values = Values(entry)
    behaviour = _bits(entry, "m_AbilityBehaviorsBits", "CITADEL_ABILITY_BEHAVIOR_")
    of = {name: (key, 1.0) for name, keys in NUMBERS.items() if (key := values.first(keys))}
    for name, none in (("channelTime", ENDLESS), ("castRange", NOWHERE)):
        if name in of and values.get(of[name][0]) == none:
            del of[name]
    numbers = {name: tidy(values.get(key)) for name, (key, _) in of.items()}
    v = speed(entry)
    if v and (v != UNSET_SPEED or "projectile" in behaviour):
        numbers["speed"] = tidy(v)
    shape, shape_of = area(aid, values, place(entry, behaviour))
    if "radius" in shape_of:
        numbers["radius"] = shape["radius"]
    name = names.get(aid.lower(), "") or aid.replace("_", " ").title()
    item = entry.get("m_eAbilityType") == "EAbilityType_Item"
    e = {"id": aid, "key": name, "kind": "item" if item else "ability", "name": name,
         "class": "ultimate" if entry.get("m_eAbilityType") == "EAbilityType_Ultimate" or slot == "ESlot_Signature_4" else "basic",
         "group": "hero" if owner else "shared", "nation": "", "aliases": [aid], "owner": owner, "model": "",
         "numbers": numbers, "numberKeys": {n: k for n, (k, _) in of.items()}}
    if shape:
        e["area"] = shape
    every = {**of, **shape_of}
    if s := scales(entry, every):
        e["scales"] = s
    if g := grows_with(values, every):
        e["scalesWith"] = g
    if behaviour:
        e["behaviour"] = behaviour
    if d := damage_type(values):
        e["damageType"] = d
    if item:
        e["class"] = str(entry.get("m_eItemSlotType") or "").rsplit("_", 1)[-1].lower()
        e["group"] = "retired" if entry.get("m_bDisabled") else "shop"
        tier = re.search(r"(\d+)$", str(entry.get("m_iItemTier") or ""))
        if tier:
            numbers["tier"] = int(tier.group(1))
        gives = {}
        for key, v in values.all.items():
            stat = ITEM_STATS.get(v.get("m_eProvidedPropertyType")) if isinstance(v.get("m_eProvidedPropertyType"), str) else None
            if stat and values.get(key) is not None and not v.get("m_eStatsUsageFlags"):
                gives[stat] = tidy(values.get(key))
        if gives:
            e["gives"] = gives
    return e


def strings(node) -> set[str]:
    """Every text anywhere in a script's entry."""
    if isinstance(node, str):
        return {node}
    each = node.values() if isinstance(node, dict) else node if isinstance(node, list) else ()
    return set().union(*map(strings, each))


def build_catalog(hero_file: dict, ability_file: dict, names: dict[str, str], *, build: str = "", source: str = "") -> dict:
    """The catalogue of the scripts: playable heroes, their abilities and gun, and the shop's items with a name."""
    items: list[dict] = []
    owned: dict[str, tuple[str, str]] = {}
    for hero_id, (code, name, playable) in heroes.HEROES.items():
        entry = hero_file.get(code)
        if not isinstance(entry, dict):
            continue
        bound = roster.abilities(entry, ability_file)
        figure = heroes.figure_name(hero_id)
        items.append({"id": code, "key": name, "kind": "hero", "name": name, "class": "", "group": "" if playable else "unreleased",
                      "nation": "", "aliases": [code.removeprefix("hero_"), name], "heroId": hero_id,
                      "abilities": [aid for aid, a in bound.items() if a["slot"].startswith("ESlot_Signature")],
                      "model": f"model-packs/{GAME}/{figure}.glb" if figure else "", "numbers": {}})
        for aid, a in bound.items():
            if aid not in owned or owned[aid][0] == "":
                owned[aid] = (code, a["slot"])
            elif owned[aid][0] != code:
                owned[aid] = ("*", a["slot"])
    # What an ability brings along (the second half of a two-part one, the abilities of a form) is its hero's too.
    todo = [aid for aid, (code, _) in owned.items() if code != "*"]
    while todo:
        aid = todo.pop()
        for other in sorted(strings(ability_file[aid]) - owned.keys()):
            if isinstance(ability_file.get(other), dict) and ability_file[other].get("m_eAbilityType") != "EAbilityType_Item":
                owned[other] = (owned[aid][0], "")
                todo.append(other)
    for aid, entry in ability_file.items():  # `<ability>_trigger`, `<ability>_close`
        whole = next((o for o in owned if aid.startswith(o + "_")), None) if aid not in owned else None
        if whole and isinstance(entry, dict) and entry.get("m_eAbilityType") != "EAbilityType_Item":
            owned[aid] = (owned[whole][0], "")
    for aid, entry in ability_file.items():
        if not isinstance(entry, dict):
            continue
        owner, slot = owned.get(aid, ("", ""))
        if owner:
            items.append(ability(aid, entry, names, "" if owner == "*" else owner, slot))
        elif entry.get("m_eAbilityType") == "EAbilityType_Item" and aid.lower() in names:
            items.append(ability(aid, entry, names, ""))
    return {"format": FORMAT, "version": 1, "game": GAME, "gameBuild": build, "source": source,
            "unitsPerMetre": round(UNITS_PER_METRE, 6), "items": items}


def read_names(citadel: Path) -> dict[str, str]:
    """The game's English names by id, lower case; the first file that has one."""
    out: dict[str, str] = {}
    for rel in NAMES:
        f = citadel / "resource" / "localization" / rel
        if f.is_file():
            raw = f.read_bytes()
            text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")
            for k, v in kv.tokens(text).items():
                out.setdefault(k, v)
    return out


def write_catalog(citadel: Path, tool: Path, out: Path, *, source: str) -> dict:
    """The install's catalogue, written to `out`."""
    with tempfile.TemporaryDirectory() as tmp:
        hero_file, _units, ability_file = figures.read_scripts(tool, citadel / "pak01_dir.vpk", Path(tmp))
    if not hero_file or not ability_file:
        raise RuntimeError("Source2Viewer read no hero or ability script from pak01_dir.vpk")
    catalog = build_catalog(hero_file, ability_file, read_names(citadel), build=game_build(citadel), source=source)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(catalog, indent=1, ensure_ascii=False), encoding="utf-8")
    return catalog
