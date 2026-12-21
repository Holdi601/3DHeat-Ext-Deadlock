"""
One of Deadlock's animations (`<hero>/clips/<name>.vnmclip_c`), as Source2Viewer writes it out: a binary DMX of the
skeleton with a position and a rotation track per joint (`DmeChannelsClip`). Read here into keys per joint name, in
the frame of the hero's glTF export (metres; below the topmost joints the two are the same, the topmost carry the
export's turn from the game's z-up to glTF's y-up, `to_export`).
"""

from __future__ import annotations

import numpy as np

from . import dmx

#: The game's unit (an inch) in metres.
INCH = 0.0254
#: DMX times are counted in ten-thousandths of a second.
TICKS = 10000.0


class Clip:
    """Keys per joint name: `times` (s) and `position` (n, 3) metres / `rotation` (n, 4) quaternions x, y, z, w;
    `rest` the joints' own place in the file's skeleton; `fps` the game's frame rate; `travel` the way (m) the whole
    figure goes over the clip (the game moves the model, not a joint, along a run), `speed` that in m/s."""

    def __init__(self, fps: float):
        self.fps = fps
        self.seconds = 0.0
        self.keys: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}
        self.rest: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self.travel = 0.0

    @property
    def speed(self) -> float:
        return self.travel / self.seconds if self.seconds > 0 else 0.0


def read(data: bytes) -> Clip:
    """An animation DMX as keys per joint name."""
    el = dmx.load(data)
    clip = next((e for e in el if e["_type"] == "DmeChannelsClip"), None)
    if clip is None:
        raise ValueError("no animation in this DMX")
    out = Clip(float(clip.get("frameRate", 30.0) or 30.0))
    owner = {int(e["transform"]): e["_name"] for e in el if e["_type"] == "DmeJoint" and "transform" in e}
    whole = {int(e["transform"]) for e in el if e["_type"] == "DmeModel" and "transform" in e}
    for i, name in owner.items():
        t = el[i]
        out.rest[name] = (np.asarray(t.get("position", (0, 0, 0)), float) * INCH,
                          np.asarray(t.get("orientation", (0, 0, 0, 1)), float))
    for c in clip.get("channels", []):
        ch = el[c]
        to, what = int(ch.get("toElement", -1)), ch.get("toAttribute")
        name = owner.get(to, "" if to in whole else None)
        if name is None or what not in ("position", "orientation") or int(ch.get("log", -1)) < 0:
            continue
        layers = el[int(ch["log"])].get("layers", [])
        if not layers:
            continue
        layer = el[layers[0]]
        times = np.asarray(layer.get("times", []), float) / TICKS
        values = np.asarray(layer.get("values", []), float).reshape(len(times), -1)
        if not len(times):
            continue
        if what == "position":
            values = values * INCH
        if name == "":
            if what == "position":
                way = values[-1] - values[0]
                out.travel = float(np.hypot(*np.delete(way, 2)))  # over the ground: the game's z is up
            out.seconds = max(out.seconds, float(times[-1]))
            continue
        out.keys.setdefault(name, {})["position" if what == "position" else "rotation"] = (times, values)
        out.seconds = max(out.seconds, float(times[-1]))
    return out


def _mat(t, q) -> np.ndarray:
    x, y, z, w = np.asarray(q, float) / (np.linalg.norm(q) or 1.0)
    m = np.eye(4)
    m[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                 [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                 [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    m[:3, 3] = t
    return m


def _quat(m: np.ndarray) -> np.ndarray:
    r = m[:3, :3]
    w = np.sqrt(max(0.0, 1 + np.trace(r))) / 2
    if w > 1e-6:
        return np.array([(r[2, 1] - r[1, 2]) / (4 * w), (r[0, 2] - r[2, 0]) / (4 * w), (r[1, 0] - r[0, 1]) / (4 * w), w])
    k = int(np.argmax(np.diag(r)))
    i, j = (k + 1) % 3, (k + 2) % 3
    s = np.sqrt(max(0.0, 1 + r[k, k] - r[i, i] - r[j, j])) * 2
    q = np.zeros(4)
    q[k], q[i], q[j], q[3] = s / 4, (r[i, k] + r[k, i]) / s, (r[j, k] + r[k, j]) / s, (r[j, i] - r[i, j]) / s
    return q


def to_export(clip: Clip, export_rest: dict[str, tuple[np.ndarray, np.ndarray]], tol: float = 1e-3) -> list[str]:
    """Turns the keys of every joint whose place differs from the hero's glTF export (`export_rest`: name ->
    translation, rotation at rest) by the fixed turn between the two (the export's axes); returns those joints."""
    turned = []
    for name, (t0, q0) in clip.rest.items():
        if name not in export_rest:
            continue
        want = _mat(*export_rest[name])
        have = _mat(t0, q0)
        if np.abs(want - have).max() <= tol:
            continue
        fix = want @ np.linalg.inv(have)
        turned.append(name)
        keys = clip.keys.get(name, {})
        if "rotation" in keys:
            ts, qs = keys["rotation"]
            keys["rotation"] = (ts, np.array([_quat(fix @ _mat((0, 0, 0), q)) for q in qs]))
        if "position" in keys:
            ts, ps = keys["position"]
            keys["position"] = (ts, ps @ fix[:3, :3].T + fix[:3, 3])
        clip.rest[name] = export_rest[name]
    return turned
