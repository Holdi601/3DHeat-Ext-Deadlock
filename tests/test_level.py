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


def test_the_world_in_its_textures_in_the_viewer_frame_and_clipped(monkeypatch):
    from heat3d_ext_deadlock import level, s2tex

    inch = level.INCH
    # Source2Viewer's glTF frame (metres, Y up): two triangles, one in the play area and one far out in the skybox.
    near = np.array([[0, 0, 0], [0, 0, 100 * inch], [100 * inch, 0, 0]], np.float32)
    far = near + np.float32([0, 0, 50_000 * inch])
    piece = s2tex.Piece()
    pos = np.concatenate([near, far])
    piece.add(pos, np.array([[0, 1, 2], [3, 4, 5]]), np.zeros((6, 2), np.float32), np.ones((6, 3), np.float32))
    look = s2tex.Look(name="concrete", image=0)
    seen = {}

    def parts(doc, blob, images, ground, skip_node=None, stats=None, tint=None):
        seen["sky"] = skip_node("skybox_tower") is not None and skip_node("street_01") is None
        return {("ground", "k"): piece}, {"k": look}

    monkeypatch.setattr(s2tex, "world_parts", parts)
    monkeypatch.setattr(s2tex, "thin", lambda pieces, looks, stats=None: pieces)
    out = level.world_level({}, b"", None, clip=True)
    assert seen["sky"]
    assert len(out) == 1
    cls, lk, p, t, uv, col = out[0]
    assert cls == "ground" and lk is look and len(t) == 1
    # Game units in the viewer's frame (X, Z, -Y): the glTF x (game Y) is the viewer's -z.
    np.testing.assert_allclose(p[t[0]][2], [0, 0, -100], atol=1e-3)
    assert len(level.world_level({}, b"", None, clip=False)[0][3]) == 2


def test_a_gltf_with_its_buffers_in_files_reads_like_a_glb(tmp_path):
    import json

    from heat3d_ext_deadlock import glb

    a = np.arange(9, dtype=np.float32).reshape(3, 3)
    b = np.array([[0, 1, 2]], np.uint32)
    (tmp_path / "w 0.bin").write_bytes(b"\0" * 4 + a.tobytes()[:30])  # an odd length: the next buffer is aligned
    (tmp_path / "w_1.bin").write_bytes(b.tobytes() + a.tobytes())
    doc = {"buffers": [{"uri": "w%200.bin", "byteLength": 34}, {"uri": "w_1.bin", "byteLength": 48}],
           "bufferViews": [{"buffer": 1, "byteOffset": 0, "byteLength": 12}, {"buffer": 1, "byteOffset": 12, "byteLength": 36}],
           "accessors": [{"bufferView": 0, "componentType": 5125, "count": 3, "type": "SCALAR"},
                         {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC3"}]}
    (tmp_path / "world.gltf").write_text(json.dumps(doc), encoding="utf-8")
    doc, blob = glb.read(tmp_path / "world.gltf")
    np.testing.assert_array_equal(glb._accessor(doc, blob, 1), a)
    np.testing.assert_array_equal(glb._accessor(doc, blob, 0).ravel(), [0, 1, 2])


NODE_TEXT = """{
	m_sceneObjects =
	[
		{
			m_vTintColor = [ 0.5, 1.0, 1.0, 1.0 ]
			m_renderableModel = resource:"maps/m/worldnodes/n0_lamp.vmdl"
		},
		{
			m_vTintColor = [ 0.5, 1.0, 1.0, 1.0 ]
			m_renderableModel = resource:"maps/m/worldnodes/n0_lamp.vmdl"
		},
		{
			m_vTintColor = [ 1.0, 1.0, 1.0, 1.0 ]
			m_renderableModel = resource:"maps/m/worldnodes/n0_crate.vmdl"
		},
		{
			m_vTintColor = [ 0.2, 0.2, 0.2, 1.0 ]
			m_renderableModel = resource:"maps/m/worldnodes/n0_crate.vmdl"
		},
	]
	m_aggregateSceneObjects =
	[
		{
			m_aggregateMeshes =
			[
				{
					m_nDrawCallIndex = 0
					m_vTintColor = [ 255, 0, 0 ]
				},
				{
					m_nDrawCallIndex = 1
					m_vTintColor = [ 0, 255, 51 ]
				},
			]
			m_renderableModel = resource:"maps/m/worldnodes/N0_Agg_Leaves_0.vmdl"
		},
	]
}"""


def test_world_node_tints_are_read_per_draw_call_and_per_object():
    from types import SimpleNamespace

    aggregates, objects = level.parse_tints(NODE_TEXT)
    assert aggregates == {"n0_agg_leaves_0": {0: (1.0, 0.0, 0.0), 1: (0.0, 1.0, 0.2)}}
    assert objects["n0_lamp"] == [(0.5, 1.0, 1.0)] * 2
    tint = level.tint_lookup(aggregates, objects)
    prim = lambda mesh, node, i: SimpleNamespace(mesh=mesh, node=node, index=i)  # noqa: E731
    assert tint(prim("n0_agg_leaves_0.meshset_0", "x", 1)) == (0.0, 1.0, 0.2)
    # The world export writes each draw call of an aggregate as a mesh of its own, numbered from 1.
    assert tint(prim("N0_Agg_Leaves_0_fragment2", "N0_Agg_Leaves_0_fragment2", 0)) == (0.0, 1.0, 0.2)
    assert tint(prim("n0_agg_leaves_0_fragment1", "", 0)) == (1.0, 0.0, 0.0)
    assert tint(prim("other", "N0_Agg_Leaves_0", 0)) == (1.0, 0.0, 0.0)
    assert tint(prim("n0_lamp", "", 3)) == (0.5, 1.0, 1.0)
    # Placed twice in different tints: which copy is which is not known, so neither is tinted.
    assert tint(prim("n0_crate", "", 0)) is None


def test_a_map_tint_rides_in_the_vertices_and_the_image_stays_one():
    from heat3d_ext_deadlock import s2tex

    look = s2tex.Look(name="leaves", image=1, color=(0.4, 0.5, 0.3), alpha="MASK",
                      made=(("leaves.vtex", None, True, 0.4, None), (1.0, 1.0, 0.5)))
    cache: dict = {}
    a = s2tex.vertex_tinted(look, cache)
    assert s2tex.vertex_tinted(look, cache) is a and len(cache) == 1
    # The same image, named apart from the untinted parts (whose vertex colour is the image's average).
    assert a.image == 1 and a.tint_vertex and not look.tint_vertex and a.name == "leaves tinted" and a.alpha == "MASK"
    assert s2tex._untinted("leaves tinted@1/MASK") == s2tex._untinted("leaves@1/MASK") == "leaves/MASK"


def test_a_vertex_tinted_material_says_so_and_an_untextured_one_does_not():
    from heat3d_ext_deadlock import s2tex

    class Images:
        blobs = {1: (b"\x89PNG", "image/png")}

    w = s2tex.Writer("test")
    plain = s2tex.Look(name="wall", image=1)
    tinted = s2tex.vertex_tinted(plain, {})
    flat = s2tex.Look(name="paint", color=(0.5, 0.5, 0.5), tint_vertex=True)
    mats = [w.materials[w.material(lk, Images())] for lk in (plain, tinted, flat)]
    assert [bool((m.get("extras") or {}).get("tintByVertexColor")) for m in mats] == [False, True, False]
    assert mats[0] is not mats[1]


def test_a_material_split_by_tint_is_thinned_as_one():
    from heat3d_ext_deadlock import s2tex

    def cards(n, x0):
        # n separate triangles (leaf cards): thinning keeps an even pick of them.
        base = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
        pos = np.concatenate([base + np.float32([x0 + 2 * i, 0, 0]) for i in range(n)])
        tris = np.arange(3 * n).reshape(-1, 3)
        return pos, tris

    looks, pieces = {}, {}
    for k, tint in enumerate(("405038", "485c24")):
        key = f"leaves tint {tint}@{k + 1}/MASK"
        looks[key] = s2tex.Look(name=f"leaves tint {tint}", image=k + 1, alpha="MASK")
        piece = s2tex.Piece()
        pos, tris = cards(15_000, 100_000 * k)
        piece.add(pos, tris, np.zeros((len(pos), 2), np.float32), np.ones((len(pos), 3), np.float32))
        pieces[("structure", key)] = piece
    # Each tint alone is under THIN_MIN; together they are the level's biggest material and lose their share.
    out = s2tex.thin(pieces, looks, budget=15_000)
    kept = [sum(len(t) for t in p.triangles) for p in out.values()]
    assert all(6_000 <= n <= 9_000 for n in kept), kept
