"""
The steps of making a figure that Deadlock shares with the Dota tool (taken from its `models.py`): a model posed in a
pose from its glTF export, its coarser levels of detail from the decompiled mesh files, its joints for the viewer's
`rig`, the place of its head.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import numpy as np

from . import dmx, glb, rig as rigs, skeleton, vmdl


IDLE = re.compile(r"^(idle|idle_anim|idle1|idle_loop|ACT_DOTA_IDLE)$", re.I)


def _trs(node: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return (np.array(node.get("translation", [0, 0, 0]), float), np.array(node.get("rotation", [0, 0, 0, 1]), float),
            np.array(node.get("scale", [1, 1, 1]), float))


def _matrix(t: np.ndarray, r: np.ndarray, s: np.ndarray) -> np.ndarray:
    x, y, z, w = r / (np.linalg.norm(r) or 1)
    m = np.eye(4)
    m[:3, :3] = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]) * s
    m[:3, 3] = t
    return m


class Rig:
    """A model's joints by name: posed (the idle's first frame) and bind-pose world matrices, glTF metres; `pose`
    the animation posed by ("" = the bind pose)."""

    def __init__(self, world: dict[str, np.ndarray], bind: dict[str, np.ndarray], pose: str = ""):
        self.world = world
        self.bind = bind
        self.pose = pose


def posed(doc: dict, blob: bytes, *, pose: dict[str, np.ndarray] | None = None, idle: str = "",
          skip: set[str] | frozenset = frozenset(), paint=None, bones=None) -> tuple[list[tuple[np.ndarray, np.ndarray]], Rig]:
    """
    Every mesh of a glTF export in its idle pose (the first frame of the animation `idle`, else of one named like an
    idle, else the bind pose), in glTF metres. `pose` gives joints' world matrices by name (a hero's, for its items,
    which share the hero's bones): a joint the hero has follows the hero, the item's own others hang on them.
    `skip`: render meshes left out (the export names a mesh node `<model>.<mesh>`). `paint(positions, triangles,
    primitive)` is called for every mesh kept, posed (the materials, s2tex.Painter), and
    `bones(positions, triangles, joint names, joint numbers, weights)` (the skin, skeleton.Skin).
    """
    nodes = doc.get("nodes", [])
    local = [list(_trs(n)) for n in nodes]
    for n_i, n in enumerate(nodes):
        if "matrix" in n:
            m = np.array(n["matrix"], float).reshape(4, 4).T
            local[n_i] = [m[:3, 3], None, m]
    rest = [list(x) for x in local]
    anims = doc.get("animations", [])
    anim = (next((a for a in anims if idle and a.get("name", "").lower() == idle.lower()), None)
            or next((a for a in anims if IDLE.match(a.get("name", ""))), None)
            or next((a for a in anims if "idle" in a.get("name", "").lower()), None))
    if anim:
        for ch in anim.get("channels", []):
            target = ch.get("target", {})
            node, path = target.get("node"), target.get("path")
            if node is None or path not in ("translation", "rotation", "scale"):
                continue
            out = glb._accessor(doc, blob, anim["samplers"][ch["sampler"]]["output"])
            if len(out) and local[node][1] is not None:
                local[node][{"translation": 0, "rotation": 1, "scale": 2}[path]] = np.asarray(out[0], float)
    for trs in local:
        if trs[1] is not None:
            trs[2] = skeleton.seen(trs[2])
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}

    def chain(trs: list, cache: dict, i: int) -> np.ndarray:
        if i not in cache:
            t, r, s = trs[i]
            m = s if r is None else _matrix(t, r, s)
            cache[i] = chain(trs, cache, parent[i]) @ m if i in parent else m
        return cache[i]

    world: dict[int, np.ndarray] = {}
    bind: dict[int, np.ndarray] = {}
    names = [n.get("name", "") for n in nodes]
    if pose is not None:  # the hero's joints first, the item's own chains end at them
        world.update({i: pose[n] for i, n in enumerate(names) if n in pose})
    own = {names[i]: chain(local, world, i) for i in range(len(nodes))}
    rig = Rig(own,
              {names[i]: chain(rest, bind, i) for i in range(len(nodes))}, anim.get("name", "") if anim else "")
    for skin in doc.get("skins", []):
        if "inverseBindMatrices" in skin:
            ibm = glb._accessor(doc, blob, skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
            for j, ji in enumerate(skin["joints"]):
                rig.bind[names[ji]] = np.linalg.inv(ibm[j])
    meshes = []
    for i, n in enumerate(nodes):
        if "mesh" not in n or n.get("name", "").partition(".")[2] in skip:
            continue
        skin = doc["skins"][n["skin"]] if "skin" in n and doc.get("skins") else None
        if skin is not None:
            ibm = glb._accessor(doc, blob, skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
            mats = np.stack([rig.world[names[ji]] @ ibm[j] for j, ji in enumerate(skin["joints"])])
        for prim in doc["meshes"][n["mesh"]]["primitives"]:
            if prim.get("mode", 4) != 4 or "indices" not in prim:
                continue
            p = glb._accessor(doc, blob, prim["attributes"]["POSITION"]).astype(float)
            t = glb._accessor(doc, blob, prim["indices"]).reshape(-1, 3).astype(np.int64)
            if skin is not None and "JOINTS_0" in prim["attributes"]:
                js = glb._accessor(doc, blob, prim["attributes"]["JOINTS_0"]).astype(np.int64)
                raw = glb._accessor(doc, blob, prim["attributes"]["WEIGHTS_0"])
                ws = raw.astype(float)
                if raw.dtype.kind in "iu":
                    ws = ws / np.iinfo(raw.dtype).max
                p = _blend(p, mats, js, ws)
                on = [names[ji] for ji in skin["joints"]]
            else:
                m = chain(local, world, i)
                p = p @ m[:3, :3].T + m[:3, 3]
                on, js, ws = [names[parent[i]] if i in parent else names[i]], np.zeros((len(p), 1), np.int64), np.ones((len(p), 1))
            meshes.append((p, t))
            if paint is not None:
                paint(p, t, prim)
            if bones is not None:
                bones(p, t, on, js, ws)
    return meshes, rig


def _blend(p: np.ndarray, mats: np.ndarray, js: np.ndarray, ws: np.ndarray) -> np.ndarray:
    """Linear blend skinning; a vertex with no weight stays where it is."""
    total = ws.sum(1, keepdims=True)
    ws = ws / np.maximum(total, 1e-9)
    h = np.c_[p, np.ones(len(p))]
    out = np.zeros((len(p), 4))
    for k in range(js.shape[1]):
        out += ws[:, k:k + 1] * np.einsum("nij,nj->ni", mats[js[:, k]], h)
    return np.where(total > 1e-9, out[:, :3], p)


#: Source units (inches, Z up, X forward) -> Source2Viewer's glTF (metres, Y up): (y, z, x) * 0.0254.
SOURCE_TO_GLTF = np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float) * 0.0254


def skinned(mesh: dmx.Mesh, rig: Rig) -> np.ndarray:
    """A decompiled mesh (bind pose, Source units) posed by a rig as the glTF export poses the model's finest level."""
    p = mesh.positions @ SOURCE_TO_GLTF.T
    if mesh.joint_index is None or not mesh.joints:
        return p
    eye = np.eye(4)
    mats = np.stack([rig.world[j] @ np.linalg.inv(rig.bind[j]) if j in rig.world and j in rig.bind else eye
                     for j in mesh.joints])
    return _blend(p, mats, np.clip(mesh.joint_index, 0, len(mats) - 1), mesh.joint_weight)


def to_figure(gl: np.ndarray, scale: float) -> np.ndarray:
    """glTF metres (Y up, the model facing +Z) -> the figure frame (x forward, y up, z right)."""
    return np.stack([gl[:, 2], gl[:, 1], -gl[:, 0]], axis=1) * scale


def _vmdl_c(model: str) -> str:
    return model[:-5] + ".vmdl_c" if model.endswith(".vmdl") else model + "_c"


def _run(args: list[str]) -> None:
    subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                   creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0))


def decompile(tool: Path, pak: Path, models: list[str], out: Path) -> dict[str, vmdl.ModelInfo]:
    """
    Each model's levels of detail, idle animation and attachments, from Source2Viewer's decompiled `.vmdl`; its
    render meshes stay in `out` as `.dmx` (the animations decompiled with them are deleted right away).
    """
    infos: dict[str, vmdl.ModelInfo] = {}
    keep: set[Path] = set()
    for k in range(0, len(models), 40):
        batch = models[k:k + 40]
        _run([str(tool), "-i", str(pak), "-d", "-f", ",".join(_vmdl_c(m) for m in batch), "-o", str(out)])
        for m in batch:
            path = out / m
            if path.is_file():
                infos[m] = vmdl.model_info(path.read_text("utf-8", "replace"))
                keep |= {(out / f).resolve() for f in infos[m].files.values()}
        for f in out.rglob("*.dmx"):
            if f.resolve() not in keep:
                f.unlink()
    return infos


def _glb_of(out: Path, model: str) -> Path:
    return out / Path(model).with_suffix(".glb")


def model_lods(gl: Path, dec: Path, model: str, info: vmdl.ModelInfo | None, pose: dict | None = None,
               painter=None, scale: float = 1.0, take=None) -> tuple[list[list[tuple[np.ndarray, np.ndarray]]], Rig]:
    """
    A model's own levels of detail, finest first, each as its meshes posed (glTF metres): the finest from the glTF
    export, whole; the coarser ones from the decompiled render meshes, posed by the same skeleton. A level whose mesh
    files are missing ends the list. `pose`: the hero's joints, for an item. `take(level, positions, triangles, joint
    names, joint numbers, weights)` gets every mesh, positions in glTF metres (the skin).
    """
    doc, blob = glb.read(_glb_of(gl, model))
    paint = None
    if painter is not None and doc.get("materials"):
        from . import s2tex

        stems = s2tex.uri_stems(doc)

        def paint(p, t, prim):
            mi = prim.get("material")
            li = painter.look_of(doc["materials"][mi] if mi is not None else None, stems[mi] if mi is not None else None)
            at = prim["attributes"]
            uv = (glb._accessor(doc, blob, at["TEXCOORD_0"])[:, :2].astype(np.float32) if "TEXCOORD_0" in at
                  else np.zeros((len(p), 2), np.float32))
            painter.add(to_figure(p, scale), t, s2tex._uv(uv, painter.looks[li]), li)
    fine, rig = posed(doc, blob, pose=pose, idle=info.idle if info else "", skip=info.hidden if info else frozenset(),
                      paint=paint, bones=None if take is None else lambda *a: take(0, *a))
    lods = [[(p, t) for p, t in fine if len(t)]]
    for n, names in enumerate(info.lods[1:] if info else [], 1):
        level = []
        for name in names:
            f = dec / info.files[name]
            if not f.is_file():
                return lods, rig
            mesh = dmx.read_mesh(f)
            if len(mesh.triangles):
                p = skinned(mesh, rig)
                level.append((p, mesh.triangles))
                if take is not None:
                    if mesh.joint_index is None or not mesh.joints:
                        take(n, p, mesh.triangles, [""], np.zeros((len(p), 1), np.int64), np.ones((len(p), 1)))
                    else:
                        take(n, p, mesh.triangles, mesh.joints, np.clip(mesh.joint_index, 0, len(mesh.joints) - 1),
                             mesh.joint_weight)
        if not level:
            break
        lods.append(level)
    return lods, rig


def head_of(sk: skeleton.Skeleton | None, r: dict | None) -> list[float] | None:
    """Where the unit's head is: its rig's, else the joint called head (a rider's before his mount's: the highest)."""
    if r is not None:
        return r["points"]["head"]
    if sk is None:
        return None
    world = sk.world()
    heads = [i for i, n in enumerate(sk.names) if "head" in rigs.words(n)]
    return [float(x) for x in world[max(heads, key=lambda i: world[i][1, 3])][:3, 3]] if heads else None


def rig_entry(rig: Rig, scale: float) -> dict | None:
    """The unit's `rig` (rig.py) from its body's joints in the pose its file is written in; None where the skeleton
    is not a person's. The pose is the idle's name, or the bind pose's shape where the model has no idle."""
    pts, bones = rigs.points_from_bones(rig.world, lambda p: to_figure(p, scale))
    return rigs.rig_block(pts, bones, pose=rig.pose or rigs.bind_pose_name(pts), armed=False)
