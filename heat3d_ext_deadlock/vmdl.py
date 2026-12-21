"""
What a model's decompiled `.vmdl` (Source2Viewer's ModelDoc text, KeyValues3) says about its meshes: which
render mesh files make each level of detail, which animation is the idle one, and the attachment points.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_TOKEN = re.compile(
    r'\s+|//[^\n]*|<!--.*?-->|"""(?P<ml>.*?)"""|"(?P<s>(?:[^"\\]|\\.)*)"|(?P<p>[{}\[\]=,])|(?P<w>[^\s{}\[\]=,"]+)', re.S)


def _tokens(text: str):
    for m in _TOKEN.finditer(text):
        if m.group("ml") is not None:
            yield "s", m.group("ml")
        elif m.group("s") is not None:
            yield "s", m.group("s")
        elif m.group("p"):
            yield "p", m.group("p")
        elif m.group("w"):
            yield "w", m.group("w")


def parse_kv3(text: str):
    """A KeyValues3 text document as dicts, lists, strings, numbers and booleans (flags such as `resource:` dropped)."""
    toks = list(_tokens(text))
    at = 0

    def value():
        nonlocal at
        kind, tok = toks[at]
        at += 1
        if kind == "p" and tok == "{":
            out = {}
            while toks[at] != ("p", "}"):
                k = toks[at][1]
                at += 1
                if toks[at] == ("p", "="):
                    at += 1
                out[k] = value()
            at += 1
            return out
        if kind == "p" and tok == "[":
            out = []
            while toks[at] != ("p", "]"):
                if toks[at] == ("p", ","):
                    at += 1
                    continue
                out.append(value())
            at += 1
            return out
        if kind == "s":
            return tok
        if tok.endswith(":") and at < len(toks) and (toks[at][0] == "s" or toks[at] in (("p", "{"), ("p", "["))):
            return value()  # resource:"...", subclass:{...} and other flagged values
        if tok in ("true", "false"):
            return tok == "true"
        if tok == "null":
            return None
        try:
            return int(tok)
        except ValueError:
            try:
                return float(tok)
            except ValueError:
                return tok

    return value() if toks else {}


@dataclass
class Anim:
    """One animation of a model: which activity the game plays it for, and when (`modifiers`: only with these)."""

    name: str
    activity: str = ""
    modifiers: tuple[str, ...] = ()
    weight: float = 1.0
    loop: bool = False
    hidden: bool = False
    #: The weight list of an animation that moves only part of the body ("" for the whole).
    part: str = ""


@dataclass
class ModelInfo:
    #: Render mesh name -> its decompiled mesh file (`.dmx`, path inside the game).
    files: dict[str, str] = field(default_factory=dict)
    #: The model's own levels of detail, finest first: the render meshes of each.
    lods: list[list[str]] = field(default_factory=list)
    #: The idle animation's name (the one the game plays standing: `ACT_DOTA_IDLE`), if any.
    idle: str = ""
    #: Attachment name -> (parent bone, origin, angles) in the model's own units (inches, degrees).
    attachments: dict[str, tuple[str, list[float], list[float]]] = field(default_factory=dict)
    #: Render meshes only another choice of a body group shows (the game shows each group's first choice).
    hidden: set[str] = field(default_factory=set)
    #: The model's animations with an activity.
    anims: list[Anim] = field(default_factory=list)
    #: Weight list name -> bone -> weight (a bone's holds for all below it until one has its own).
    parts: dict[str, dict[str, float]] = field(default_factory=dict)

    def play(self, activity: str) -> Anim | None:
        """The animation the game plays for an activity with nothing special about it: without modifiers (those are
        for an item, a buff, a skin...) or with the fewest, one shown before a hidden one, the likeliest first."""
        got = [a for a in self.anims if a.activity == activity]
        return min(got, key=lambda a: (len(a.modifiers), a.hidden, -a.weight), default=None)


def _walk(node, out: list):
    if isinstance(node, dict):
        if "_class" in node:
            out.append(node)
        for v in node.values():
            _walk(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk(v, out)


def model_info(text: str) -> ModelInfo:
    """The meshes, levels of detail, idle animation and attachments of a decompiled `.vmdl`."""
    nodes: list[dict] = []
    _walk(parse_kv3(text), nodes)
    info = ModelInfo()
    for n in nodes:
        if n["_class"] == "RenderMeshFile" and n.get("filename"):
            name = n.get("name") or re.sub(r"\.\w+$", "", n["filename"].rsplit("/", 1)[-1])
            info.files.setdefault(name, n["filename"])
    groups = [n for n in nodes if n["_class"] == "LODGroup"]
    every = [r.get("mesh_name") for n in nodes if n["_class"] == "LODGroupAll" for r in n.get("mesh_references", [])]
    groups.sort(key=lambda g: float(g.get("switch_threshold", 0) or 0))
    for g in groups:
        names = [r.get("mesh_name") for r in g.get("mesh_references", []) if r.get("mesh_name")]
        info.lods.append([m for m in names + every if m in info.files])
    shown: set[str] = set()
    other: set[str] = set()
    for n in nodes:
        if n["_class"] == "BodyGroup":
            choices = [c for c in n.get("children", []) if isinstance(c, dict)]
            for k, c in enumerate(choices):
                (shown if k == 0 else other).update(m for m in c.get("meshes", []) if isinstance(m, str))
    info.hidden = other - shown
    info.lods = [[m for m in lod if m not in info.hidden] for lod in info.lods]
    if not info.lods:
        info.lods = [[m for m in info.files if m not in info.hidden]]
    for n in nodes:
        if n["_class"] == "AnimFile" and n.get("name") and n.get("activity_name") and not n.get("delta"):
            mods = [str(c.get("activity_name") or "?") for c in n.get("children", [])
                    if isinstance(c, dict) and c.get("_class") == "ActivityModifier"]
            info.anims.append(Anim(n["name"], n["activity_name"], tuple(mods), float(n.get("activity_weight", 1) or 1),
                                   bool(n.get("looping")), bool(n.get("hidden")), n.get("weight_list_name") or ""))
        elif n["_class"] == "WeightList" and n.get("name"):
            info.parts[n["name"]] = {str(w["bone"]): float(w.get("weight", 0) or 0) for w in n.get("weights", [])
                                     if isinstance(w, dict) and w.get("bone")}
        elif n["_class"] == "Attachment" and n.get("name"):
            info.attachments[n["name"]] = (n.get("parent_bone", ""), list(n.get("relative_origin", [0, 0, 0])),
                                           list(n.get("relative_angles", [0, 0, 0])))
    # The plain idle: no activity modifier (those are idles with an item or a buff), the heaviest of those.
    idles = [a for a in info.anims if a.activity == "ACT_DOTA_IDLE" and not a.hidden]
    plain = [a for a in idles if not a.modifiers and "_alt" not in a.name] or idles
    if plain:
        info.idle = max(plain, key=lambda a: a.weight).name
    return info
