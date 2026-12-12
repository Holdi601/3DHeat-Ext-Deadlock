"""The level from a made-up collision export: surfaces sorted, invisible walls dropped, play area kept, frames."""

import numpy as np

from heat3d_ext_deadlock import level
from heat3d_ext_deadlock.entities import Entity


def _gl(game_points):
    """Game units (Z up) -> Source2Viewer's glTF metres (Y up)."""
    g = np.asarray(game_points, dtype=float) * level.INCH
    return np.stack([g[:, 1], g[:, 2], g[:, 0]], axis=1)


def test_frames_round_trip():
    p = np.array([[1.0, 2.0, 3.0]])
    assert np.allclose(level.to_game(_gl(p)), p)
    assert np.allclose(level.to_viewer(p), [[1.0, 3.0, -2.0]])


def test_surface_of():
    assert level.surface_of("physics_group_foliage") == "world"
    assert level.surface_of("Camera_Can_Pass_Through_solid_foliage") == "props"
    assert level.surface_of("Citadel_Foliage") == "foliage"
    assert level.surface_of("window_glass") == "glass"
    assert level.surface_of("playerclip") is None
    assert level.surface_of("sky") is None


def test_build_sorts_ground_and_walls():
    floor = _gl([[0, 0, 0], [100, 0, 0], [0, 100, 0]])
    wall = _gl([[0, 0, 0], [100, 0, 0], [0, 0, 100]])
    far = _gl([[50000, 0, 0], [50100, 0, 0], [50000, 100, 0]])
    clip = _gl([[0, 0, 0], [10, 0, 0], [0, 10, 0]])
    tri = np.array([[0, 1, 2]])
    shrine = (np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0]], dtype=float), tri)
    ents = [Entity("destroyable_building", "models/npc/shrine_amber.vmdl", (500.0, 0.0, 0.0)),
            Entity("destroyable_building", "models/missing.vmdl", (0.0, 0.0, 0.0))]
    lv = level.build([("physics_group_foliage", floor, tri), ("physics_group_foliage", wall, tri),
                      ("physics_group_foliage", far, tri), ("playerclip", clip, tri)],
                     ents, {"models/npc/shrine_amber.vmdl": shrine})
    names = [n for n, _, _ in lv.parts]
    assert names == ["ground:world", "structure:shrine", "structure:world"]
    assert lv.buildings == 1 and lv.missing == ["models/missing.vmdl"]
    ground = dict((n, p) for n, p, _ in lv.parts)["ground:world"]
    # Viewer frame: up is the second axis.
    assert np.allclose(ground[:, 1], 0.0)
    shrine_points = dict((n, p) for n, p, _ in lv.parts)["structure:shrine"]
    assert shrine_points[:, 0].min() == 500.0


def test_cluster_merges_close_points():
    p = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [100, 0, 0], [0, 100, 0]], dtype=float)
    t = np.array([[0, 1, 2], [0, 3, 4]])
    cp, ct = level.cluster(p, t, 8.0)
    assert len(ct) == 1 and len(cp) == 3
    assert level.cluster(p, t, 0)[1] is t


def test_only_the_match_map_is_cut_to_the_play_area():
    """The hideout's rooms lie outside midtown's play area: a map other than dl_midtown is kept whole."""
    far = _gl([[50000, 0, 0], [50100, 0, 0], [50000, 100, 0]])
    tri = np.array([[0, 1, 2]])
    assert level.build([("physics_group_foliage", far, tri)], [], {}).parts == []
    kept = level.build([("physics_group_foliage", far, tri)], [], {}, clip=False).parts
    assert [n for n, _, _ in kept] == ["ground:world"]
    assert "dl_midtown" in level.PLAY_AREA_MAPS and "dl_hideout" not in level.PLAY_AREA_MAPS
