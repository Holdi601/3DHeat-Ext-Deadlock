"""Which animation file belongs to which state, from made-up file names."""

from heat3d_ext_deadlock import moves

ENTRIES = ["m/a/clips/weapon_run_n.vnmclip_c", "m/a/clips/weapon_run_n.vnmclip+non_additive.vnmclip_c", "m/a/a.vmdl_c",
           "m/a/clips/out_of_combat_run_n.vnmclip_c", "m/a/clips/burst_casting.vnmclip_c", "m/b/clips/slide_loop.vnmclip_c"]


def test_a_folders_animations_without_the_derived_ones():
    got = moves.files(ENTRIES)
    assert set(got) == {"m/a", "m/b"} and set(got["m/a"]) == {"weapon_run_n", "out_of_combat_run_n", "burst_casting"}


def test_only_what_the_hero_has():
    have = moves.files(ENTRIES)["m/a"]
    got = moves.plan(have, {"burst": {"actions": {"cast": "burst_casting", "channel": "burst_channeling"}}, "gun": {}})
    assert got == {"run": ("m/a/clips/weapon_run_n.vnmclip_c", True), "cast:burst": ("m/a/clips/burst_casting.vnmclip_c", False)}


def test_a_death_on_the_ground_before_one_in_the_air():
    assert moves.plan({"death_in_air": "air", "death_idle_02": "ground"}, {}) == {"death": ("ground", False)}


def test_a_shared_ability_takes_its_slots_animation():
    have = {"jump_ground": "j", "dash_ground": "d", "melee_quick_1": "m", "parry": "p", "burst_casting": "b"}
    got = moves.plan(have, {
        "citadel_ability_jump": {"slot": "ESlot_Ability_Jump", "actions": {}},
        "citadel_ability_dash": {"slot": "ESlot_Ability_Innate_1", "actions": {}},
        "citadel_ability_melee_parry": {"slot": "ESlot_Ability_Innate_3", "actions": {}},
        "ability_melee_x": {"slot": "ESlot_Weapon_Melee", "actions": {}},
        "citadel_ability_sprint": {"slot": "ESlot_Ability_Innate_2", "actions": {}},
        "own": {"slot": "ESlot_Weapon_Melee", "actions": {"cast": "burst_casting"}},
    })
    assert got["cast:citadel_ability_jump"] == ("j", False) and got["cast:citadel_ability_dash"] == ("d", False)
    assert got["cast:citadel_ability_melee_parry"] == ("p", False) and got["cast:ability_melee_x"] == ("m", False)
    assert "cast:citadel_ability_sprint" not in got  # nothing of its own: no clip
    assert got["cast:own"] == ("b", False)  # the action the scripts name comes first
