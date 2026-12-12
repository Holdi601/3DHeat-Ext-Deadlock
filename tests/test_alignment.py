"""The alignment check (tools/check_alignment.py) on a made-up level: heroes on it pass, heroes off it fail."""

import sys
from pathlib import Path

import numpy as np
import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import check_alignment  # noqa: E402

from heat3d_ext_deadlock import glb  # noqa: E402


def _level(path):
    # A floor 2000 x 2000 at height 100 (game units), written in the viewer's frame (X, Z, -Y).
    game = np.array([[-1000, -1000, 100], [1000, -1000, 100], [1000, 1000, 100], [-1000, 1000, 100]], dtype=float)
    viewer = np.stack([game[:, 0], game[:, 2], -game[:, 1]], axis=1).astype(np.float32)
    glb.write(path, [("ground:world", viewer, np.array([[0, 1, 2], [0, 2, 3]]))])


def _table(path, z, x=None):
    n = 200
    rng = np.random.default_rng(3)
    xs = rng.uniform(-900, 900, n) if x is None else np.full(n, x)
    pq.write_table(pa.table({"event": ["position"] * n, "x": xs, "y": rng.uniform(-900, 900, n),
                             "z": np.full(n, z, dtype=float), "life": np.ones(n, dtype=np.int16)}), path)


def test_heroes_on_the_floor_pass(tmp_path):
    _level(tmp_path / "l.glb")
    _table(tmp_path / "t.parquet", 101.0)
    r = check_alignment.check(tmp_path / "l.glb", tmp_path / "t.parquet")
    assert r["ok"] and r["onGround"] == 1.0 and r["gapMedian"] == pytest.approx(1.0)


def test_heroes_under_the_floor_fail(tmp_path):
    _level(tmp_path / "l.glb")
    _table(tmp_path / "t.parquet", -400.0)
    r = check_alignment.check(tmp_path / "l.glb", tmp_path / "t.parquet")
    assert not r["ok"] and r["belowEverything"] == 1.0


def test_heroes_off_the_map_fail(tmp_path):
    _level(tmp_path / "l.glb")
    _table(tmp_path / "t.parquet", 101.0, x=5000.0)
    r = check_alignment.check(tmp_path / "l.glb", tmp_path / "t.parquet")
    assert not r["ok"] and r["outside"] == 1.0
