"""
Writes a local model pack in the layout the 3DHeat viewer reads (`model-pack.json` beside one `.glb` per unit).

A unit's `.glb` has a root node `unit` (extras: unit, kind, domain, anchor, box, pivots) with children `lod0`,
`lod1`, `lod2` (full, coarse, far), each holding one mesh node per part: `hull`, `gear` (running gear, drawn in the
track colour), `turret` (extras {joint: 'yaw', pivot}) and `gun` (extras {joint: 'pitch', pivot, parent}). An
optional child `dm` holds hit-relevant parts (`dm:<name>`, not drawn). Positions are float32 metres in the figure
frame (x forward, y up, z right) about the unit's own origin; indices u16 where they fit, else u32. `asset.extras`
holds {source, version, game, gameBuild, unit, scale}.

The pack is written for the machine it is made on and stays there.
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

PARTS = ("hull", "gear", "turret", "gun")


#: Triangles per level of detail: full (None: the model's finest level whole, never simplified), coarse, far. Only
#: a model without a coarser level of its own gets one simplified from the level before, to a third of it within these.
BUDGETS = (None, 12000, 1500)
#: The far level: the model's first level after the coarse one with at least this many triangles (a simplified one
#: is made no smaller than this, nor larger than its source).
FAR_MIN = 600
#: The viewer packs a part's positions in 16 bits: a part holds at most this many vertices, a larger one is split in
#: chunks `hull`, `hull.2`, ...
VERT_CAP = 65000
#: Changes with how levels are made, so packs written before are told apart (`unit_entry`'s key). 3: the models'
#: materials (base colour textures, material colours) are written; 4: and the finest level's normal and
#: metal/roughness maps.
FORMAT = 5


def weld(v: np.ndarray, f: np.ndarray, tol: float = 1e-5) -> tuple[np.ndarray, np.ndarray]:
    """Vertices at the same place made one (split by texture seams in the source), degenerate triangles dropped."""
    if not len(v):
        return v, f
    key = np.round(v / tol).astype(np.int64)
    _, first, inverse = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    v2 = v[first]
    f2 = inverse[f]
    keep = (f2[:, 0] != f2[:, 1]) & (f2[:, 1] != f2[:, 2]) & (f2[:, 0] != f2[:, 2])
    return v2, f2[keep]


def simplify(v: np.ndarray, f: np.ndarray, budget: int) -> tuple[np.ndarray, np.ndarray]:
    """A mesh at no more than `budget` triangles (quadric decimation), unused vertices dropped."""
    if len(f) > budget and budget > 0:
        import fast_simplification

        v, f = fast_simplification.simplify(v.astype(np.float64), f.astype(np.int64),
                                            target_reduction=1 - budget / len(f), agg=5)
    return _compact(v, f)


def _compact(v: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    used = np.unique(f)
    remap = np.full(len(v), -1, np.int64)
    remap[used] = np.arange(len(used))
    return np.asarray(v[used], np.float32), remap[f].astype(np.int64)


def split(v: np.ndarray, f: np.ndarray, name: str = "hull", cap: int = VERT_CAP) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """
    A part as chunks of at most `cap` vertices each (`hull`, `hull.2`, ...), triangles in their order, each chunk with
    its own vertices (one shared by two chunks is in both).
    """
    v, f = _compact(np.asarray(v), np.asarray(f, np.int64))
    if len(v) <= cap:
        return {name: (v, f)} if len(f) else {}
    out: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    at = 0
    while at < len(f):
        # The longest run of triangles from `at` with no more than `cap` distinct vertices (each adds at most 3).
        lo, hi = at + max(1, cap // 3), len(f)
        if len(np.unique(f[at:hi])) > cap:
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if len(np.unique(f[at:mid])) <= cap:
                    lo = mid
                else:
                    hi = mid
            hi = lo
        cv, cf = _compact(v, f[at:hi])
        out[name if not out else f"{name}.{len(out) + 1}"] = (cv, cf)
        at = hi
    return out


@dataclass
class Lod:
    parts: dict[str, tuple[np.ndarray, np.ndarray]]
    tris: int = 0
    simplified: bool = False
    source: int = 0
    #: Parts that are not the body: part name -> what they are ("weapon").
    pieces: dict[str, str] = field(default_factory=dict)


@dataclass
class Built:
    lods: list[Lod]
    pivots: dict[str, list[float]] = field(default_factory=dict)
    dm: list = field(default_factory=list)


def _merge(meshes: list[tuple[np.ndarray, np.ndarray]]) -> tuple[np.ndarray, np.ndarray]:
    meshes = [(np.asarray(v, np.float64), np.asarray(f, np.int64)) for v, f in meshes if len(f)]
    if not meshes:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    offs = np.cumsum([0] + [len(v) for v, _ in meshes])
    return weld(np.concatenate([v for v, _ in meshes]), np.concatenate([f + offs[i] for i, (_, f) in enumerate(meshes)]))


def lod_chain(tris: list[int]) -> list[int]:
    """
    Which of a model's own levels (their triangle counts, finest first) become the pack's: full = the finest whole,
    coarse = the next one with fewer triangles than the finest, far = the first after that with at least FAR_MIN
    triangles (else the next one). Fewer than three: the rest are simplified (`build_lods`).
    """
    chain = [0]
    rest = [k for k in range(1, len(tris)) if tris[k] < tris[0]]
    if rest:
        chain.append(rest[0])
        after = [k for k in rest[1:] if tris[k] < tris[rest[0]]]
        far = [k for k in after if tris[k] >= FAR_MIN]
        chain += far[:1] or after[:1]
    return chain


def build_lods(levels: list[list[tuple[np.ndarray, np.ndarray]]], budgets: tuple = BUDGETS) -> Built:
    """
    The pack's three levels from a model's own (each a list of meshes, finest first; `lod_chain`): the game's levels
    whole, welded; a missing one simplified from the level before. Every level split in parts of at most VERT_CAP
    vertices.
    """
    merged = [_merge(level) for level in levels]
    chain = lod_chain([len(f) for _, f in merged])
    lods: list[Lod] = []
    last = None
    for k, budget in enumerate(budgets):
        if k < len(chain):
            src, (v, f), simplified = chain[k], merged[chain[k]], False
        else:
            src, (v, f) = lods[-1].source, last
            target = min(len(f), max(FAR_MIN, min(budget or len(f), len(f) // 3)))
            simplified = target < len(f)
            if simplified:
                sv, sf = simplify(v, f, target)
                # Decimation lands a little under its target: never under the far level's floor.
                ask = target
                while len(sf) < min(target, FAR_MIN) and ask < len(f):
                    ask = min(len(f), ask + max(2, FAR_MIN - len(sf)))
                    sv, sf = simplify(v, f, ask)
                v, f = sv, sf
        last = (v, f)
        parts = split(v, f)
        lods.append(Lod(parts, sum(len(pf) for _, pf in parts.values()), simplified, src))
    return Built(lods)


#: A weapon simplified with its body keeps at least this many triangles.
WEAPON_MIN = 80


def add_weapon(built: Built, levels: list[list[tuple[np.ndarray, np.ndarray]]]) -> Built:
    """The unit's weapon (its own levels, finest first) as a part of its own on every level: `hull.<n>` after the
    body's, taken from the same level as the body and simplified as much as the body was."""
    merged = [_merge(level) for level in levels]
    if not merged or not len(merged[0][1]):
        return built
    body: dict[int, int] = {}
    for lod in built.lods:
        if not lod.simplified:
            body[lod.source] = lod.tris
    for lod in built.lods:
        v, f = merged[min(lod.source, len(merged) - 1)]
        if lod.simplified and body.get(lod.source):
            want = max(WEAPON_MIN, int(len(f) * lod.tris / body[lod.source]))
            v, f = simplify(v, f, want) if want < len(f) else (v, f)
        n = len(lod.parts)
        for k, chunk in enumerate(split(v, f).values()):
            name = "hull" if n + k == 0 else f"hull.{n + k + 1}"
            lod.parts[name] = chunk
            lod.pieces[name] = "weapon"
            lod.tris += len(chunk[1])
    return built


def part_order(name: str) -> tuple[int, int]:
    """`hull`, `hull.2`, ..., then the other parts in PARTS order."""
    base, _, n = name.partition(".")
    return (PARTS.index(base) if base in PARTS else len(PARTS), int(n) if n.isdigit() else 1)


class _Bin:
    def __init__(self):
        self.chunks: list[bytes] = []
        self.size = 0
        self.views: list[dict] = []
        self.accessors: list[dict] = []
        self._at: list[int] = []  # each view's chunk

    def chunks_of(self, view: int) -> bytes:
        """The bytes of a buffer view added before."""
        return self.chunks[self._at[view]]

    def add(self, data: bytes, target: int) -> int:
        pad = (-self.size) % 4
        if pad:
            self.chunks.append(b"\0" * pad)
            self.size += pad
        view = {"buffer": 0, "byteOffset": self.size, "byteLength": len(data)}
        if target:
            view["target"] = target
        self.views.append(view)
        self._at.append(len(self.chunks))
        self.chunks.append(data)
        self.size += len(data)
        return len(self.views) - 1

    def mesh(self, v: np.ndarray, f: np.ndarray) -> dict:
        v = np.ascontiguousarray(v, np.float32)
        pv = self.add(v.tobytes(), 34962)
        self.accessors.append({"bufferView": pv, "componentType": 5126, "count": len(v), "type": "VEC3",
                               "min": v.min(0).tolist(), "max": v.max(0).tolist()})
        pa = len(self.accessors) - 1
        idx = np.ascontiguousarray(f.reshape(-1), np.uint16 if len(v) < 65536 else np.uint32)
        iv = self.add(idx.tobytes(), 34963)
        self.accessors.append({"bufferView": iv, "componentType": 5123 if idx.dtype == np.uint16 else 5125,
                               "count": len(idx), "type": "SCALAR"})
        return {"primitives": [{"attributes": {"POSITION": pa}, "indices": len(self.accessors) - 1, "mode": 4}]}


def write_unit_glb(path: Path, built: Built, meta: dict, asset_extras: dict, painter=None, skin=None) -> int:
    """Writes one unit. With `painter` (s2tex.Painter) every part of every level is drawn in the model's materials:
    one primitive per material with its base colour texture and the material's colour per vertex, the finest level
    with the material's normal and metal/roughness maps too. With `skin` (skeleton.Skin) every vertex names its joints
    and the unit's skeleton is written (`skeleton.write_skin`; the joints kept are left in `skin.kept`)."""
    b = _Bin()
    mats = None
    if painter is not None:
        from .s2tex import Materials

        mats = Materials(painter, b.add)
    meshes: list[dict] = []
    nodes: list[dict] = [{"name": "unit", "children": [], "extras": meta}]
    to_skin: list[tuple[dict, int, str, bool]] = []

    def add_node(name: str, parent: int, v=None, f=None, extras=None, painted: bool = False,
                 finest: bool = False) -> int:
        n: dict = {"name": name}
        if v is not None and len(f):
            meshes.append({"primitives": mats.primitives(b.accessors, v, f, surface=finest)} if painted and mats
                          else b.mesh(v, f))
            n["mesh"] = len(meshes) - 1
        if extras:
            n["extras"] = extras
        nodes.append(n)
        i = len(nodes) - 1
        nodes[parent].setdefault("children", []).append(i)
        return i

    for k, lod in enumerate(built.lods):
        li = add_node(f"lod{k}", 0, extras={"sourceLod": lod.source, "simplified": lod.simplified, "triangles": lod.tris})
        for part in sorted(lod.parts, key=part_order):
            v, f = lod.parts[part]
            ex = None
            if part == "turret" and "turret" in built.pivots:
                ex = {"joint": "yaw", "pivot": built.pivots["turret"]}
            elif part == "gun" and "gun" in built.pivots:
                ex = {"joint": "pitch", "pivot": built.pivots["gun"], "parent": "turret" if "turret" in built.pivots else None}
            elif part in lod.pieces:
                ex = {"piece": lod.pieces[part]}
            n = nodes[add_node(part, li, v, f, ex, painted=True, finest=k == 0)]
            if skin is not None and "mesh" in n:
                to_skin.append((meshes[n["mesh"]], lod.source, lod.pieces.get(part, ""), not lod.simplified))
    if built.dm:
        di = add_node("dm", 0)
        for name, v, f, extras in built.dm:
            add_node(f"dm:{name}", di, v, f, extras)
    gltf = {
        "asset": {"version": "2.0", "generator": asset_extras.get("source", ""), "extras": asset_extras},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes, "meshes": meshes,
        "buffers": [{"byteLength": b.size}], "bufferViews": b.views, "accessors": b.accessors,
    }
    if mats is not None:
        mats.into(gltf)
    if skin is not None:
        from . import skeleton

        skin.kept = skeleton.write_skin(gltf, b, skin.sk, skin, to_skin)
        gltf["buffers"][0]["byteLength"] = b.size
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * ((-len(js)) % 4)
    binb = b"".join(b.chunks)
    binb += b"\0" * ((-len(binb)) % 4)
    total = 12 + 8 + len(js) + 8 + len(binb)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".glb.part")
    with tmp.open("wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, total))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(binb), 0x004E4942) + binb)
    tmp.replace(path)
    return total


def unit_entry(uid: str, built: Built, *, kind: str, domain: str, anchor: str = "ground", name: str = "",
               aliases: list[str] | None = None, type_word: str = "", source_key: str = "", **more) -> dict:
    """The unit's line in `model-pack.json`."""
    pts = np.concatenate([v for v, _ in built.lods[0].parts.values()]) if built.lods[0].parts else np.zeros((1, 3))
    lo, hi = pts.min(0), pts.max(0)
    return {
        "file": f"{uid}.glb", "name": name, "aliases": aliases or [], "kind": kind, "domain": domain, "type": type_word,
        "anchor": anchor, "box": [*map(float, lo), *map(float, hi)],
        "length": round(float(hi[0] - lo[0]), 3), "width": round(float(hi[2] - lo[2]), 3),
        "height": round(float(hi[1] - lo[1]), 3), "parts": sorted(built.lods[0].parts, key=part_order),
        "pivots": built.pivots, "tris": [lod.tris for lod in built.lods],
        "key": hashlib.sha1(source_key.encode()).hexdigest()[:16], **more,
    }


def read_units(folder: Path) -> dict[str, dict]:
    """The units a pack's index already lists (none when there is no index or it cannot be read)."""
    try:
        doc = json.loads((folder / "model-pack.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    units = doc.get("units") if isinstance(doc, dict) else None
    return dict(units) if isinstance(units, dict) else {}


#: Pack-wide settings a user (or the viewer's docs) may have put in the index: kept when it is written again.
KEEP = ("scale",)


def write_index(folder: Path, game: str, game_build: str, source: str, units: dict[str, dict],
                icons: dict[str, str] | None = None, icon_kinds: dict[str, str] | None = None) -> Path:
    out = folder / "model-pack.json"
    for e in units.values():
        e.setdefault("gameBuild", game_build)
        e.setdefault("source", source)
    doc = {"format": "3dheat-model-pack", "version": 1, "game": game, "gameBuild": game_build, "source": source,
           "units": dict(sorted(units.items()))}
    try:
        old = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if isinstance(old, dict):
        doc.update({k: old[k] for k in KEEP if k in old})
        icons = {**(old.get("icons") or {}), **(icons or {})}
        icon_kinds = {**(old.get("iconKinds") or {}), **(icon_kinds or {})}
    if icons:
        doc["icons"] = dict(sorted(icons.items()))
    if icon_kinds:
        doc["iconKinds"] = dict(sorted(icon_kinds.items()))
    tmp = out.with_suffix(".json.part")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out)
    return out
