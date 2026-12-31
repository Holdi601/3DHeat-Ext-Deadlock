"""s2tex: Source 2 materials as base-colour textures, on synthetic exports (no game files)."""

import numpy as np
import pytest

from heat3d_ext_deadlock import s2tex

PIL = pytest.importorskip("PIL.Image")


def png(folder, stem, rgba):
    PIL.fromarray(np.asarray(rgba, np.uint8), "RGBA").save(folder / f"{stem}.png")


def solid(colour, alpha=255, size=8):
    a = np.zeros((size, size, 4), np.uint8)
    a[..., :3] = colour
    a[..., 3] = alpha
    return a


def test_a_tint_mask_whose_alpha_is_zero_keeps_its_weight_when_resized(tmp_path):
    # The tint mask's alpha is not opacity: Pillow alone would weight its red (the tint weight) by it, to 0.
    png(tmp_path, "colour", solid((200, 200, 200), size=16))
    png(tmp_path, "mask", solid((255, 255, 255), alpha=0, size=32))
    images = s2tex.Images(tmp_path)
    _, avg = images.make("colour.vtex", tint=(0.5, 0.5, 0.5), mask="mask.vtex")
    assert abs(avg[0] * 255 - 100) <= 2


def test_a_primitive_carries_only_the_vertices_it_uses():
    # A big map's primitives share buffers of 250,000 vertices each; all of them per primitive took dl_midtown 45 minutes.
    n = 1000
    pos = np.stack([np.arange(n), np.zeros(n), np.arange(n) % 7], 1).astype("<f4")
    uv = np.stack([np.arange(n) / n, np.zeros(n)], 1).astype("<f4")
    tri = np.array([10, 900, 11, 11, 900, 12], "<u4")
    blob = pos.tobytes() + uv.tobytes() + tri.tobytes()
    views = [(0, 12 * n), (12 * n, 8 * n), (20 * n, 24)]
    doc = {
        "nodes": [{"name": "a", "mesh": 0}], "scenes": [{"nodes": [0]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2}]}],
        "bufferViews": [{"buffer": 0, "byteOffset": o, "byteLength": size} for o, size in views],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": n, "type": "VEC3"},
                      {"bufferView": 1, "componentType": 5126, "count": n, "type": "VEC2"},
                      {"bufferView": 2, "componentType": 5125, "count": 6, "type": "SCALAR"}],
    }
    [p] = s2tex.prims(doc, blob)
    assert len(p.positions) == len(p.uv) == 4
    assert np.array_equal(p.positions[p.triangles.ravel()], pos[tri])
    assert np.array_equal(p.uv[p.triangles.ravel()], uv[tri])
