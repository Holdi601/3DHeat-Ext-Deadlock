"""The catalogue, from made-up scripts."""

import pytest

from heat3d_ext_deadlock import catalog


def props(**values):
    return {"m_mapAbilityProperties": {k: {"m_strValue": v} for k, v in values.items()}}


def entry(where="", behaviour="", **values):
    return {"m_eAbilityTargetingLocation": f"CITADEL_TARGETING_LOCATION_{where}", "m_AbilityBehaviorsBits": behaviour, **props(**values)}


def test_a_metre_is_an_inch_a_unit():
    assert catalog.number("8m") == pytest.approx(314.96, abs=0.01)
    assert catalog.number("0.4s") == 0.4 and catalog.number("12") == 12 and catalog.number(41) == 41
    assert catalog.number("1 2 3") is None and catalog.number("") is None and catalog.number(True) is None


def test_numbers_and_what_is_left_out():
    e = catalog.ability("burst", entry(AbilityCastRange="10m", AbilityCastDelay="0.3", AbilityDuration="0", AbilityChannelTime="9999"),
                        {"burst": "Big Burst"}, "hero_x", "ESlot_Signature_4")
    assert e["name"] == "Big Burst" and e["class"] == "ultimate" and e["owner"] == "hero_x"
    assert e["numbers"] == {"castRange": 393.7008, "castPoint": 0.3}  # 0 is none, 9999 is "until let go"
    assert e["numberKeys"] == {"castRange": "AbilityCastRange", "castPoint": "AbilityCastDelay"}
    assert "area" not in e and "scales" not in e and "damageType" not in e
    assert "castRange" not in catalog.ability("x", entry(AbilityCastRange="1"), {}, "h")["numbers"]


def shape(aid="a", **k):
    return catalog.ability(aid, entry(**k), {}, "h").get("area")


def test_shapes():
    assert shape(where="GROUND", Radius="1m") == {"shape": "circle", "at": "point", "radius": 39.3701, "keys": {"radius": "Radius"}}
    assert shape(where="UNIT", ImpactRadius="100")["at"] == "target"
    assert shape(Radius="100")["at"] == "self"
    assert shape(behaviour="CITADEL_ABILITY_BEHAVIOR_PROJECTILE", Radius="100")["at"] == "point"
    assert shape(TimeWallWidth="100")["shape"] == "wall"
    line = shape(DashRange="200", DashRadius="10")
    assert (line["shape"], line["length"], line["width"]) == ("line", 200, 20)  # a radius swept along is half the width
    cone = shape(ConeAngle="60", AbilityCastRange="300")
    assert (cone["shape"], cone["at"], cone["angle"], cone["length"]) == ("cone", "self", 60, 300)
    assert shape(AbilityCastRange="300") is None
    assert shape(aid="ability_werewolf_kickflip", Radius="100") is None  # its radius is not what it strikes


def test_circles_that_grow():
    a = shape(StartRadius="50", EndRadius="200", SpreadDuration="2s")
    assert a["radius"] == 50 and a["grows"] == {"to": 200, "seconds": 2}
    a = shape(Radius="50", RadiusIncreasePerPulse="10", PulseInterval="0.5")
    assert a["radius"] == 50 and a["grows"] == {"by": 10, "every": 0.5}


def test_upgrades_and_stats():
    e = entry(Radius="2m", AbilityCooldown="20")
    e["m_vecAbilityUpgrades"] = [
        {"m_vecPropertyUpgrades": [{"m_strPropertyName": "AbilityCooldown", "m_strBonus": "-5"}]},
        {"m_vecPropertyUpgrades": [{"m_strPropertyName": "Damage", "m_strBonus": "50"},
                                   {"m_strPropertyName": "Radius", "m_strBonus": "2", "m_eUpgradeType": "EMultiplyScale"}]},
        {"m_vecPropertyUpgrades": [{"m_strPropertyName": "Radius", "m_strBonus": "1m"}]},
    ]
    e["m_mapAbilityProperties"]["Radius"]["m_subclassScaleFunction"] = {
        "_class": "scale_function_single_stat", "m_eSpecificStatScaleType": "ETechRange"}
    got = catalog.ability("a", e, {}, "h")
    assert got["scales"] == {"level2": {"cooldown": {"add": -5}}, "level4": {"radius": {"add": 39.3701}}}
    assert got["scalesWith"] == {"radius": "range"}


def test_a_projectiles_speed():
    def speed(v, behaviour=""):
        return catalog.ability("a", {**entry(behaviour=behaviour), "m_mapProjectileInfos": {"primary": {"m_flSpeed": v}}}, {}, "h")["numbers"].get("speed")
    assert speed(900) == 900 and speed(3500) is None and speed(3500, "CITADEL_ABILITY_BEHAVIOR_PROJECTILE") == 3500


def test_who_an_ability_belongs_to():
    hero_file = {"hero_inferno": {"m_mapBoundAbilities": {"ESlot_Signature_1": "burst", "ESlot_Ability_Jump": "jump"}},
                 "hero_gigawatt": {"m_mapBoundAbilities": {"ESlot_Ability_Jump": "jump"}}}
    item = {"m_eAbilityType": "EAbilityType_Item", "m_iItemTier": "EModTier_2", "m_eItemSlotType": "EItemSlotType_Tech",
            "m_mapAbilityProperties": {"R": {"m_strValue": "30", "m_eProvidedPropertyType": "MODIFIER_VALUE_TECH_RANGE_PERCENT"}}}
    got = catalog.build_catalog(hero_file, {
        "burst": {"m_second": "burst_form_bite"}, "burst_form_bite": {}, "burst_trigger": {}, "jump": {}, "nobodys": {},
        "upgrade_range": item, "upgrade_nameless": item}, {"upgrade_range": "Greater Range"}, build="7")
    by = {i["id"]: i for i in got["items"]}
    assert got["gameBuild"] == "7" and "nobodys" not in by and "upgrade_nameless" not in by
    assert [by[k]["owner"] for k in ("burst", "burst_form_bite", "burst_trigger", "jump")] == ["hero_inferno"] * 3 + [""]
    assert by["hero_inferno"]["abilities"] == ["burst"]
    up = by["upgrade_range"]
    assert (up["kind"], up["class"], up["group"], up["numbers"], up["gives"]) == ("item", "tech", "shop", {"tier": 2}, {"range": 30})


def test_names_are_the_first_files(tmp_path):
    for rel, text in zip(catalog.NAMES, ('"lang" { "Tokens" { "Burst" "One" } }', '"lang" { "Tokens" { "burst" "Two" "other" "Three" } }')):
        f = tmp_path / "resource" / "localization" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-16" if "One" in text else "utf-8")
    assert catalog.read_names(tmp_path) == {"burst": "One", "other": "Three"}
