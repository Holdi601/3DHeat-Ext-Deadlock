"""Which animation file belongs to which state, from made-up file names."""

from heat3d_ext_deadlock import animgraph, moves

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


def test_the_folders_the_game_keeps_animations_in():
    got = moves.files(["m/k/clip/run.vnmclip_c", "m/g/dmx/animation/ag2/run.vnmclip_c",
                       "m/g/dmx/animation/genman_retarget/run.vnmclip_c", "m/g/dmx/animation/genman_retarget/hop.vnmclip_c",
                       "m/g/turret/clips/shoot.vnmclip_c"])
    assert got["m/k"] == {"run": "m/k/clip/run.vnmclip_c"}
    assert got["m/g"] == {"run": "m/g/dmx/animation/ag2/run.vnmclip_c", "hop": "m/g/dmx/animation/genman_retarget/hop.vnmclip_c"}
    assert got["m/g/turret"] == {"shoot": "m/g/turret/clips/shoot.vnmclip_c"}


def test_a_heros_animations_in_a_folder_of_another_name():
    folders = {"wip/yamato": {"a": 1, "b": 2}, "wip/gen_man": {"a": 1}, "staging/gen_man": {"a": 1, "b": 2, "c": 3},
               "staging/ghost": {"a": 1}, "units/amber_trooper_01": {"a": 1}, "staging/inferno": {"a": 1}}
    assert moves.folder_of("staging/yamato_v2/yamato.vmdl", "hero_yamato", folders) == "wip/yamato"
    assert moves.folder_of("wip/gen_man/gen_man.vmdl", "hero_x", folders) == "staging/gen_man"  # the fuller one
    assert moves.folder_of("wip/geist/geist.vmdl", "hero_ghost", folders) == "staging/ghost"  # by the hero's code
    assert moves.folder_of("units/sapphire_trooper_01/sapphire_trooper_01.vmdl", "trooper_normal_sapphire", folders) == "units/amber_trooper_01"
    assert moves.folder_of("staging/inferno/inferno.vmdl", "hero_inferno", folders) == "staging/inferno"
    assert moves.folder_of("wip/nobody/nobody.vmdl", "hero_nobody", folders) == ""


def test_troopers_and_a_heros_own_prefix():
    got = moves.plan({"primary_idle_no_target": "i", "primary_run_n": "r", "primary_shoot": "s", "melee_attack_01": "m"}, {})
    assert got == {"idle": ("i", True), "run": ("r", True), "attack": ("s", False), "melee": ("m", False)}
    got = moves.plan({"vampirebat_melee_quick_1": "m", "melee_quick_1": "own"}, {})
    assert got["melee"] == ("own", False)  # the plain name first
    assert moves.plan({"vampirebat_melee_quick_1": "m"}, {})["melee"] == ("m", False)


def test_a_signature_ability_without_its_own_casts_as_the_hero_does():
    have = {"ability_sleep_dagger": "own", "cast_start": "generic", "napalm_casting": "named"}
    got = moves.plan(have, {
        "ability_sleep_dagger": {"slot": "ESlot_Signature_1", "actions": {}},
        "ability_fire": {"slot": "ESlot_Signature_2", "actions": {"cast": "fire_casting"}},
        "ability_napalm": {"slot": "ESlot_Signature_3", "actions": {"cast": "napalm_casting"}},
        "citadel_ability_sprint": {"slot": "ESlot_Ability_Innate_2", "actions": {}},
    })
    assert got["cast:ability_sleep_dagger"] == ("own", False) and got["cast:ability_fire"] == ("generic", False)
    assert got["cast:ability_napalm"] == ("named", False) and "cast:citadel_ability_sprint" not in got


def test_what_the_graph_plays_goes_before_what_names_suggest(monkeypatch):
    P = animgraph.Playing
    played = {"src": {"cast": P("m/a/burst_real.vnmclip", False, "upper"), "end": P("m/a/not_there.vnmclip", False)}, "smoke": {}}
    monkeypatch.setattr(animgraph, "ability_clips", lambda player, source, actions, states: played[source])
    monkeypatch.setattr(animgraph, "under", lambda player, **k: [P("m/a/down.vnmclip", True)])
    found = {"run": ("m/a/run.vnmclip_c", True), "cast:burst": ("m/a/cast_start.vnmclip_c", False),
             "channel:burst": ("m/a/guess.vnmclip_c", True), "cast:smoke": ("m/a/cast_start.vnmclip_c", False)}
    got, masks, came = moves.from_graph(found, {
        "burst": {"slot": "ESlot_Signature_1", "source": "src"}, "smoke": {"slot": "ESlot_Signature_2"}, "gun": {"slot": "ESlot_Weapon_Primary"},
    }, None, {"m/a/burst_real.vnmclip_c", "m/a/down.vnmclip_c"})
    assert got == {"run": ("m/a/run.vnmclip_c", True), "cast:burst": ("m/a/burst_real.vnmclip_c", False),
                   "cast:smoke": ("m/a/cast_start.vnmclip_c", False), "stun": ("m/a/down.vnmclip_c", True)}
    assert masks == {"cast:burst": "upper"}
    assert came == {"run": "name", "cast:burst": "action", "cast:smoke": "generic", "stun": "action"}
