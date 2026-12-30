"""Heroes, troopers and abilities from made-up script entries."""

from heat3d_ext_deadlock import heroes, roster

HEROES = {
    "generic_data_type": "CitadelHeroData_t",
    "hero_inferno": {"m_strModelName": "models/a.vmdl", "m_mapBoundAbilities": {
        "ESlot_Weapon_Primary": "gun", "ESlot_Ability_Jump": "jump", "ESlot_Signature_1": "burst", "ESlot_Signature_2": "lost"}},
    "hero_ghost": {"m_mapBoundAbilities": {}},
}
ABILITIES = {
    "gun": {"m_strAbilityImage": "file://{images}/hud/abilities/Gun.psd"},
    "jump": {},
    "burst": {"m_strAG2CastingAction": "burst_casting", "m_strAG2ChannelingAction": ""},
}
UNITS = {
    "trooper_base": {"m_sModelName": "models/base.vmdl"},
    "trooper_normal": {"m_sModelName": "models/t.vmdl", "m_sAmberModelName": "models/ta.vmdl", "m_sSapphireModelName": "",
                       "m_flModelScale": 1.5},
}


def test_heroes_are_named_as_recordings_name_their_figures():
    got = roster.collect(HEROES, {}, ABILITIES)
    assert [w["id"] for w in got] == [heroes.figure_name(1)]  # the one without a model is left out
    assert got[0]["scale"] == 1.0


def test_only_the_heros_own_abilities_and_only_what_the_scripts_name():
    a = roster.collect(HEROES, {}, ABILITIES)[0]["abilities"]
    assert list(a) == ["gun", "burst", "jump"]  # slot order; the jump is a shared move every hero has
    assert a["jump"]["slot"] == "ESlot_Ability_Jump"
    assert a["gun"]["icon"] == "hud/abilities/gun" and a["burst"]["icon"] == ""
    assert a["burst"]["actions"] == {"cast": "burst_casting"}


def test_troopers_of_both_teams():
    got = {w["id"]: w for w in roster.collect({}, UNITS, {})}
    assert set(got) == {"deadlock-trooper-normal-amber", "deadlock-trooper-normal-sapphire"}
    assert got["deadlock-trooper-normal-amber"]["model"] == "models/ta.vmdl"
    assert got["deadlock-trooper-normal-sapphire"]["model"] == "models/t.vmdl"  # no model of its own: the common one
    assert got["deadlock-trooper-normal-amber"]["scale"] == 1.5


def test_what_the_animation_graph_and_the_cast_are_told():
    entry = {"m_strAG2SourceName": "burst_source", "m_mapAbilityProperties": {"AbilityCastDelay": {"m_strValue": "0.4"}},
             "m_mod": {"m_AG2HeroState": {"m_strParamName": "bursting"}, "list": [{"m_AG2HeroState": {"m_strParamName": "bursting"}}]}}
    a = roster.collect(HEROES, {}, {**ABILITIES, "burst": entry})[0]["abilities"]
    assert (a["burst"]["source"], a["burst"]["states"], a["burst"]["castPoint"]) == ("burst_source", ["bursting"], 0.4)
    assert (a["gun"]["source"], a["gun"]["states"], a["gun"]["castPoint"]) == ("gun", [], None)
    assert roster.cast_point({"m_mapAbilityProperties": {"AbilityCastDelay": {"m_strValue": "0"}}}) is None
