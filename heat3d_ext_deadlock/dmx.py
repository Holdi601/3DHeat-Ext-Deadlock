"""
Just enough of Valve's binary DMX (encoding `binary 9`, what Source2Viewer writes when it decompiles a model) to read
a render mesh: its bind-pose positions, its faces and its skin (joint names, per-vertex joints and weights).

Source2Viewer's glTF export holds a model's finest level of detail only; its coarser levels come from the mesh files
of the decompiled model, read here.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# Attribute types of encoding 9 (an array is the type + 32): element, int, float, bool, string, binary, time, colour,
# vector2/3/4, qangle, quaternion, matrix, uint64, byte.
_SCALAR = {2: ("<i", 4), 3: ("<f", 4), 4: ("<?", 1), 7: ("<i", 4), 8: ("<4B", 4), 9: ("<2f", 8), 10: ("<3f", 12),
           11: ("<4f", 16), 12: ("<3f", 12), 13: ("<4f", 16), 14: ("<16f", 64), 15: ("<Q", 8), 16: ("<B", 1)}
_ARRAY = {2: (np.int32, 1), 3: (np.float32, 1), 4: (np.bool_, 1), 7: (np.int32, 1), 8: (np.uint8, 4),
          9: (np.float32, 2), 10: (np.float32, 3), 11: (np.float32, 4), 12: (np.float32, 3), 13: (np.float32, 4),
          14: (np.float32, 16), 15: (np.uint64, 1), 16: (np.uint8, 1)}


class Ref(int):
    """An attribute that points at another element (its index; -1 for none)."""


class Refs(list):
    """An attribute that lists other elements."""


def load(data: bytes) -> list[dict]:
    """Every element of a binary-9 DMX as a dict of its attributes (`_type`, `_name` added)."""
    head = data.find(b"\n\0")
    if not data.startswith(b"<!-- dmx encoding binary") or head < 0:
        raise ValueError("not a binary DMX")
    o = head + 2
    (prefix,) = struct.unpack_from("<i", data, o)
    o += 4
    if prefix:
        raise ValueError("DMX prefix elements are not read")
    (count,) = struct.unpack_from("<i", data, o)
    o += 4
    strings = []
    for _ in range(count):
        end = data.index(b"\0", o)
        strings.append(data[o:end].decode("utf-8", "replace"))
        o = end + 1
    (count,) = struct.unpack_from("<i", data, o)
    o += 4
    elements = []
    for _ in range(count):
        kind, name = struct.unpack_from("<ii", data, o)
        o += 24  # type, name, 16-byte id
        elements.append({"_type": strings[kind], "_name": strings[name]})
    for el in elements:
        (count,) = struct.unpack_from("<i", data, o)
        o += 4
        for _ in range(count):
            key, kind = struct.unpack_from("<iB", data, o)
            o += 5
            key = strings[key]
            if kind == 1:
                el[key] = Ref(struct.unpack_from("<i", data, o)[0])
                o += 4
            elif kind == 5:
                (i,) = struct.unpack_from("<i", data, o)
                o += 4
                el[key] = strings[i] if 0 <= i < len(strings) else ""
            elif kind == 6:
                (n,) = struct.unpack_from("<i", data, o)
                o += 4 + n
            elif kind in _SCALAR:
                fmt, size = _SCALAR[kind]
                v = struct.unpack_from(fmt, data, o)
                o += size
                el[key] = v if len(v) > 1 else v[0]
            elif kind == 33:
                (n,) = struct.unpack_from("<i", data, o)
                o += 4
                el[key] = Refs(struct.unpack_from(f"<{n}i", data, o))
                o += 4 * n
            elif kind == 37:
                (n,) = struct.unpack_from("<i", data, o)
                o += 4
                items = []
                for _ in range(n):
                    end = data.index(b"\0", o)
                    items.append(data[o:end].decode("utf-8", "replace"))
                    o = end + 1
                el[key] = items
            elif kind - 32 in _ARRAY:
                (n,) = struct.unpack_from("<i", data, o)
                o += 4
                dt, width = _ARRAY[kind - 32]
                a = np.frombuffer(data, dt, count=n * width, offset=o)
                o += a.nbytes
                el[key] = a.reshape(n, width) if width > 1 else a
            else:
                raise ValueError(f"DMX attribute type {kind} ({key}) is not read")
    return elements


@dataclass
class Mesh:
    """A render mesh in the model's own units (inches, Z up), bind pose."""

    positions: np.ndarray  # (n, 3) one per face corner's position index
    triangles: np.ndarray  # (m, 3) into positions
    joints: list[str]  # the skin's joint names (index = the joint numbers below)
    joint_index: np.ndarray | None  # (n, k) per position, or None (rigid on the model's root)
    joint_weight: np.ndarray | None  # (n, k)


def _fan(faces: np.ndarray) -> np.ndarray:
    """Polygons (corner lists ended by -1) as triangles, each polygon fanned from its first corner."""
    faces = np.asarray(faces, np.int64)
    ends = np.flatnonzero(faces < 0)
    starts = np.r_[0, ends[:-1] + 1]
    sizes = ends - starts
    if len(sizes) and np.all(sizes == 3):
        return faces[faces >= 0].reshape(-1, 3)
    tris = []
    for s, n in zip(starts, sizes):
        for k in range(1, n - 1):
            tris.append((faces[s], faces[s + k], faces[s + k + 1]))
    return np.array(tris, np.int64).reshape(-1, 3)


def read_mesh(path: str | Path) -> Mesh:
    """A decompiled render mesh file: every mesh in it as one (its face sets joined)."""
    els = load(Path(path).read_bytes())
    model = next((e for e in els if e["_type"] == "DmeModel"), {})
    joints = [els[i]["_name"] for i in model.get("jointList", [])]
    pos, tris, ji, jw = [], [], [], []
    base = 0
    for mesh in (e for e in els if e["_type"] == "DmeMesh"):
        state = mesh.get("currentState", -1)
        if state < 0 and mesh.get("baseStates"):
            state = mesh["baseStates"][0]
        if state < 0:
            continue
        vd = els[state]
        p = vd.get("position$0")
        if p is None or not len(p):
            continue
        idx = np.asarray(vd.get("position$0Indices", np.arange(len(p))), np.int64)
        corners = np.asarray(p, np.float64)[idx]
        k = int(vd.get("jointCount", 0) or 0)
        if k and "blendindices$0" in vd and len(vd["blendindices$0"]) == len(p) * k:
            ji.append(np.asarray(vd["blendindices$0"], np.int64).reshape(-1, k)[idx])
            jw.append(np.asarray(vd["blendweights$0"], np.float64).reshape(-1, k)[idx])
        else:
            ji.append(np.zeros((len(idx), 1), np.int64))
            jw.append(np.ones((len(idx), 1)) if not k else np.zeros((len(idx), 1)))
        for fs in mesh.get("faceSets", []):
            faces = els[fs].get("faces")
            if faces is not None and len(faces):
                tris.append(_fan(faces) + base)
        pos.append(corners)
        base += len(corners)
    if not pos:
        return Mesh(np.zeros((0, 3)), np.zeros((0, 3), np.int64), joints, None, None)
    width = max(a.shape[1] for a in ji)
    ji = np.concatenate([np.pad(a, ((0, 0), (0, width - a.shape[1]))) for a in ji])
    jw = np.concatenate([np.pad(a, ((0, 0), (0, width - a.shape[1]))) for a in jw])
    return Mesh(np.concatenate(pos), np.concatenate(tris) if tris else np.zeros((0, 3), np.int64), joints,
                ji if joints else None, jw if joints else None)
