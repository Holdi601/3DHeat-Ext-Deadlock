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
