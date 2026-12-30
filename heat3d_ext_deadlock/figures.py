"""
Deadlock's heroes and lane troopers from your own install, as a local model pack for the 3DHeat viewer.

Who is built comes from the game's scripts (`roster.py`); each model is exported by Source2Viewer's CLI to glTF with
its materials, its coarser levels of detail come from the decompiled mesh files (`figure_parts.py`). Deadlock keeps
each animation in a file of its own (`moves.py`, `nmclip.py`), and which one an ability plays in the hero's animation
graph (`animgraph.py`): the figure stands in the first frame of its idle, its
joints and every clip go into the pack as the Dota tool writes them (`skeleton.py`). The pack is for this machine only.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Callable

import numpy as np

from . import figure_parts as fp
from . import animgraph, glb, modelpack, moves, nmclip, portrait, roster, s2tex, skeleton, vmdl
from .install import game_build
from .vpk import Vpk

GAME = "deadlock"
SCRIPTS = ("scripts/heroes.vdata_c", "scripts/abilities.vdata_c", "scripts/npc_units.vdata_c")
#: A loop whose figure goes faster than this (m/s) runs; slower is sway.
RUNS = 0.3
#: Where the ability pictures are (their `.psd` name in the scripts is a compiled texture here).
PICTURES = "panorama/images/"


def rest_of(doc: dict) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Each node's place on its parent at rest in a glTF export: name -> (translation, rotation)."""
    return {n["name"]: (np.array(n.get("translation", [0, 0, 0]), float), np.array(n.get("rotation", [0, 0, 0, 1]), float))
            for n in doc.get("nodes", []) if n.get("name")}


def first_frame(clip: nmclip.Clip) -> dict[str, tuple[np.ndarray | None, np.ndarray | None]]:
    """Each joint's place in a clip's first frame (None where the clip does not key it)."""
    out = {}
    for name, keys in clip.keys.items():
        t = keys.get("position")
        r = keys.get("rotation")
        out[name] = (t[1][0] if t else None, r[1][0] if r else None)
    return out


def idle_world(doc: dict, frame: dict[str, tuple]) -> dict[str, np.ndarray]:
    """Every node's world matrix (glTF metres) with the joints of `frame` in their first-frame place."""
    nodes = doc.get("nodes", [])
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    out: dict[int, np.ndarray] = {}

    def world(i: int) -> np.ndarray:
        if i not in out:
            t, r, s = fp._trs(nodes[i])
            got = frame.get(nodes[i].get("name", ""))
            if got is not None:
                t = got[0] if got[0] is not None else t
                r = got[1] if got[1] is not None else r
            m = fp._matrix(t, r, skeleton.seen(s))
            out[i] = world(parent[i]) @ m if i in parent else m
        return out[i]

    return {n["name"]: world(i) for i, n in enumerate(nodes) if n.get("name")}


def sampled(clip: nmclip.Clip, body: skeleton.Export, sk: skeleton.Skeleton, of: dict[int, int], fps: float,
            loop: bool) -> skeleton.Clip:
    """A clip as the pack writes it: per joint of `sk` its keys at `fps`, translations at the unit's size."""
    n = max(1, int(round(clip.seconds * fps)) + 1)
    at = np.linspace(0.0, clip.seconds, n)
    node = {name: i for i, name in enumerate(body.names)}
    tracks: dict[int, list] = {}
    for name, keys in clip.keys.items():
        j = of.get(node.get(name, -1))
        if j is None:
            continue
        tr: list = [None, None, None]
        for k, what in ((0, "position"), (1, "rotation")):
            if what in keys:
                ts, vs = keys[what]
                tr[k] = skeleton._at(ts, np.asarray(vs, float), at, k == 1, False)
        if tr[0] is not None:
            tr[0] = tr[0] * sk.scale
        tracks[j] = tr
    out = skeleton.in_place(sk, skeleton.Clip(clip.seconds, tracks, loop=loop))
    if loop and out.speed is None and clip.speed > RUNS:
        out.speed = clip.speed * sk.scale
    return out


def clip_sources(tool: Path, pak: Path, files: list[str], out: Path) -> dict[str, Path]:
    """Each clip file (`.vnmclip_c`) written out by Source2Viewer: clip file -> its animation DMX."""
    got: dict[str, Path] = {}
    for k in range(0, len(files), 60):
        fp._run([str(tool), "-i", str(pak), "-d", "-f", ",".join(files[k:k + 60]), "-o", str(out)])
    for f in files:
        doc = out / f[: -len("_c")]
        if not doc.is_file():
            continue
        source = (vmdl.parse_kv3(doc.read_text("utf-8", "replace")) or {}).get("m_sourceFilename", "")
        dmx = out / source if source else None
        if dmx is not None and dmx.is_file():
            got[f] = dmx
    return got


#: The heroes' animation graphs, and the skeleton file a decompiled model names.
GRAPHS = "animgraphs/animgraph2/hero/"
SKELETON = re.compile(r'"([^"]+\.vnmskel)"')


def graphs(tool: Path, pak: Path, out: Path) -> Callable[[str], "animgraph.Graph | None"]:
    """The heroes' animation graphs, written out by Source2Viewer."""
    fp._run([str(tool), "-i", str(pak), "-d", "-f", GRAPHS, "-e", "vnmgraph_c", "-o", str(out)])
    return animgraph.loader(out)


def body_parts(tool: Path, pak: Path, model_text: str, out: Path) -> dict[str, set[str]]:
    """The parts of the body the hero's animation layers move, by name: the bones of each."""
    m = SKELETON.search(model_text)
    if not m:
        return {}
    fp._run([str(tool), "-i", str(pak), "-d", "-f", m.group(1) + "_c", "-o", str(out)])
    f = out / m.group(1)
    return animgraph.masks(f.read_text("utf-8", "replace")) if f.is_file() else {}


def export(tool: Path, pak: Path, models: list[str], out: Path) -> None:
    """Source2Viewer exporting `models` (their finest level, with materials; no animations: those are files of their
    own) to `out` as .glb."""
    for k in range(0, len(models), 12):
        batch = models[k:k + 12]
        fp._run([str(tool), "-i", str(pak), "-d", "-f", ",".join(fp._vmdl_c(m) for m in batch), "-o", str(out),
                 "--gltf_export_format", "glb", "--gltf_export_materials"])


def read_scripts(tool: Path, pak: Path, work: Path) -> tuple[dict, dict, dict]:
    """heroes, npc_units and abilities as KeyValues3, written out by Source2Viewer."""
    fp._run([str(tool), "-i", str(pak), "-d", "-f", ",".join(SCRIPTS), "-o", str(work)])

    def one(name: str) -> dict:
        f = work / "scripts" / name
        return vmdl.parse_kv3(f.read_text("utf-8", "replace")) if f.is_file() else {}

    return one("heroes.vdata"), one("npc_units.vdata"), one("abilities.vdata")


def write_pack(citadel: Path, tool: Path, out_dir: Path, *, source: str, only: list[str] | None = None,
               fps: float = skeleton.FPS, say: Callable[[str], None] = print, work: Path | None = None) -> dict:
    """The model pack of every hero and trooper (`only`: those whose id or name holds one of these) in `out_dir`."""
    pak = citadel / "pak01_dir.vpk"
    build = game_build(citadel)
    entries = list(Vpk(pak).entries)
    clip_files = moves.files(entries)
    every_file = set(entries)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        tmp = Path(tmp)
        hero_file, unit_file, ability_file = read_scripts(tool, pak, tmp / "s")
        wanted = roster.collect(hero_file, unit_file, ability_file)
        if only:
            wanted = [w for w in wanted if any(o.lower() in w["id"] or o.lower() == w["name"].lower() for o in only)]
        models = sorted({w["model"] for w in wanted})
        say(f"reading {len(models)} models for {len(wanted)} heroes and troopers")
        infos = fp.decompile(tool, pak, models, tmp / "d")
        export(tool, pak, models, tmp / "m")
        load = graphs(tool, pak, tmp / "g") if any(w["kind"] == "hero" for w in wanted) else None
        images = s2tex.Images(tmp / "m", s2tex.MODEL_SIDE, s2tex.MODEL_SURFACE_SIDE)
        units: dict[str, dict] = {}
        failed: list[str] = []
        flat: list[str] = []
        plain: list[str] = []

        def one(w: dict) -> None:
            gl = fp._glb_of(tmp / "m", w["model"])
            if not gl.exists():
                failed.append(w["id"])
                return
            doc, blob = glb.read(gl)
            plan = moves.plan(clip_files.get(moves.folder_of(w["model"], w["aliases"][0], clip_files), {}), w["abilities"])
            masks: dict[str, str] = {}
            came = {name: moves.came_from(name, f) for name, (f, _) in plan.items()}
            parts_of: dict[str, set[str]] = {}
            told = tmp / "d" / w["model"]
            model_text = told.read_text("utf-8", "replace") if w["kind"] == "hero" and told.is_file() else ""
            graph = animgraph.graph_of(model_text)
            if load is not None and graph and load(graph) is not None:
                try:
                    plan, masks, came = moves.from_graph(plan, w["abilities"], animgraph.Player(graph, load), every_file)
                except (AttributeError, IndexError, KeyError, TypeError, ValueError) as ex:  # a graph of a new shape
                    say(f"  {w['id']}: animation graph not understood ({type(ex).__name__}: {ex}), clips are found by name")
                parts_of = body_parts(tool, pak, model_text, tmp / "b") if masks else {}
            elif w["kind"] == "hero":
                say(f"  {w['id']}: no animation graph read, its abilities' clips are found by name")
            dmx_of = clip_sources(tool, pak, sorted({f for f, _ in plan.values()}), tmp / "c")
            rest = rest_of(doc)
            read: dict[str, nmclip.Clip] = {}
            for name, (f, _loop) in plan.items():
                if f in dmx_of:
                    c = nmclip.read(dmx_of[f].read_bytes())
                    nmclip.to_export(c, rest)
                    read[name] = c
            frame = first_frame(read["idle"]) if "idle" in read else {}
            pose = idle_world(doc, frame) if frame else None
            body = skeleton.Export(doc, blob)
            node = {n: i for i, n in enumerate(body.names)}
            idle = {node[n]: [None if t is None else t[None], None if r is None else r[None], None]
                    for n, (t, r) in frame.items() if n in node}
            sk, of = skeleton.skeleton(body, idle or None, w["scale"])
            joints = sk.index()

            def parts(painter):
                skin = skeleton.Skin(sk)

                def take(level, p, t, names, js, ws):
                    skin.add(level, "", fp.to_figure(p, w["scale"]), t, np.array([joints.get(n, 0) for n in names])[js], ws)

                return (*fp.model_lods(tmp / "m", tmp / "d", w["model"], infos.get(w["model"]), pose=pose,
                                       painter=painter, scale=w["scale"], take=take), skin)

            painter = s2tex.Painter(images)
            try:
                lods, rig, skin = parts(painter)
            except Exception as ex:  # noqa: BLE001 - materials that do not read: the model in one colour
                say(f"  {w['id']}: materials not read ({ex})")
                painter = None
                lods, rig, skin = parts(None)
            if pose is not None:
                rig.pose = plan["idle"][0].rsplit("/", 1)[-1].split(".")[0]
            levels = [[(fp.to_figure(p, w["scale"]), t) for p, t in level] for level in lods]
            if not levels or not levels[0]:
                failed.append(w["id"])
                return
            built = modelpack.build_lods(levels)
            meta = {"unit": w["id"], "kind": w["kind"], "domain": "person", "anchor": "ground", "pivots": {}}
            asset = {"source": source, "version": 1, "game": GAME, "gameBuild": build, "unit": w["id"], "scale": 1}
            modelpack.write_unit_glb(out_dir / f"{w['id']}.glb", built, meta, asset,
                                     None if painter is None or painter.empty else painter, skin)
            key = f"{w['model']}|{w['scale']}|{build}|lods{modelpack.FORMAT}"
            entry = modelpack.unit_entry(w["id"], built, kind=w["kind"], domain="person", name=w["name"],
                                         aliases=w["aliases"], type_word=w["kind"], source_key=key, model=w["model"],
                                         modelScale=w["scale"], joints=len(skin.kept))
            clips = {name: sampled(c, body, sk, of, fps, plan[name][1]) for name, c in read.items()}
            for name, clip in clips.items():
                bones = parts_of.get(masks.get(name, ""))
                if bones:
                    clip.only = {of[node[b]] for b in bones if node.get(b, -1) in of} or None
                if name.startswith("cast:"):  # it goes off so long after the cast began
                    clip.event_at = w["abilities"].get(name[5:], {}).get("castPoint")
            if "death" in clips:
                clips["death"].end, clips["death"].away = skeleton.ending(sk, skin, clips["death"])
            if clips:
                skeleton.write_clips(out_dir / f"{w['id']}.clips.glb", sk, skin.kept, clips, source)
                entry["clips"] = skeleton.clips_entry(f"{w['id']}.clips.glb", clips, fps)
                for name, e in entry["clips"]["names"].items():
                    e["from"] = came.get(name, "name")
                    e["clip"] = plan[name][0].rsplit("/", 1)[-1].split(".")[0]
            bare = [] if painter is None else sorted({k.name for k in painter.looks if k.image is None and k.kind != "glass"})
            if bare or painter is None:
                flat.append(f"{w['id']} ({', '.join(bare) or 'all'})")
            rim = max((k.rim for k in (painter.looks if painter is not None else []) if k.rim), default=None)
            if rim is not None and rim[0] >= 0.01:
                entry["look"] = {"rim": {"strength": round(rim[0], 3), "colour": list(rim[1])}}
            r = fp.rig_entry(rig, w["scale"])
            if r is not None:
                entry["rig"] = r
            units[w["id"]] = entry
            try:
                differ = portrait.draw(out_dir / f"{w['id']}.glb", out_dir / "portraits" / f"{w['id']}.webp", fp.head_of(sk, r))
                if differ < portrait.ONE_COLOUR:
                    plain.append(f"{w['id']} ({differ:.0f})")
                entry["portrait"] = f"portraits/{w['id']}.webp"
            except (ValueError, OSError, KeyError) as ex:
                say(f"  {w['id']}: no portrait ({ex})")

        for w in wanted:
            try:
                one(w)
            except Exception as ex:  # noqa: BLE001 - one unit that fails never costs the others
                say(f"  {w['id']}: not made ({type(ex).__name__}: {ex})")
                units.pop(w["id"], None)
                failed.append(w["id"])
        if flat:
            say(f"materials without a texture (drawn in one colour): {'; '.join(flat)}")
        if plain:
            say(f"nearly one colour, worth a look: {', '.join(plain)}")
        every = every_ability(ability_file)
        icons = write_icons(tool, pak, out_dir, every, tmp / "i")
    if units:
        if only:
            units = {**modelpack.read_units(out_dir), **units}
        modelpack.write_index(out_dir, GAME, build, source, units, icons, icon_kinds(every))
    return {"units": units, "failed": failed}


#: The plain sign: what a cast shows whose ability has no picture in the game (a jump, a dash).
SIGN = "icons/_sign.webp"
ICON_SIDE = 96


def every_ability(ability_file: dict) -> dict[str, str]:
    """Every ability and item (`upgrade_*`) of the scripts: id -> its picture ("" for none)."""
    return {aid: roster.picture(e) for aid, e in ability_file.items() if isinstance(e, dict) and aid != "generic_data_type"}


def icon_kinds(ids) -> dict[str, str]:
    """What an icon is, where it is not a hero's ability: `item` for a shop item (`upgrade_*`)."""
    return {aid: "item" for aid in ids if aid.startswith("upgrade_")}


def write_sign(folder: Path) -> str:
    """The plain sign: a grey disc with a light ring, drawn here."""
    from PIL import Image, ImageDraw

    n = ICON_SIDE * 2
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((6, 6, n - 6, n - 6), fill=(70, 74, 80, 255), outline=(205, 210, 215, 255), width=10)
    d.ellipse((n * 0.42, n * 0.42, n * 0.58, n * 0.58), fill=(205, 210, 215, 255))
    (folder / "icons").mkdir(parents=True, exist_ok=True)
    im.resize((ICON_SIDE, ICON_SIDE), Image.LANCZOS).save(folder / SIGN, quality=90, method=4)
    return SIGN


def write_icons(tool: Path, pak: Path, folder: Path, every: dict[str, str], work: Path) -> dict[str, str]:
    """Each ability's and item's picture as `icons/<name>.webp` (`every`: id -> picture, `every_ability`); id -> file.
    An id without a picture in the game gets the plain sign, which is also `_sign`."""
    from PIL import Image

    names = sorted({v for v in every.values() if v})
    for k in range(0, len(names), 100):
        fp._run([str(tool), "-i", str(pak), "-d", "-f", ",".join(f"{PICTURES}{n}_psd.vtex_c" for n in names[k:k + 100]),
                 "-o", str(work)])
    out: dict[str, str] = {"_sign": write_sign(folder)}
    for aid, icon in sorted(every.items()):
        src = work / f"{PICTURES}{icon}_psd.png" if icon else None
        if src is None or not src.is_file():
            out[aid] = SIGN
            continue
        name = f"icons/{icon.rsplit('/', 1)[-1]}.webp"
        if not (folder / name).is_file():
            with Image.open(src) as im:
                im.convert("RGBA").resize((ICON_SIDE, ICON_SIDE), Image.LANCZOS).save(folder / name, quality=85, method=4)
        out[aid] = name
    return out
