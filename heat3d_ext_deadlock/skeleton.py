"""
A figure's skeleton, skin and animation clips for the 3DHeat viewer, from Source2Viewer's glTF exports.

The unit's `.glb` keeps its POSITIONs in the idle pose it is drawn in. Beside them each vertex names its joints
(JOINTS_0, WEIGHTS_0), and one glTF `skin`, shared by all levels of detail and by the weapon, lists the joints: nodes
with the game's own bone names, parents first, a turn into the figure frame (x forward, y up, z right) above them. The
skin's `inverseBindMatrices` belong to the bind pose, `extras.bindToIdle` (an accessor of one matrix per joint, column
by column, in the figure frame) takes a vertex from the bind pose to the idle the file holds.

`<unit>.clips.glb` holds the animations, one per clip name, with the same joints matched by name: translation, rotation
(quaternion) and scale local to the parent, a few keys at a fixed rate. A joint a clip has no keys for stands as its
node does; in a clip marked `layer` in the pack's index (it moves only part of the body) it keeps what it does anyway.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import glb

#: glTF metres (Y up, the model facing +Z) -> the figure frame: a quarter turn about Y.
TURN = np.array([0.0, float(np.sqrt(0.5)), 0.0, float(np.sqrt(0.5))])
#: Keys per second of the clips written.
FPS = 15
#: Joints kept though no vertex hangs on them: where a weapon is held.
HANDS = ("weapon", "attach", "wrist", "hand")
#: Changes below these are no movement (metres, quaternion component, scale factor).
STILL = (2e-4, 5e-4, 1e-3)


def rotation(q: np.ndarray) -> np.ndarray:
    """(..., 3, 3) rotation matrices of (..., 4) quaternions x, y, z, w."""
    q = np.asarray(q, float)
    q = q / np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), 1e-12)
    x, y, z, w = np.moveaxis(q, -1, 0)
    return np.stack([
        np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
        np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
        np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], -2)


def quaternion(m: np.ndarray) -> np.ndarray:
    """The quaternion (x, y, z, w) of a rotation matrix."""
    m = np.asarray(m, float)[:3, :3]
    k = np.array([
        [m[0, 0] - m[1, 1] - m[2, 2], 0, 0, 0],
        [m[1, 0] + m[0, 1], m[1, 1] - m[0, 0] - m[2, 2], 0, 0],
        [m[2, 0] + m[0, 2], m[2, 1] + m[1, 2], m[2, 2] - m[0, 0] - m[1, 1], 0],
        [m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1], m[0, 0] + m[1, 1] + m[2, 2]]]) / 3
    _w, v = np.linalg.eigh(k)  # the lower triangle is read
    q = v[:, -1]
    return q if q[3] >= 0 else -q


def compose(t, r, s) -> np.ndarray:
    """(..., 4, 4) matrices of translations, quaternions and scales."""
    m = rotation(r) * np.asarray(s, float)[..., None, :]
    out = np.zeros((*m.shape[:-2], 4, 4))
    out[..., :3, :3] = m
    out[..., :3, 3] = t
    out[..., 3, 3] = 1
    return out


def decompose(m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Translation, quaternion and scale of a 4x4 matrix without shear."""
    s = np.linalg.norm(m[:3, :3], axis=0)
    if np.linalg.det(m[:3, :3]) < 0:
        s[0] = -s[0]
    return m[:3, 3].copy(), quaternion(m[:3, :3] / np.where(np.abs(s) < 1e-9, 1, s)), s


@dataclass
class Skeleton:
    """Joints, parents first; `local` at rest is the idle the unit is drawn in, `bind` the bind pose's world
    matrices; both in the figure frame at the unit's size (the bones' own axes stay the game's)."""

    names: list[str] = field(default_factory=list)
    parents: list[int] = field(default_factory=list)
    local: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = field(default_factory=list)
    bind: list[np.ndarray] = field(default_factory=list)
    scale: float = 1.0

    def index(self) -> dict[str, int]:
        return {n: i for i, n in enumerate(self.names)}

    def world(self) -> np.ndarray:
        """Each joint's matrix in the idle."""
        out = np.zeros((len(self.names), 4, 4))
        for i, p in enumerate(self.parents):
            m = compose(*self.local[i])
            out[i] = out[p] @ m if p >= 0 else m
        return out

    def add(self, name: str, parent: int, local, bind) -> int:
        self.names.append(name)
        self.parents.append(parent)
        self.local.append(local)
        self.bind.append(bind)
        return len(self.names) - 1


class Export:
    """One glTF export's nodes: names, parents, transforms at rest and in the first frame of an animation."""

    def __init__(self, doc: dict, blob: bytes):
        self.doc, self.blob = doc, blob
        nodes = doc.get("nodes", [])
        self.names = [n.get("name", "") for n in nodes]
        self.parent = [-1] * len(nodes)
        for i, n in enumerate(nodes):
            for c in n.get("children", []):
                self.parent[c] = i
        self.rest = []
        for n in nodes:
            if "matrix" in n:
                self.rest.append(decompose(np.array(n["matrix"], float).reshape(4, 4).T))
            else:
                self.rest.append((np.array(n.get("translation", [0, 0, 0]), float),
                                  np.array(n.get("rotation", [0, 0, 0, 1]), float),
                                  np.array(n.get("scale", [1, 1, 1]), float)))
        self.joints: list[int] = []
        self.bind: dict[int, np.ndarray] = {}
        for skin in doc.get("skins", []):
            ibm = (glb._accessor(doc, blob, skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
                   if "inverseBindMatrices" in skin else None)
            for k, j in enumerate(skin["joints"]):
                if j not in self.bind:
                    self.joints.append(j)
                    self.bind[j] = np.linalg.inv(ibm[k].astype(float)) if ibm is not None else np.eye(4)

    def animation(self, name: str) -> dict | None:
        return next((a for a in self.doc.get("animations", []) if a.get("name", "").lower() == name.lower()), None)

    def sample(self, name: str, fps: float) -> tuple[float, dict[int, list]] | None:
        """An animation as (seconds, node -> [translations, quaternions, scales]) at evenly spaced times (its first
        and last frame among them); None for a part it does not animate."""
        a = self.animation(name)
        if a is None:
            return None
        doc, blob = self.doc, self.blob
        times = {s["input"]: glb._accessor(doc, blob, s["input"]).reshape(-1).astype(float) for s in a["samplers"]}
        seconds = max((float(t[-1]) for t in times.values() if len(t)), default=0.0)
        n = max(1, int(round(seconds * fps)) + 1)
        at = np.linspace(0.0, seconds, n)
        out: dict[int, list] = {}
        for ch in a["channels"]:
            node, path = ch["target"].get("node"), ch["target"].get("path")
            if node is None or path not in ("translation", "rotation", "scale"):
                continue
            s = a["samplers"][ch["sampler"]]
            v = glb._accessor(doc, blob, s["output"])
            if v.dtype.kind == "i":
                v = v / np.iinfo(v.dtype).max
            t, v = times[s["input"]], np.asarray(v, float)
            if len(v) != len(t) or not len(t):
                continue
            out.setdefault(node, [None, None, None])[("translation", "rotation", "scale").index(path)] = _at(
                t, v, at, path == "rotation", s.get("interpolation") == "STEP")
        return seconds, out


def _at(t: np.ndarray, v: np.ndarray, at: np.ndarray, quat: bool, step: bool) -> np.ndarray:
    """Key values `v` at the times `t`, read at the times `at`."""
    if len(t) == 1:
        return v[:1].copy()
    k = np.clip(np.searchsorted(t, at, side="right") - 1, 0, len(t) - 2)
    u = np.clip((at - t[k]) / np.maximum(t[k + 1] - t[k], 1e-9), 0, 1)[:, None]
    if step:
        return np.where(u >= 1, v[k + 1], v[k])
    a, b = v[k], v[k + 1]
    if not quat:
        return a + (b - a) * u
    dot = (a * b).sum(1, keepdims=True)
    b = np.where(dot < 0, -b, b)
    ang = np.arccos(np.clip(np.abs(dot), 0, 1))
    sin = np.sin(ang)
    near = sin < 1e-4
    wa = np.where(near, 1 - u, np.sin((1 - u) * ang) / np.where(near, 1, sin))
    wb = np.where(near, u, np.sin(u * ang) / np.where(near, 1, sin))
    q = a * wa + b * wb
    return q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)


def _figure_bind(world: np.ndarray, scale: float) -> np.ndarray:
    """A bone's world matrix in glTF metres -> the figure frame at the unit's size, the bone's axes kept."""
    m = np.asarray(world, float).copy()
    m[:3, 3] *= scale
    turn = np.eye(4)
    turn[:3, :3] = rotation(TURN)
    return turn @ m


def skeleton(body: Export, idle: dict[int, list] | None, scale: float) -> tuple[Skeleton, dict[int, int]]:
    """The body's joints with everything above them, in the idle's first frame (`idle`: `Export.sample`'s nodes; None:
    as the file stands); also node -> joint."""
    keep: set[int] = set()
    for j in body.joints:
        while j >= 0 and j not in keep:
            keep.add(j)
            j = body.parent[j]
    sk = Skeleton(scale=scale)
    sk.add("figure", -1, (np.zeros(3), TURN.copy(), np.ones(3)), _figure_bind(np.eye(4), scale))
    of: dict[int, int] = {}

    def visit(i: int) -> int:
        if i in of:
            return of[i]
        p = visit(body.parent[i]) if body.parent[i] in keep else 0
        t, r, s = _first(body, idle, i)
        up = body.bind.get(i)
        world = _figure_bind(up, scale) if up is not None else sk.bind[p] @ compose(body.rest[i][0] * scale, *body.rest[i][1:])
        of[i] = sk.add(body.names[i], p, (t * scale, r, s), world)
        return of[i]

    for i in sorted(keep):
        visit(i)
    return sk, of


#: The game hides a part of a model by scaling its joint to nothing. In the idle such a joint keeps this much of its size:
#: too small to see, and the way back to the bind pose (which the viewer goes) still exists.
LEAST_SCALE = 0.01


def seen(s: np.ndarray) -> np.ndarray:
    """A joint's scale with no axis at nothing."""
    s = np.asarray(s, float)
    return np.where(np.abs(s) < LEAST_SCALE, np.where(s < 0, -LEAST_SCALE, LEAST_SCALE), s)


def _first(e: Export, idle: dict[int, list] | None, i: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    got = (idle or {}).get(i, [None, None, None])
    t, r, s = ((g[0] if g is not None else r).copy() for g, r in zip(got, e.rest[i]))
    return t, r, seen(s)


def add_item(sk: Skeleton, item: Export, idle: dict[int, list] | None) -> dict[int, int]:
    """An item's own joints hung on the body's bones it shares by name (the game merges the two the same way);
    returns the item's node -> joint."""
    have = sk.index()
    of: dict[int, int] = {}

    def visit(i: int) -> int:
        if i in of:
            return of[i]
        name = item.names[i]
        if name in have:
            of[i] = have[name]
            return of[i]
        p = item.parent[i]
        under = visit(p) if p >= 0 and (p in item.bind or item.names[p] in have) else 0
        t, r, s = _first(item, idle, i)
        # Its place on its parent, in the bind pose the body and the item share.
        near = compose(item.rest[i][0] * sk.scale, *item.rest[i][1:])
        up = _figure_bind(item.bind[i], sk.scale) if i in item.bind else sk.bind[under] @ near
        of[i] = sk.add(name, under, (t * sk.scale, r, s), up)
        have[name] = of[i]
        return of[i]

    for j in item.joints:
        visit(j)
    return of


def mixed(raw: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """At most four joints a vertex, the heaviest, their weights adding up to 1 (a vertex with none: its first)."""
    w = np.asarray(weights, float)
    j = np.asarray(raw, np.int64)
    if w.shape[1] < 4:
        w = np.pad(w, ((0, 0), (0, 4 - w.shape[1])))
        j = np.pad(j, ((0, 0), (0, 4 - j.shape[1])))
    order = np.argsort(-w, axis=1, kind="stable")[:, :4]
    w = np.take_along_axis(w, order, 1)
    j = np.take_along_axis(j, order, 1)
    total = w.sum(1, keepdims=True)
    w = np.where(total > 1e-9, w / np.maximum(total, 1e-9), np.array([[1.0, 0, 0, 0]]))
    return np.where(w > 0, j, 0), w


def skinned(sk: Skeleton, bind_pos: np.ndarray, joints: np.ndarray, weights: np.ndarray, world: np.ndarray | None = None
            ) -> np.ndarray:
    """Bind-pose vertices (figure frame) moved by the skeleton (`world`; its idle without)."""
    m = (sk.world() if world is None else world) @ np.linalg.inv(np.stack(sk.bind))
    h = np.c_[bind_pos, np.ones(len(bind_pos))]
    return np.einsum("nk,nkij,nj->ni", weights, m[joints], h)[:, :3]


class Skin:
    """The vertices of a unit's own levels of detail with their joints, and what a written level takes from them."""

    def __init__(self, sk: Skeleton):
        self.sk = sk
        self.levels: dict[tuple[int, str], list] = {}
        self._trees: dict = {}

    def add(self, level: int, piece: str, pos: np.ndarray, tris: np.ndarray, joints: np.ndarray, weights: np.ndarray) -> None:
        """Vertices of the unit's level `level` in its idle pose, of its body (`piece` "") or weapon."""
        if not len(tris):
            return
        j, w = mixed(joints, weights)
        self.levels.setdefault((level, piece), []).append((np.asarray(pos, float), np.asarray(tris, np.int64), j, w))

    def _tree(self, level: int, piece: str):
        key = (level, piece)
        if key not in self._trees:
            from scipy.spatial import cKDTree

            got = self.levels.get(key) or [x for (k, p), xs in sorted(self.levels.items()) if p == piece for x in xs]
            if not got:
                return None
            pos = np.concatenate([g[0] for g in got])
            nrm = np.concatenate([normals(g[0], g[1]) for g in got])
            self._trees[key] = (cKDTree(pos), nrm, np.concatenate([g[2] for g in got]), np.concatenate([g[3] for g in got]))
        return self._trees[key]

    def of(self, level: int, piece: str, pos: np.ndarray, tris: np.ndarray, exact: bool) -> tuple[np.ndarray, np.ndarray]:
        """The joints and weights of a written mesh's vertices: the same vertex's of the level it was made from, or,
        where the mesh was simplified, the nearest one's whose surface looks the same way (not the thigh's for a hand
        that hangs beside it)."""
        got = self._tree(level, piece)
        if got is None:
            return np.zeros((len(pos), 4), np.int64), np.tile([1.0, 0, 0, 0], (len(pos), 1))
        tree, nrm, j, w = got
        if exact:
            _, i = tree.query(np.asarray(pos, float))
            return j[i], w[i]
        k = min(12, len(nrm))
        d, i = tree.query(np.asarray(pos, float), k=k)
        d, i = d.reshape(len(pos), k), i.reshape(len(pos), k)
        n = normals(np.asarray(pos, float), tris)
        off = np.einsum("nj,nkj->nk", n, nrm[i]) < 0
        best = np.argmin(d + np.where(off, 1e3, 0), axis=1)
        i = i[np.arange(len(pos)), best]
        return j[i], w[i]

    def used(self) -> set[int]:
        out: set[int] = set()
        for xs in self.levels.values():
            for _p, _t, j, w in xs:
                out |= set(np.unique(j[w > 0]).tolist())
        return out


def normals(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    v, f = np.asarray(v, float), np.asarray(f, np.int64)[:, :3]
    c = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    out = np.zeros((len(v), 3))
    for k in range(3):
        np.add.at(out, f[:, k], c)
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)


def kept_joints(sk: Skeleton, used: set[int]) -> list[int]:
    """The joints a unit needs: those its vertices hang on, where a weapon is held, and everything above them."""
    keep: set[int] = set()
    hold = {i for i, n in enumerate(sk.names) if any(h in n.lower() for h in HANDS)
            and not any(x in n.lower() for x in ("ik", "twist", "helper"))}
    for i in used | hold:
        while i >= 0 and i not in keep:
            keep.add(i)
            i = sk.parents[i]
    return sorted(keep)  # parents come before their children


def bytes_of_weights(w: np.ndarray) -> np.ndarray:
    """Weights as bytes adding up to 255 for every vertex (the remainder goes to those cut off the most)."""
    x = np.asarray(w, float) * 255
    b = np.floor(x)
    miss = (255 - b.sum(1)).astype(int)
    order = np.argsort(-(x - b), axis=1, kind="stable")
    add = np.arange(w.shape[1])[None, :] < miss[:, None]
    np.put_along_axis(b, order, np.take_along_axis(b, order, 1) + add, 1)
    return b.astype(np.uint8)


def _nodes(sk: Skeleton, joints: list[int], base: int) -> list[dict]:
    new = {j: base + k for k, j in enumerate(joints)}
    out = []
    for j in joints:
        t, r, s = sk.local[j]
        n: dict = {"name": sk.names[j], "translation": [round(float(x), 6) for x in t],
                   "rotation": [round(float(x), 7) for x in r]}
        if np.abs(s - 1).max() > STILL[2]:
            n["scale"] = [round(float(x), 6) for x in s]
        kids = [new[c] for c in joints if sk.parents[c] == j]
        if kids:
            n["children"] = kids
        out.append(n)
    return out


def write_skin(gltf: dict, b, sk: Skeleton, skin: Skin, meshes: list[tuple[dict, int, str, bool]]) -> list[int]:
    """
    Puts the skeleton and the skin into a unit's glTF under construction (`b`: its binary part, `add(bytes, target)`,
    `accessors`, `chunks`). `meshes`: (mesh, the level of the unit's own it was made from, piece, exact) for every
    mesh to skin. Returns the joints kept, as numbers of `sk`.
    """
    joints = kept_joints(sk, skin.used())
    new = np.zeros(len(sk.names), np.int64)
    new[joints] = np.arange(len(joints))

    def acc(raw: np.ndarray, kind: str, comp: int, target: int, normalized: bool = False) -> int:
        a = {"bufferView": b.add(np.ascontiguousarray(raw).tobytes(), target), "componentType": comp, "count": len(raw),
             "type": kind}
        if normalized:
            a["normalized"] = True
        b.accessors.append(a)
        return len(b.accessors) - 1

    done: dict[int, tuple[int, int]] = {}
    for mesh, level, piece, exact in meshes:
        for prim in mesh["primitives"]:
            pa = prim["attributes"]["POSITION"]
            if pa not in done:
                pos = np.frombuffer(b.chunks_of(b.accessors[pa]["bufferView"]), np.float32).reshape(-1, 3)
                ia = b.accessors[prim["indices"]]
                tri = np.frombuffer(b.chunks_of(ia["bufferView"]), np.uint16 if ia["componentType"] == 5123 else np.uint32)
                j, w = skin.of(level, piece, pos, tri.reshape(-1, 3), exact)
                w8 = bytes_of_weights(w)
                done[pa] = (acc(np.where(w8 > 0, new[j], 0).astype(np.uint16), "VEC4", 5123, 34962),
                            acc(w8, "VEC4", 5121, 34962, True))
            prim["attributes"]["JOINTS_0"], prim["attributes"]["WEIGHTS_0"] = done[pa]
    bind = np.stack([sk.bind[j] for j in joints])
    inv = np.linalg.inv(bind)
    idle = sk.world()[joints] @ inv
    base = len(gltf["nodes"])
    gltf["nodes"] += _nodes(sk, joints, base)
    gltf["nodes"][0].setdefault("children", []).append(base)
    gltf["skins"] = [{
        "joints": [base + k for k in range(len(joints))], "skeleton": base,
        "inverseBindMatrices": acc(inv.transpose(0, 2, 1).astype(np.float32).reshape(-1, 16), "MAT4", 5126, 0),
        "extras": {"bindToIdle": acc(idle.transpose(0, 2, 1).astype(np.float32).reshape(-1, 16), "MAT4", 5126, 0),
                   "matrices": "column-major, figure frame (x forward, y up, z right)", "positions": "idle"}}]
    of = {id(m) for m, *_ in meshes}
    for n in gltf["nodes"]:
        if "mesh" in n and id(gltf["meshes"][n["mesh"]]) in of:
            n["skin"] = 0
    return joints


@dataclass
class Clip:
    """One animation: its length, and per joint of the skeleton its keys [translations, quaternions, scales] (None or
    a single key: it does not move)."""

    seconds: float
    tracks: dict[int, list]
    loop: bool = False
    event_at: float | None = None
    #: The joints it moves when it moves only part of the body (`weight_list_name` in the game's model); None: all.
    only: set[int] | None = None
    #: How fast the animation walks (m/s), taken out of a loop that travels: the viewer moves the figure.
    speed: float | None = None
    #: How a clip that ends a life leaves the body (`ending`) and how far from the unit (m).
    end: str | None = None
    away: float = 0.0


#: A loop that ends this much (m) from where it began travels; less is sway.
TRAVEL = 0.15


def in_place(sk: Skeleton, clip: Clip) -> Clip:
    """A looping clip that travels over the ground (a run) played on the spot, its speed kept: the way from its first
    to its last frame is taken out evenly from the topmost joint that moves."""
    if not clip.loop or clip.seconds <= 0:
        return clip
    world: dict[int, np.ndarray] = {-1: np.eye(4)}
    for j in range(len(sk.names)):  # parents first
        if sk.parents[j] not in world:
            continue  # below a joint that moves
        tr = clip.tracks.get(j, [None, None, None])
        t = tr[0]
        if t is not None and len(t) > 1:
            up = world[sk.parents[j]]
            way = up[:3, :3] @ (t[-1] - t[0])
            way[1] = 0.0
            far = float(np.linalg.norm(way))
            if far > TRAVEL:
                back = np.linalg.solve(up[:3, :3], way)
                tr = [t - np.linspace(0, 1, len(t))[:, None] * back, tr[1], tr[2]]
                clip.tracks = {**clip.tracks, j: tr}
                clip.speed = far / clip.seconds
                return clip
        if all(v is None or len(v) == 1 for v in tr):
            world[j] = world[sk.parents[j]] @ compose(*(v[0] if v is not None else sk.local[j][k] for k, v in enumerate(tr)))
    return clip


def clip_of(sk: Skeleton, sources: list[tuple[Export, dict[int, int], str, bool]], fps: float = FPS) -> Clip | None:
    """The clip of a unit from its models' own animations: (export, node -> joint, animation name, whether the export
    is the body's). An item adds the movement of its own joints only."""
    seconds, tracks, taken = 0.0, {}, set()
    for e, of, name, body in sources:
        got = e.sample(name, fps) if name else None
        if got is None:
            if body:
                return None
            continue
        if body:
            seconds = got[0]
        elif seconds > 0 and abs(got[0] - seconds) > 0.5 / fps:  # an item's own cycle of another length: read in step
            got = (seconds, {n: [None if v is None else _at(np.linspace(0, seconds, len(v)), v,
                                                            np.linspace(0, seconds, int(round(seconds * fps)) + 1), k == 1, False)
                                 if v is not None and len(v) > 1 else v for k, v in enumerate(tr)]
                             for n, tr in got[1].items()})
        for node, tr in got[1].items():
            j = of.get(node)
            if j is None or j in taken:
                continue
            t, r, s = tr
            tracks[j] = [None if t is None else t * sk.scale, r, s]
        taken |= set(of.values())
    return Clip(seconds, tracks)


def at_end(sk: Skeleton, clip: Clip) -> np.ndarray:
    """Each joint's matrix in the clip's last frame."""
    out = np.zeros((len(sk.names), 4, 4))
    for i, p in enumerate(sk.parents):
        tr = clip.tracks.get(i, [None, None, None])
        m = compose(*(sk.local[i][k] if v is None else np.asarray(v[-1], float) for k, v in enumerate(tr)))
        out[i] = out[p] @ m if p >= 0 else m
    return out


#: A body whose top ends above this part of its standing height has not lain down.
ENDS_FLAT = 0.75
#: ... unless it has tipped over by this much (degrees): an insect on its back is as tall as on its feet.
TIPPED = 60.0


def tipped(before: np.ndarray, after: np.ndarray) -> float:
    """How far the same points have tipped over (degrees between their upright before and after)."""
    a, b = before - before.mean(0), after - after.mean(0)
    u, _s, vt = np.linalg.svd(a.T @ b)
    turn = vt.T @ np.diag([1.0, 1.0, np.sign(np.linalg.det(vt.T @ u.T)) or 1.0]) @ u.T
    return float(np.degrees(np.arccos(np.clip(turn[1, 1], -1, 1))))


def ending(sk: Skeleton, skin: "Skin", clip: Clip) -> tuple[str, float]:
    """
    How a death leaves the body, and how far its middle then is from the unit (m):

    - `lies`: on the ground, its top at most ENDS_FLAT of the height it stood at, or tipped over;
    - `stands`: on the ground but upright (the game breaks the model up or fades it: there is no lying pose);
    - `sinks`: its middle is under the ground (the game lets it vanish);
    - `falls`: a unit that flies ends off the ground, or under it, for the game drops it from its own flying height:
      its lowest point belongs on the ground.
    """
    parts = [x for (level, _), xs in sorted(skin.levels.items()) if level == 0 for x in xs]
    move = at_end(sk, clip) @ np.linalg.inv(sk.world())
    idle = np.concatenate([p for p, _t, _j, _w in parts])
    end = np.concatenate([np.einsum("nk,nkij,nj->ni", w, move[j], np.c_[p, np.ones(len(p))])[:, :3]
                          for p, _t, j, w in parts])
    low0, high0 = np.percentile(idle[:, 1], [2, 98])
    low, mid, high = np.percentile(end[:, 1], [2, 50, 98])
    away = float(np.hypot(*np.median(end[:, [0, 2]], axis=0)))
    tall = max(high0 - low0, 1e-6)
    flies = low0 > 0.5 * tall
    if mid < -0.1 * tall:
        return ("falls" if flies else "sinks"), away
    if low > 0.25 * tall:
        return "falls", away
    down = high <= ENDS_FLAT * max(high0, tall) or tipped(idle, end) >= TIPPED
    return ("lies" if down else "stands"), away


def _moves(v: np.ndarray, rest: np.ndarray, tol: float, quat: bool) -> np.ndarray | None:
    """The keys to write: None where the joint stands as its node does, one where it stands otherwise, else all."""
    if quat:
        v = v.copy()
        for k in range(1, len(v)):
            if (v[k] * v[k - 1]).sum() < 0:
                v[k] = -v[k]
        rest = -rest if (v[0] * rest).sum() < 0 else rest
    if np.abs(v - v[0]).max() <= tol:
        return None if np.abs(v[0] - rest).max() <= tol else v[:1]
    return v


def write_clips(path: Path, sk: Skeleton, joints: list[int], clips: dict[str, Clip], generator: str = "") -> int:
    """`<unit>.clips.glb`: the unit's joints as nodes and one animation per clip name. Rotations are 16-bit normalized,
    translations and scales floats; a joint of a part-of-the-body clip always has keys. Returns the file's size."""
    nodes = _nodes(sk, joints, 0)
    chunks: list[bytes] = []
    views: list[dict] = []
    accessors: list[dict] = []
    size = 0

    def acc(a: np.ndarray, kind: str, comp: int, normalized: bool = False, bounds: bool = False) -> int:
        nonlocal size
        raw = np.ascontiguousarray(a).tobytes()
        raw += b"\0" * ((-len(raw)) % 4)
        views.append({"buffer": 0, "byteOffset": size, "byteLength": len(raw)})
        chunks.append(raw)
        size += len(raw)
        e = {"bufferView": len(views) - 1, "componentType": comp, "count": len(a), "type": kind}
        if normalized:
            e["normalized"] = True
        if bounds:
            e["min"], e["max"] = [float(a.min())], [float(a.max())]
        accessors.append(e)
        return len(accessors) - 1

    animations = []
    written: dict[int, dict] = {}
    inputs: dict[tuple[int, float], int] = {}

    def times(n: int, seconds: float) -> int:
        key = (n, round(seconds, 4) if n > 1 else 0.0)
        if key not in inputs:
            inputs[key] = acc(np.linspace(0, key[1], n).astype(np.float32), "SCALAR", 5126, bounds=True)
        return inputs[key]

    for name, clip in clips.items():
        if id(clip) not in written:  # two abilities that play one animation share it
            channels, samplers = [], []
            for node, j in enumerate(joints):
                if clip.only is not None and j not in clip.only:
                    continue
                tr = clip.tracks.get(j, [None, None, None])
                for k, (what, kind) in enumerate((("translation", "VEC3"), ("rotation", "VEC4"), ("scale", "VEC3"))):
                    rest = sk.local[j][k]
                    v = tr[k] if tr[k] is not None else rest[None, :]
                    keys = _moves(np.asarray(v, float), rest, STILL[k], k == 1)
                    if keys is None:
                        if clip.only is None or k != 1:
                            continue
                        keys = np.asarray(v, float)[:1]
                    if k == 1:
                        keys = keys / np.maximum(np.linalg.norm(keys, axis=1, keepdims=True), 1e-12)
                        out = acc(np.rint(keys * 32767).astype(np.int16), kind, 5122, normalized=True)
                    else:
                        out = acc(keys.astype(np.float32), kind, 5126)
                    samplers.append({"input": times(len(keys), clip.seconds), "output": out, "interpolation": "LINEAR"})
                    channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": what}})
            written[id(clip)] = {"channels": channels, "samplers": samplers}
        if written[id(clip)]["channels"]:
            animations.append({"name": name, **written[id(clip)]})
    doc = {"asset": {"version": "2.0", "generator": generator}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes,
           "animations": animations, "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": size}]}
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * ((-len(js)) % 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".glb.part")
    with tmp.open("wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 28 + len(js) + size))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", size, 0x004E4942) + b"".join(chunks))
    tmp.replace(path)
    return path.stat().st_size


def clips_entry(file: str, clips: dict[str, Clip], fps: float = FPS) -> dict:
    """The unit's `clips` in `model-pack.json`."""
    names = {}
    for name, c in clips.items():
        e: dict = {"seconds": round(c.seconds, 3), "loop": c.loop}
        if c.event_at is not None:
            e["eventAt"] = round(c.event_at, 3)
        if c.only is not None:
            e["layer"] = True
        if c.speed is not None:
            e["speed"] = round(c.speed, 2)
        if c.end is not None:
            e["end"], e["endAway"] = c.end, round(c.away, 2)
        names[name] = e
    return {"format": 1, "file": file, "fps": fps, "names": names}


def weighted(sk: Skeleton, weights: dict[str, float], least: float = 0.5) -> set[int]:
    """The joints a part-of-the-body animation moves: a bone's weight holds for all below it until one has its own."""
    w = np.zeros(len(sk.names))
    for i, n in enumerate(sk.names):
        w[i] = weights.get(n, w[sk.parents[i]] if sk.parents[i] >= 0 else 0.0)
    return {i for i in range(len(w)) if w[i] >= least}
