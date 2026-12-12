"""
Do a converted demo's heroes stand on the level? A check without the viewer:

    python tools/check_alignment.py <map>.glb <match>.parquet [--samples 20000]

The level (`heat3d-deadlock level`) is in the viewer's frame (X, Z up, -Y);
the table holds game units. For a spread of hero samples (alive, on the
position rows) it looks straight down from each hero's feet for the level's
surfaces and reports:

- `onGround`: a surface 0..48 units below the feet (standing or stepping),
- `airborne`: the nearest surface below is further down (jumps, zip lines, dashes),
- `belowEverything`: no surface below at all, or the feet are more than
  48 units under the nearest surface above with none below (in a wall or
  under the map: a wrong origin or axis),
- `outside`: beyond the level's bounds.

Exit status 0 when `onGround` >= 60 % and `belowEverything` <= 2 %, else 1:
a demo whose cell origin or axes were wrong puts nearly every hero in the
air or under the map.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from heat3d_ext_deadlock import glb  # noqa: E402

CELL = 128.0
STAND = 48.0


def level_triangles(path: Path) -> np.ndarray:
    """Every triangle of the level in game units: (n, 3, 3)."""
    doc, blob = glb.read(path)
    out = []
    for _name, p, t in glb.meshes(doc, blob):
        game = np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1)
        out.append(game[t])
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


class Grid:
    """Triangles binned by their xy bounds into CELL-sized squares."""

    def __init__(self, tris: np.ndarray) -> None:
        self.tris = tris
        lo = tris[:, :, :2].min(axis=1)
        hi = tris[:, :, :2].max(axis=1)
        self.origin = lo.min(axis=0)
        self.top = hi.max(axis=0)
        a = np.floor((lo - self.origin) / CELL).astype(np.int64)
        b = np.floor((hi - self.origin) / CELL).astype(np.int64)
        nx = b[:, 0] - a[:, 0] + 1
        ny = b[:, 1] - a[:, 1] + 1
        total = nx * ny
        ids = np.repeat(np.arange(len(tris)), total)
        k = np.arange(int(total.sum())) - np.repeat(np.cumsum(total) - total, total)
        cx = a[ids, 0] + k % nx[ids]
        cy = a[ids, 1] + k // nx[ids]
        keys = cx * 1_000_003 + cy
        order = np.argsort(keys, kind="stable")
        keys, ids = keys[order], ids[order]
        uniq, start = np.unique(keys, return_index=True)
        end = np.r_[start[1:], len(keys)]
        self.cells_np = {int(u): ids[s:e] for u, s, e in zip(uniq.tolist(), start.tolist(), end.tolist())}

    def heights(self, x: float, y: float) -> np.ndarray:
        """The heights of every surface straight above or below (x, y)."""
        k = int((x - self.origin[0]) // CELL) * 1_000_003 + int((y - self.origin[1]) // CELL)
        idx = self.cells_np.get(k)
        if idx is None:
            return np.zeros(0)
        t = self.tris[idx]
        a, b, c = t[:, 0], t[:, 1], t[:, 2]
        v0 = b[:, :2] - a[:, :2]
        v1 = c[:, :2] - a[:, :2]
        v2 = np.array([x, y]) - a[:, :2]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        ok = np.abs(den) > 1e-9
        den = np.where(ok, den, 1.0)
        v = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        w = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        u = 1 - v - w
        inside = ok & (u >= -1e-6) & (v >= -1e-6) & (w >= -1e-6)
        z = u * a[:, 2] + v * b[:, 2] + w * c[:, 2]
        return z[inside]


def check(level: Path, table: Path, samples: int = 20000, seed: int = 1) -> dict:
    import pyarrow.parquet as pq

    t = pq.read_table(table, columns=["event", "x", "y", "z", "life"]).to_pandas()
    t = t[(t["event"] == "position") & (t["life"] == 1)].dropna(subset=["x", "y", "z"])
    if len(t) > samples:
        t = t.sample(samples, random_state=seed)
    grid = Grid(level_triangles(level))
    counts = {"onGround": 0, "airborne": 0, "belowEverything": 0, "outside": 0}
    gaps = []
    for x, y, z in t[["x", "y", "z"]].itertuples(index=False):
        if not (grid.origin[0] <= x <= grid.top[0] and grid.origin[1] <= y <= grid.top[1]):
            counts["outside"] += 1
            continue
        h = grid.heights(x, y)
        below = h[h <= z + 8.0]
        if len(below):
            gap = z - below.max()
            gaps.append(gap)
            counts["onGround" if gap <= STAND else "airborne"] += 1
        else:
            counts["belowEverything"] += 1
    n = max(1, sum(counts.values()))
    out = {k: round(v / n, 4) for k, v in counts.items()}
    out["samples"] = n
    if gaps:
        g = np.array(gaps)
        out["gapMedian"] = round(float(np.median(g)), 1)
        out["gapP90"] = round(float(np.percentile(g, 90)), 1)
    out["ok"] = out["onGround"] >= 0.60 and out["belowEverything"] <= 0.02
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("level", type=Path)
    ap.add_argument("table", type=Path)
    ap.add_argument("--samples", type=int, default=20000)
    a = ap.parse_args(argv)
    r = check(a.level, a.table, a.samples)
    print(json.dumps(r))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
