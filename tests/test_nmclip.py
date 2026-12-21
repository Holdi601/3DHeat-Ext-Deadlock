"""An animation DMX as Source2Viewer writes one, made up here: keys per joint, metres, the export's axes."""

import struct

import numpy as np

from heat3d_ext_deadlock import nmclip

H = float(np.sqrt(0.5))


def dmx(elements):
    """A binary-9 DMX of `elements`: (type, name, {attribute: (kind, value)}); kinds 1 element, 3 float, 10 vector3,
    13 quaternion, 5 string, 33 element list, 34 int list, 42 vector3 list, 45 quaternion list."""
    strings: list[str] = []

    def s(x):
        if x not in strings:
            strings.append(x)
        return strings.index(x)

    for kind, name, attrs in elements:
        s(kind), s(name)
        for k, (t, v) in attrs.items():
            s(k)
            if t == 5:
                s(v)
    body = b""
    for kind, name, attrs in elements:
        body += struct.pack("<ii", s(kind), s(name)) + bytes(16)
    for _kind, _name, attrs in elements:
        body += struct.pack("<i", len(attrs))
        for k, (t, v) in attrs.items():
            body += struct.pack("<iB", s(k), t)
            if t == 1:
                body += struct.pack("<i", v)
            elif t == 3:
                body += struct.pack("<f", v)
            elif t == 5:
                body += struct.pack("<i", s(v))
            elif t in (10, 13):
                body += struct.pack(f"<{len(v)}f", *v)
            elif t in (33, 34):
                body += struct.pack(f"<i{len(v)}i", len(v), *v)
            else:
                a = np.asarray(v, np.float32)
                body += struct.pack("<i", len(a)) + a.tobytes()
    head = b"<!-- dmx encoding binary 9 format model 22 -->\n\0" + struct.pack("<ii", 0, len(strings))
    return head + b"".join(x.encode() + b"\0" for x in strings) + struct.pack("<i", len(elements)) + body


TURN = (0.5, 0.5, 0.5, 0.5)  # the game's root as the file has it


def clip_file():
    return dmx([
        ("DmeTransform", "", {"position": (10, (0, 0, 0)), "orientation": (13, (0, 0, 0, 1))}),
        ("DmeTransform", "root_motion", {"position": (10, (0, 0, 0)), "orientation": (13, TURN)}),
        ("DmeJoint", "root_motion", {"transform": (1, 1)}),
        ("DmeTransform", "pelvis", {"position": (10, (0, 40, 0)), "orientation": (13, (0, 0, 0, 1))}),
        ("DmeJoint", "pelvis", {"transform": (1, 3)}),
        ("DmeModel", "", {"transform": (1, 0)}),
        ("DmeChannelsClip", "run", {"frameRate": (3, 30.0), "channels": (33, [7, 10, 13])}),
        ("DmeChannel", "_p", {"toElement": (1, 1), "toAttribute": (5, "position"), "log": (1, 8)}),
        ("DmeVector3Log", "log", {"layers": (33, [9])}),
        ("DmeVector3LogLayer", "layer", {"times": (34, [0, 5000, 10000]), "values": (42, [(0, 0, 0), (10, 0, 0), (20, 0, 0)])}),
        ("DmeChannel", "_o", {"toElement": (1, 3), "toAttribute": (5, "orientation"), "log": (1, 11)}),
        ("DmeQuaternionLog", "log", {"layers": (33, [12])}),
        ("DmeQuaternionLogLayer", "layer", {"times": (34, [0, 10000]), "values": (45, [(0, 0, 0, 1), (0, 0, H, H)])}),
        ("DmeChannel", "_w", {"toElement": (1, 0), "toAttribute": (5, "position"), "log": (1, 14)}),
        ("DmeVector3Log", "log", {"layers": (33, [15])}),
        ("DmeVector3LogLayer", "layer", {"times": (34, [0, 10000]), "values": (42, [(0, 0, 0), (30, 40, 5)])}),
    ])


def test_keys_per_joint_in_metres_and_seconds():
    c = nmclip.read(clip_file())
    assert c.fps == 30 and c.seconds == 1.0
    t, p = c.keys["root_motion"]["position"]
    assert np.allclose(t, [0, 0.5, 1]) and np.allclose(p[-1], [20 * 0.0254, 0, 0])
    assert np.allclose(c.keys["pelvis"]["rotation"][1][-1], [0, 0, H, H], atol=1e-6)
    assert np.allclose(c.rest["pelvis"][0], [0, 40 * 0.0254, 0])


def test_only_the_joints_the_export_turned_are_turned():
    c = nmclip.read(clip_file())
    rest = {"root_motion": (np.zeros(3), np.array([0, 0, 0, 1.0])), "pelvis": c.rest["pelvis"]}
    assert nmclip.to_export(c, rest) == ["root_motion"]
    fix = nmclip._mat((0, 0, 0), (0, 0, 0, 1)) @ np.linalg.inv(nmclip._mat((0, 0, 0), TURN))
    p = c.keys["root_motion"]["position"][1]
    assert np.allclose(p[-1], fix[:3, :3] @ [20 * 0.0254, 0, 0])  # the run's way, in the export's axes
    assert np.allclose(c.keys["pelvis"]["rotation"][1][-1], [0, 0, H, H], atol=1e-6)  # below: unchanged


def test_the_way_the_whole_figure_goes_is_its_speed():
    c = nmclip.read(clip_file())
    assert np.isclose(c.travel, 50 * 0.0254) and np.isclose(c.speed, 50 * 0.0254)  # over the ground; z (up) left out
    assert "" not in c.keys
