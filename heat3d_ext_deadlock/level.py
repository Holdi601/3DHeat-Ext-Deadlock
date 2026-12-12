"""
Deadlock's map as a level for the viewer: the city's streets, rooftops,
walls and stairs as the heroes collide with them, the trees and props they
stand behind, and the shrines - in the frame the Deadlock demo tables are
drawn in.

Everything comes from the user's own install, read offline by Source2Viewer's
command line: the map's collision mesh (`maps/<map>/world_physics`) and its
entity lumps (where each shrine stands, with its model from `pak01_dir.vpk`).

The collision mesh is what a hero walks on and hides behind, without the
decoration - what a heatmap wants under it. It is kept whole by default
(`detail` 0: about 2.8 million triangles for the normal map); the viewer
thins it itself on loading. Invisible walls (player and NPC clips, sky clips)
and the sky are left out, and so is everything outside the play area (the
skybox's far scenery).

Each surface becomes two parts, by its faces' normals: `ground:<surface>`
(faces at most about 45 degrees off level: streets, floors, rooftops, stairs)
and `structure:<surface>` (walls and the rest). Surfaces by what the game
calls them: `world` (the city), `props` (what the camera sees through: trees,
lamps, fences), `foliage`, `glass`, `cover` (what blocks sight only).

Source2Viewer writes glTF in metres with Y up: (Y, Z, X) of the game's units,
scaled by 0.0254. That is undone, and the result written the way the viewer
draws the Deadlock demo tables (their `heat3d` hints): game units, (X, Z, -Y).
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from . import glb, install
from .entities import Entity, entities_of

#: glTF metres of Source2Viewer's export -> game units.
INCH = 0.0254
#: A face whose normal is at least this far up is ground.
GROUND = 0.7
#: The play area, game units: the minimap spans -10752..10752 on both axes; heroes stand between about -1000 and 5000.
PLAY_XY = 11500.0
PLAY_Z = (-3000.0, 9000.0)
#: The maps cut to that play area (their skybox scenery left out); any other map (the hideout) is kept whole,
#: as its rooms lie elsewhere in the world.
PLAY_AREA_MAPS = ("dl_midtown",)
GENERATOR = "heat3d_ext_deadlock"
#: Entities drawn with their model, by class, and the part each goes to.
BUILDINGS = {
    "destroyable_building": "shrine",
}


def to_game(gl: np.ndarray) -> np.ndarray:
    """Source2Viewer's glTF metres (Y up) -> the game's units (Z up)."""
    return np.stack([gl[:, 2], gl[:, 0], gl[:, 1]], axis=1) / INCH


def to_viewer(game: np.ndarray) -> np.ndarray:
    """The game's frame -> the frame the Deadlock tables are drawn in: (X, Z, -Y)."""
    return np.stack([game[:, 0], game[:, 2], -game[:, 1]], axis=1)


def surface_of(node: str) -> str | None:
    """A physics group's surface; None for invisible walls (clips) and the sky."""
    n = node.lower()
    if "clip" in n or "sky" in n:
        return None
    if "glass" in n or "window" in n:
        return "glass"
    if "citadel_foliage" in n:
        return "foliage"
    if "camera_can_pass_through" in n or "passbullets" in n:
        return "props"
    if "blocklos" in n and "solid" not in n:
        return "cover"
    return "world"


def _up(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    a, b, c = (points[triangles[:, k]] for k in range(3))
    normal = np.cross(b - a, c - a)
    length = np.linalg.norm(normal, axis=1)
    return np.divide(normal[:, 2], length, out=np.zeros(len(length)), where=length > 0)


def in_play(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """Which triangles (game frame) have their centre in the play area."""
    if not len(triangles):
        return np.zeros(0, dtype=bool)
    c = points[triangles].mean(axis=1)
    return (np.abs(c[:, 0]) <= PLAY_XY) & (np.abs(c[:, 1]) <= PLAY_XY) & (c[:, 2] >= PLAY_Z[0]) & (c[:, 2] <= PLAY_Z[1])


def terrain_parts(meshes: list[tuple[str, np.ndarray, np.ndarray]],
                  clip: bool = True) -> dict[str, list[tuple[np.ndarray, np.ndarray]]]:
    """The collision mesh as parts in the game's frame: `ground:<surface>` and `structure:<surface>`; with `clip`,
    the play area only."""
    out: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {}
    for node, gl, triangles in meshes:
        surface = surface_of(node)
        if surface is None or not len(triangles):
            continue
        game = to_game(gl)
        if clip:
            triangles = triangles[in_play(game, triangles)]
        if not len(triangles):
            continue
        up = _up(game, triangles)
        for kind, keep in (("ground", up >= GROUND), ("structure", up < GROUND)):
            if keep.any():
                out.setdefault(f"{kind}:{surface}", []).append((game, triangles[keep]))
    return out


def cluster(points: np.ndarray, triangles: np.ndarray, cell: float) -> tuple[np.ndarray, np.ndarray]:
    """
    Fewer triangles by vertex clustering: every point snaps to the mean of the
    points in its `cell`-sized cube; triangles that collapse or repeat go.
    `cell` <= 0 leaves the mesh as it is.
    """
    if cell <= 0 or not len(triangles):
        return points, triangles
    keys = np.floor(points / cell).astype(np.int64)
    _, group, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    group = group.reshape(-1)
    merged = np.zeros((len(counts), 3))
    np.add.at(merged, group, points)
    merged /= counts[:, None]
    tris = group[triangles]
    alive = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
    tris = tris[alive]
    if len(tris):
        _, first = np.unique(np.sort(tris, axis=1), axis=0, return_index=True)
        tris = tris[np.sort(first)]
    used = np.unique(tris)
    remap = np.full(len(merged), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return merged[used], remap[tris]


def compact(points: np.ndarray, triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Only the points the triangles use."""
    used = np.unique(triangles)
    remap = np.full(len(points), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return points[used], remap[triangles]


def model_mesh(meshes: list[tuple[str, np.ndarray, np.ndarray]]) -> tuple[np.ndarray, np.ndarray] | None:
    """A model's export as one mesh in model space (game units)."""
    points, tris, offset = [], [], 0
    for _, gl, t in meshes:
        if not len(t):
            continue
        points.append(to_game(gl))
        tris.append(t + offset)
        offset += len(gl)
    if not points:
        return None
    return np.concatenate(points), np.concatenate(tris)


@dataclass
class Level:
    parts: list[tuple[str, np.ndarray, np.ndarray]]
    buildings: int = 0
    missing: list[str] = field(default_factory=list)


def build(
    terrain: list[tuple[str, np.ndarray, np.ndarray]],
    entities: list[Entity],
    models: dict[str, tuple[np.ndarray, np.ndarray] | None],
    detail: float = 0.0,
    building_detail: float = 4.0,
    clip: bool = True,
) -> Level:
    """The level from the physics export (glTF meshes), the map's entities and their models; parts sorted by name."""
    grouped = terrain_parts(terrain, clip)
    thinned: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    buildings = 0
    missing: set[str] = set()
    for e in entities:
        part = BUILDINGS.get(e.classname)
        if part is None:
            continue
        mesh = models.get(e.model)
        if mesh is None:
            missing.add(e.model or e.classname)
            continue
        if e.model not in thinned:
            thinned[e.model] = cluster(mesh[0], mesh[1], building_detail)
        points, tris = thinned[e.model]
        grouped.setdefault(f"structure:{part}", []).append((e.place(points), tris))
        buildings += 1
    parts = []
    for name, pieces in sorted(grouped.items()):
        offset, points, tris = 0, [], []
        for p, t in pieces:
            p, t = compact(p, t)
            points.append(p)
            tris.append(t + offset)
            offset += len(p)
        p, t = np.concatenate(points), np.concatenate(tris)
        if detail > 0 and not name.startswith("structure:shrine"):
            p, t = cluster(p, t, detail)
        parts.append((name, to_viewer(p).astype(np.float32), t))
    return Level(parts, buildings, sorted(missing))


def _vmdl_c(model: str) -> str:
    return model[:-5] + ".vmdl_c" if model.endswith(".vmdl") else model + "_c"


def read_lumps(tool: Path, vpk: Path, tmp: Path) -> dict[str, str]:
    """The map's entity lumps as text, by name (`default_ents`, and the prefabs' lumps)."""
    install.run(tool, vpk, [f"maps/{vpk.stem}/entities/"], tmp / "entities", extensions="vents_c")
    return {f.stem.split("#")[0]: f.read_text(encoding="utf-8", errors="replace") for f in (tmp / "entities").rglob("*.vents")}


def all_entities(lumps: dict[str, str]) -> list[Entity]:
    """Every lump's entities: Deadlock's map has no world layers that start hidden, its other lumps are prefabs'."""
    from .entities import read_entities

    out = entities_of({"default_ents": lumps.get("default_ents", "")})
    for name, text in sorted(lumps.items()):
        if name != "default_ents":
            out += read_entities(text)
    return out


def export_map(
    name: str,
    out: str | Path,
    game: str | None = None,
    source2viewer: str | None = None,
    detail: float = 0.0,
    say: Callable[[str], None] = lambda _: None,
) -> str:
    """Writes the map's level to `out`; returns a line saying what it holds."""
    folder = install.game_folder(game)
    vpk = install.find_vpk(name, folder)
    tool = install.find_source2viewer(source2viewer)
    stem = vpk.stem
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        say(f"reading {vpk.name}: collision mesh and entities")
        (tmp / "map").mkdir()
        run = install.run(tool, vpk, [f"maps/{stem}/world_physics.vmdl_c"], tmp / "map" / "world_physics.glb")
        found = sorted((tmp / "map").rglob("*.glb"), key=lambda f: f.stat().st_size, reverse=True)
        if run.returncode != 0 or not found:
            raise RuntimeError(f"Source2Viewer did not export {stem}'s collision mesh:\n{run.stdout[-800:]}{run.stderr[-800:]}")
        doc, blob = glb.read(found[0])
        terrain = glb.meshes(doc, blob)
        del blob
        entities = all_entities(read_lumps(tool, vpk, tmp))
        wanted = sorted({e.model for e in entities if e.model and e.classname in BUILDINGS})
        models: dict[str, tuple[np.ndarray, np.ndarray] | None] = {}
        if wanted:
            say(f"reading {len(wanted)} models from pak01_dir.vpk")
            install.run(tool, folder / "pak01_dir.vpk", [_vmdl_c(m) for m in wanted], tmp / "models")
            for m in wanted:
                path = tmp / "models" / Path(m).with_suffix(".glb")
                if path.exists():
                    models[m] = model_mesh(glb.meshes(*glb.read(path)))
    say("building the level")
    level = build(terrain, entities, models, detail=detail, clip=stem.lower() in PLAY_AREA_MAPS)
    if not level.parts:
        raise RuntimeError(f"{stem}'s collision mesh has nothing but invisible walls")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    from . import __version__

    glb.write(out, level.parts, generator=GENERATOR,
              extras={"source": "heat3d-deadlock", "version": __version__, "gameBuild": install.game_build(folder), "map": stem})
    triangles = sum(len(t) for _, _, t in level.parts)
    ground = sum(len(t) for n, _, t in level.parts if n.startswith("ground:"))
    line = f"{out}: {stem}, {triangles:,} triangles ({ground:,} ground) in {len(level.parts)} parts; {level.buildings} shrines"
    if level.missing:
        line += f"; {len(level.missing)} model(s) not found, left out: {', '.join(level.missing[:5])}"
    return line
