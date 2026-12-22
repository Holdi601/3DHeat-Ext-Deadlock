"""The Deadlock pack writer's own steps, on a made-up two-joint body."""

from pathlib import Path

import numpy as np

from heat3d_ext_deadlock import figures, nmclip, skeleton

DOC = {"nodes": [
    {"name": "root", "children": [1], "translation": [0, 0, 0]},
    {"name": "pelvis", "children": [2], "translation": [0, 1, 0]},
    {"name": "spine", "translation": [0, 0.5, 0]},
]}
QUARTER = [0.0, 0.0, float(np.sqrt(0.5)), float(np.sqrt(0.5))]  # 90 degrees about z


def clip(travel=0.0, seconds=1.0):
    c = nmclip.Clip(30.0)
    c.seconds = seconds
    c.travel = travel
    ts = np.array([0.0, seconds])
    c.keys["pelvis"] = {"rotation": (ts, np.array([QUARTER, [0, 0, 0, 1]], float)),
                        "position": (ts, np.array([[0, 0.9, 0], [0, 1.0, 0]], float))}
    return c


def test_rest_of_reads_every_named_node():
    rest = figures.rest_of(DOC)
    assert set(rest) == {"root", "pelvis", "spine"}
    assert np.allclose(rest["spine"][0], [0, 0.5, 0])
    assert np.allclose(rest["root"][1], [0, 0, 0, 1])


def test_first_frame_takes_the_first_key():
    t, r = figures.first_frame(clip())["pelvis"]
    assert np.allclose(t, [0, 0.9, 0]) and np.allclose(r, QUARTER)


def test_idle_world_poses_the_children_too():
    world = figures.idle_world(DOC, figures.first_frame(clip()))
    assert np.allclose(world["pelvis"][:3, 3], [0, 0.9, 0])
    # the spine hangs on the turned pelvis: its half metre up now points along -x
    assert np.allclose(world["spine"][:3, 3], [-0.5, 0.9, 0], atol=1e-9)
    assert np.allclose(world["root"], np.eye(4))


def unit(scale=2.0):
    body = skeleton.Export.__new__(skeleton.Export)
    body.names = ["root", "pelvis", "spine"]
    sk = skeleton.Skeleton(scale=scale)
    sk.add("figure", -1, (np.zeros(3), np.array([0, 0, 0, 1.0]), np.ones(3)), np.eye(4))
    for name, parent, t in (("root", 0, 0.0), ("pelvis", 1, 1.0), ("spine", 2, 0.5)):
        sk.add(name, parent, (np.array([0, t * scale, 0]), np.array([0, 0, 0, 1.0]), np.ones(3)), np.eye(4))
    return body, sk, {0: 1, 1: 2, 2: 3}


def test_sampled_keys_every_frame_at_the_units_size():
    body, sk, of = unit()
    out = figures.sampled(clip(), body, sk, of, 10, loop=False)
    t, r, s = out.tracks[2]
    assert len(t) == 11 and len(r) == 11 and s is None
    assert np.allclose(t[0], [0, 1.8, 0]) and np.allclose(t[-1], [0, 2.0, 0])
    assert np.allclose(r[0], QUARTER) and np.allclose(r[-1], [0, 0, 0, 1])
    assert 1 not in out.tracks and 3 not in out.tracks  # joints the clip does not key stay as they stand


def test_a_run_keeps_its_speed_and_a_sway_has_none():
    body, sk, of = unit(scale=1.0)
    run = figures.sampled(clip(travel=4.0, seconds=0.5), body, sk, of, 10, loop=True)
    assert abs(run.speed - 8.0) < 1e-9 and run.loop
    sway = figures.sampled(clip(travel=0.1, seconds=1.0), body, sk, of, 10, loop=True)
    assert sway.speed is None
    once = figures.sampled(clip(travel=4.0, seconds=0.5), body, sk, of, 10, loop=False)
    assert once.speed is None and not once.loop


def test_a_joint_the_body_lacks_is_left_out():
    body, sk, of = unit()
    c = clip()
    c.keys["finger_7"] = c.keys["pelvis"]
    assert set(figures.sampled(c, body, sk, of, 10, loop=False).tracks) == {2}


def test_every_cast_has_a_picture_or_the_sign(tmp_path, monkeypatch):
    every = figures.every_ability({"generic_data_type": "x", "ability_a": {"m_strAbilityImage": "file://{images}/hud/a.psd"},
                                   "citadel_ability_jump": {}, "upgrade_b": {"m_strAbilityImage": "file://{images}/upgrades/b.psd"}})
    assert every == {"ability_a": "hud/a", "citadel_ability_jump": "", "upgrade_b": "upgrades/b"}
    assert figures.icon_kinds(every) == {"upgrade_b": "item"}
    from PIL import Image
    work = tmp_path / "w"
    (work / figures.PICTURES / "hud").mkdir(parents=True)
    Image.new("RGBA", (128, 128), (200, 0, 0, 255)).save(work / figures.PICTURES / "hud" / "a_psd.png")
    monkeypatch.setattr(figures.fp, "_run", lambda args: None)  # nothing to decompile: the picture is there
    got = figures.write_icons(Path("tool"), Path("pak"), tmp_path / "pack", every, work)
    assert got["ability_a"] == "icons/a.webp" and (tmp_path / "pack" / "icons" / "a.webp").is_file()
    assert got["citadel_ability_jump"] == got["upgrade_b"] == got["_sign"] == figures.SIGN
    assert (tmp_path / "pack" / figures.SIGN).is_file()
