"""
A small portrait of a unit, drawn here from the model file just written: head and shoulders from ahead and a little to
the side, in the model's own colours, on a transparent ground. The viewer shows it where the figure is too small to be
told. No graphics card is used.
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np

from . import glb

SIDE = 128
#: Drawn this much larger and scaled down.
FINE = 2


def _triangles(doc: dict, blob: bytes, lod: str = "lod0"):
    """The level's triangles: corners (n, 3, 3), texture coordinates (n, 3, 2), colour (n, 3), image index (n,)."""
    from PIL import Image

    images: dict[int, np.ndarray] = {}

    def image(i: int) -> np.ndarray:
        if i not in images:
            v = doc["bufferViews"][doc["images"][i]["bufferView"]]
            raw = blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]
            images[i] = np.asarray(Image.open(io.BytesIO(raw)).convert("RGBA"))
        return images[i]

    nodes = doc["nodes"]
    top = next(n for n in nodes if n.get("name") == lod)
    pos, uv, col, img = [], [], [], []
    for c in top.get("children", []):
        if "mesh" not in nodes[c]:
            continue
        for p in doc["meshes"][nodes[c]["mesh"]]["primitives"]:
            at = p["attributes"]
            t = glb._accessor(doc, blob, p["indices"]).reshape(-1, 3).astype(np.int64)
            pos.append(glb._accessor(doc, blob, at["POSITION"]).astype(float)[t])
            slot = ((doc.get("materials") or [{}])[p.get("material", 0)].get("pbrMetallicRoughness") or {}).get("baseColorTexture")
            k = -1
            if slot is not None and "TEXCOORD_0" in at:
                k = doc["textures"][slot["index"]]["source"]
                image(k)
                uv.append(glb._accessor(doc, blob, at["TEXCOORD_0"]).astype(float)[t])
            else:
                uv.append(np.zeros((len(t), 3, 2)))
            if "COLOR_0" in at:
                col.append(glb._accessor(doc, blob, at["COLOR_0"]).astype(float)[t[:, 0], :3] / 255)
            else:
                col.append(np.full((len(t), 3), 0.7))
            img.append(np.full(len(t), k))
    if not pos:
        raise ValueError("nothing to draw")
    return np.concatenate(pos), np.concatenate(uv), np.concatenate(col), np.concatenate(img), images


def frame(box, head) -> tuple[np.ndarray, float]:
    """What the picture shows: its centre and its width (m). Head and shoulders where the head is known, else all."""
    lo, hi = np.array(box[:3], float), np.array(box[3:], float)
    size = hi - lo
    if head is None:
        return (lo + hi) / 2, float(max(size[1], np.hypot(size[0], size[2]) * 0.8)) * 1.05
    h = np.array(head, float)
    span = max(0.42 * size[1], 0.28 * float(size.max()))
    return h - [0, 0.12 * span, 0], float(span)


#: Colours of a portrait that differ less than this (of 255, brightness left out) are nearly one colour.
ONE_COLOUR = 12.0


def spread(rgba: np.ndarray) -> float:
    """How much the colours of a picture's drawn part differ, brightness left out: 0 for shades of one grey."""
    c = rgba.reshape(-1, 4).astype(float)
    c = c[c[:, 3] > 127, :3]
    if not len(c):
        return 0.0
    diff = np.c_[c[:, 0] - c[:, 1], 0.5 * (c[:, 0] + c[:, 1]) - c[:, 2]]
    return float(np.sqrt(diff.var(0).sum()))


def draw(path: Path, out: Path, head=None, side: int = SIDE, yaw: float = 28.0) -> float:
    """The unit file `path` as a picture (`out`: .webp or .png). `head`: the head joint's place, if any. Returns how
    much its colours differ (`spread`)."""
    from PIL import Image

    doc, blob = glb.read(path)
    pos, uv, col, img, images = _triangles(doc, blob)
    box = [*pos.reshape(-1, 3).min(0), *pos.reshape(-1, 3).max(0)]
    centre, span = frame(box, head)
    a = np.radians(yaw)
    ahead = np.array([np.cos(a) * np.cos(0.1), np.sin(0.1), np.sin(a) * np.cos(0.1)])  # from the figure to the eye
    right = np.cross([0, 1.0, 0], ahead)
    right /= np.linalg.norm(right)
    up = np.cross(ahead, right)
    n = side * FINE
    q = pos - centre
    x = (q @ right) / span * n + n / 2
    y = n / 2 - (q @ up) / span * n
    z = q @ ahead
    seen = (x.max(1) > 0) & (x.min(1) < n) & (y.max(1) > 0) & (y.min(1) < n)
    x, y, z, uv, col, img, tri = x[seen], y[seen], z[seen], uv[seen], col[seen], img[seen], pos[seen]
    # Each triangle as evenly spread points, dense enough to leave no gaps; the nearest to the eye wins each pixel.
    edge = np.maximum.reduce([np.hypot(x[:, i] - x[:, j], y[:, i] - y[:, j]) for i, j in ((0, 1), (1, 2), (2, 0))])
    steps = np.clip(np.ceil(edge * 1.5).astype(int), 1, 2 * n)
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    light = 0.55 * right * -0.6 + 0.6 * up + 0.7 * ahead
    light /= np.linalg.norm(light)
    lit = 0.45 + 0.7 * np.abs(normal @ light)
    depth = np.full(n * n, -np.inf)
    rgb = np.zeros((n * n, 3))
    for s in np.unique(steps):
        of = np.nonzero(steps == s)[0]
        i, j = np.meshgrid(np.arange(s + 1), np.arange(s + 1), indexing="ij")
        ok = i + j <= s
        w = np.stack([i[ok], j[ok], s - i[ok] - j[ok]], 1) / s
        for part in np.array_split(of, max(1, len(of) * len(w) // 2_000_000 + 1)):
            px = np.floor(x[part] @ w.T).astype(int)
            py = np.floor(y[part] @ w.T).astype(int)
            pz = z[part] @ w.T
            t = np.broadcast_to(part[:, None], px.shape)
            inside = (px >= 0) & (px < n) & (py >= 0) & (py < n)
            at, pz, t = (py * n + px)[inside], pz[inside], t[inside]
            pu = np.einsum("tkc,pk->tpc", uv[part], w)[inside]
            c, a_ = col[t].copy(), np.ones(len(t))
            for k in np.unique(img[t]):
                if k < 0:
                    continue
                m = img[t] == k
                tex = images[int(k)]
                hh, ww = tex.shape[:2]
                f = pu[m] - np.floor(pu[m])
                got = tex[np.minimum((f[:, 1] * hh).astype(int), hh - 1), np.minimum((f[:, 0] * ww).astype(int), ww - 1)] / 255
                c[m], a_[m] = got[:, :3], got[:, 3]
            hit = (a_ >= 0.3) & (pz > depth[at])
            at, pz, t, c = at[hit], pz[hit], t[hit], c[hit]
            order = np.argsort(pz, kind="stable")  # the nearest is written last
            depth[at[order]] = pz[order]
            rgb[at[order]] = c[order] * lit[t[order], None]
    alpha = np.isfinite(depth).astype(float)
    pic = np.c_[np.clip(rgb, 0, 1), alpha].reshape(n, n, 4)
    pic[..., :3] *= pic[..., 3:]
    small = pic.reshape(side, FINE, side, FINE, 4).mean((1, 3))
    small[..., :3] /= np.maximum(small[..., 3:], 1e-6)
    out.parent.mkdir(parents=True, exist_ok=True)
    im = Image.fromarray((np.clip(small, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA")
    im.save(out, **({"quality": 85, "method": 4} if out.suffix == ".webp" else {}))
    return spread(np.asarray(im))
