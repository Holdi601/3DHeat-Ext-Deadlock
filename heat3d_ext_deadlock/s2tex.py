"""
Source 2 materials as what the 3DHeat viewer draws: one base-colour image per
material, a material colour, and how the material treats alpha.

Source2Viewer (ValveResourceFormat, MIT) exports a model or a map's world as
glTF with `--gltf_export_materials`: every texture a material uses as a PNG
beside it, and the material's own parameters (shader, flags, tints, texture
names) in the glTF material's `extras.vmat`. This module reads those
parameters itself rather than trusting the export's PBR guess:

- the base colour is the material's colour texture (`g_tColor`, `g_tColor1`,
  `g_tColorA`, `g_tLayer1Color`, `g_tColor0` ...), multiplied by its tint
  (`g_vColorTint`), through the tint mask where the material has one
  (`F_TINT_MASK`); tint and texture are both sRGB, so the product is taken as
  stored;
- alpha-tested materials (`F_ALPHA_TEST`, foliage, fences, grates) become
  glTF `MASK` with the game's cut-off, translucent ones `MASK` at one half,
  glass `BLEND`; additive effects, tool brushes, the sky and the black void
  are left out;
- decals (`F_OVERLAY`) are kept as `MASK` and lifted a little off the surface
  they lie on (see world_parts);
- Dota's terrain (`multiblend`, four layers painted per vertex) is split by
  the layer that wins each triangle, every piece in its own layer's texture;
  the true blend of the four goes into the vertex colour.

Surface maps (since CS2 1.9.0 / Dota 0.9.0), where the material has them:

- the normal map (`g_tNormal`, `g_tLayer1NormalRoughness`, Dota's
  `g_tNormal0-3`) as glTF `normalTexture`: Source2Viewer decodes it to a
  tangent-space RGB map with green pointing to the top of the image (glTF's
  convention, checked on the game's own maps), so it is kept as it is; a map
  stored in two channels gets its blue rebuilt, unused (black) texels are
  made flat, and Dota's bump strength (`g_flBumpStrength`) is the `scale`;
- a metal/roughness map (`metallicRoughnessTexture`: green roughness, blue
  metal, red ambient occlusion and then also `occlusionTexture`): CS2 keeps
  the roughness in the normal map's alpha (or, on weapons, in the red of
  `g_tMetalness`), the metal in the green of `g_tMetalness` and the occlusion
  in `g_tAmbientOcclusion`; Dota's heroes keep the metal in the blue of
  `g_tMasks1`, and Dota's Blinn-Phong specular (mask and exponent, `g_tMasks2`,
  `g_tSpecular`) is turned into a roughness by an approximation;
- what does not vary over the surface is written as `roughnessFactor` and
  `metallicFactor` instead of an image (`g_flMetalness` too).

Textures the glTF export leaves out (Dota's masks and specular maps, CS2's
second layer, tint masks) are read straight from the game's packages by
Source2Viewer (`fetch`).

Images are shrunk to a longest side of `max_side` (surface maps to
`surface_side`), written as JPEG (quality 85; surface maps 90 without chroma
subsampling, which would mix their channels) when opaque and PNG when alpha
is used, and stored once however many materials share
them. Everything a texture cannot give - a material with no
colour texture, a texture that did not decode - falls back to the material's
colour: a part is never left black or missing. Vertex colours (`COLOR_0`) are
sRGB, the material's colour times what the game paints per vertex.

This file is the same in the CS2 and the Dota tool.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import glb

#: Longest image side in a level (the viewer packs every level image into one atlas) and in a model.
LEVEL_SIDE = 512
MODEL_SIDE = 1024
#: Longest side of normal and metal/roughness images in a level and in a model's finest level (its coarser levels
#: draw without them).
LEVEL_SURFACE_SIDE = 256
MODEL_SURFACE_SIDE = 512
#: Decals are lifted this far (metres, glTF frame) off the surface they lie on.
DECAL_LIFT = 0.0254 * 0.5
#: Base colour textures, in the order they are looked for.
COLOR_KEYS = ("g_tColor", "g_tColor1", "g_tColorA", "g_tLayer1Color", "g_tColor0", "g_tAlbedo", "g_tBaseColor")
#: Water when nothing better is known (sRGB).
WATER = (0.30, 0.45, 0.44)
#: Foliage left white in its texture for the map to tint it per prop (which the export does not carry): a leaf green.
FOLIAGE_TINT = (0.42, 0.52, 0.28)
TINTED_FOLIAGE = re.compile(r"leaves|foliage|grass|bush|shrub|fern|ivy", re.I)
GLASS = (0.62, 0.70, 0.74)
GREY = (0.6, 0.6, 0.6)


def _jpeg(im, buf, **kw) -> None:
    """
    `im` saved as JPEG into `buf`. With `optimize` the encoder must hold the
    whole file at once, and Pillow gives it about one byte per pixel; a noisy
    map at quality 90 without chroma subsampling can need more ("Suspension
    not allowed here", OSError "broken data stream"). Then it is saved again
    with room for the raw pixels.
    """
    from PIL import ImageFile

    try:
        im.save(buf, "JPEG", **kw)
        return
    except OSError:
        if not kw.get("optimize"):
            raise
    buf.seek(0)
    buf.truncate()
    w, h = im.size
    old = ImageFile.MAXBLOCK
    ImageFile.MAXBLOCK = max(old, 3 * w * h + 65536)
    try:
        im.save(buf, "JPEG", **kw)
    finally:
        ImageFile.MAXBLOCK = old


@dataclass
class Surface:
    """A material's surface maps: image indices in Images.blobs, or constants where nothing varies."""

    normal: int | None = None
    scale: float = 1.0
    #: Green roughness, blue metal, red occlusion (when `ao`).
    mr: int | None = None
    ao: bool = False
    #: Constant roughness and metal: where there is no map, or the map's average (for the coarser levels).
    rough: float | None = None
    metal: float | None = None

    def key(self) -> tuple:
        return (self.normal, round(self.scale, 3), self.mr, self.ao, self.rough, self.metal)


@dataclass
class Look:
    """A material resolved: what is drawn and how."""

    name: str
    image: int | None = None
    #: sRGB 0..1: the image's average times the tint, or the tint alone.
    color: tuple[float, float, float] = GREY
    alpha: str = "OPAQUE"
    cutoff: float = 0.5
    double: bool = False
    kind: str | None = None
    water: bool = False
    decal: bool = False
    #: (scale u, scale v, offset u, offset v) applied to TEXCOORD_0.
    uv: tuple[float, float, float, float] = (1.0, 1.0, 0.0, 0.0)
    #: Dota terrain: one Look per layer, with the layer's own uv transform (scale, rotation degrees, offset).
    layers: list["Look"] = field(default_factory=list)
    #: How the layers are painted per vertex: "dota" (multiblend, TEXCOORD1) or "cs2" (two layers, TEXCOORD4).
    blend: str = ""
    rotate: float = 0.0
    #: The source's tint (sRGB) as it applies to vertices where there is no image.
    opacity: float = 1.0
    #: Normal and metal/roughness maps or constants (None: none known).
    surface: Surface | None = None
    #: Light along the outline the material adds (`rim_light`): (strength, sRGB colour); None for none.
    rim: tuple[float, tuple[float, float, float]] | None = None
    #: How the image was made (Images.make's arguments but the tint, and the tint).
    made: tuple | None = None
    #: The vertex colour multiplies the image (the material's `extras.tintByVertexColor`): the map's per-object
    #: tints ride in the vertices and the image stays one (world_parts).
    tint_vertex: bool = False


#: A hero material's rim light (`g_flRimLightScale` times the share of its surface its rim mask lets through) that
#: counts as full strength (1) in a pack's look hint; the strongest the game puts on a hero (Enigma's) is about this.
RIM_FULL = 8.0


def rim_light(shader: str, texs: dict, floats: dict, vecs: dict, images: "Images") -> tuple | None:
    """How strongly and in which colour `hero.vfx` lights a model's outline: its rim scale times the mean of its rim
    mask (the green of `g_tMasks2`; all of it where there is none), out of RIM_FULL."""
    if not shader.startswith("hero"):
        return None
    scale = float(floats.get("g_flRimLightScale", 0.0) or 0.0)
    if scale <= 0:
        return None
    mask = images.texture(texs.get("g_tMasks2")) if texs.get("g_tMasks2") else None
    share = float(mask[..., 1].mean()) / 255.0 if mask is not None else 1.0
    colour = tuple(round(c, 3) for c in _vec(vecs, "g_vRimLightColor"))
    return min(1.0, scale * share / RIM_FULL), colour


def _flags(vmat: dict) -> dict:
    return {k: v for k, v in (vmat.get("IntParams") or {}).items()}


class Images:
    """Base colour images: decoded from the export's PNGs, shrunk, tinted, encoded and stored once."""

    def __init__(self, folder: str | Path | list, max_side: int = LEVEL_SIDE, surface_side: int | None = None):
        """`surface_side`: write normal and metal/roughness maps up to this size (None: base colour only)."""
        folders = folder if isinstance(folder, list) else [folder]
        self.max_side = max_side
        self.surface_side = surface_side
        self.files: dict[str, Path] = {}
        for f in folders:
            self.add_folder(f)
        self._decoded: dict[tuple, np.ndarray | None] = {}
        #: Stems whose image has an alpha channel of its own (CS2 keeps the roughness there in its normal maps).
        self.alpha_stored: set[str] = set()
        self.blobs: list[tuple[bytes, str]] = []
        self._by_hash: dict[str, int] = {}
        self._made: dict[tuple, tuple[int, tuple]] = {}
        self._surfaces: dict[str, Surface | None] = {}
        self.failed: list[str] = []

    def add_folder(self, folder: str | Path) -> None:
        for p in Path(folder).rglob("*.png"):
            self.files.setdefault(p.stem.lower(), p)

    @staticmethod
    def stem(vtex: str) -> str:
        stem = Path(str(vtex).replace("\\", "/")).name
        stem = stem[: -len(".vtex")] if stem.lower().endswith(".vtex") else stem
        return stem.lower()

    def texture(self, vtex: str | None, side: int | None = None) -> np.ndarray | None:
        """A texture as RGBA uint8, its longest side at most `side` (max_side); None when the export has no such
        image."""
        if not vtex:
            return None
        side = side or self.max_side
        stem = self.stem(vtex)
        if (stem, side) in self._decoded:
            return self._decoded[(stem, side)]
        out = None
        path = self.files.get(stem)
        if path is not None:
            try:
                from PIL import Image

                with Image.open(path) as im:
                    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
                        self.alpha_stored.add(stem)
                    im.draft("RGBA", (side, side))
                    im = im.convert("RGBA")
                    w, h = im.size
                    if max(w, h) > side:
                        k = side / max(w, h)
                        size = (max(1, round(w * k)), max(1, round(h * k)))
                        # Colour and alpha apart: Pillow shrinks RGBA premultiplied, which blackens the colour
                        # under a low alpha - and Source 2 keeps other things than opacity there (masks, gloss).
                        rgb = im.convert("RGB").resize(size, Image.Resampling.BOX)
                        rgb.putalpha(im.getchannel("A").resize(size, Image.Resampling.BOX))
                        im = rgb
                    out = np.asarray(im, dtype=np.uint8).copy()
            except Exception as e:  # a broken or unreadable image: the material keeps its colour
                self.failed.append(f"{stem}: {e}")
        self._decoded[(stem, side)] = out
        return out

    def add(self, rgba: np.ndarray, alpha: bool, quality: int = 85, data: bool = False) -> int:
        """Stores an image once; `data`: a map whose channels are values, not colour (normal, metal/roughness) -
        written without JPEG's chroma subsampling, which would mix red and green (and turn a normal map's slopes)."""
        from PIL import Image

        buf = io.BytesIO()
        if alpha:
            Image.fromarray(rgba, "RGBA").save(buf, "PNG", compress_level=6)
            mime = "image/png"
        else:
            _jpeg(Image.fromarray(np.ascontiguousarray(rgba[..., :3]), "RGB"), buf, quality=quality,
                  optimize=True, **({"subsampling": 0} if data else {}))
            mime = "image/jpeg"
        data = buf.getvalue()
        key = hashlib.sha1(data).hexdigest()
        if key not in self._by_hash:
            self._by_hash[key] = len(self.blobs)
            self.blobs.append((data, mime))
        return self._by_hash[key]

    def make(self, vtex: str | None, tint=(1.0, 1.0, 1.0), mask: str | None = None, alpha: bool = False,
             cutoff: float = 0.5, glow: tuple | None = None) -> tuple[int | None, tuple[float, float, float] | None]:
        """
        The image of `vtex` times `tint` (through the tint mask's red channel
        where given): (image index, average sRGB colour of what is drawn), or
        (None, None) when the texture is missing. `glow` (detail_glow): marks
        the material adds over its colour.
        """
        tint = tuple(round(float(t), 4) for t in tint[:3])
        key = (str(vtex).lower(), tint, str(mask).lower() if mask else None, alpha, round(cutoff, 3), glow)
        if key in self._made:
            return self._made[key]
        rgba = self.texture(vtex)
        if rgba is None:
            self._made[key] = (None, None)
            return None, None
        img = rgba.astype(np.float32)
        t = np.array(tint, np.float32)
        if np.any(np.abs(t - 1) > 1e-3):
            m = self.texture(mask) if mask else None
            if m is not None:
                if m.shape[:2] != img.shape[:2]:
                    from PIL import Image

                    # Channel by channel: Pillow weights an RGBA image's colour by its alpha when it resizes,
                    # and the mask's alpha is not opacity (a mask whose alpha is 0 lost its red weight).
                    m = np.asarray(Image.merge("RGBA", [band.resize((img.shape[1], img.shape[0]), Image.Resampling.BILINEAR)
                                                        for band in Image.fromarray(m, "RGBA").split()]))
                w = m[..., :1].astype(np.float32) / 255.0
                img[..., :3] *= 1.0 + w * (t - 1.0)
            else:
                img[..., :3] *= t
        if glow is not None:
            add = self._glow(glow, img.shape[:2])
            if add is not None:
                img[..., :3] += add
        out = np.clip(img + 0.5, 0, 255).astype(np.uint8)
        seen = out[..., 3] >= cutoff * 255 if alpha else np.ones(out.shape[:2], bool)
        if not seen.any():
            seen = np.ones(out.shape[:2], bool)
        avg = tuple(float(v) / 255.0 for v in out[..., :3][seen].mean(axis=0))
        index = self.add(out, alpha)
        self._made[key] = (index, avg)
        return index, avg

    def _glow(self, glow: tuple, shape: tuple[int, int]) -> np.ndarray | None:
        """What `detail_glow` adds to a colour image of `shape`: the detail texture, tiled, where its mask is."""
        from PIL import Image

        detail, mask, strength, scale, tint = glow
        d, m = self.texture(detail), self.texture(mask)
        if d is None or m is None:
            return None
        h, w = shape
        m = np.asarray(Image.fromarray(m[..., 0]).resize((w, h), Image.Resampling.BILINEAR), np.float32) / 255.0
        y = ((np.arange(h) + 0.5) / h * scale[1] % 1.0 * d.shape[0]).astype(int)
        x = ((np.arange(w) + 0.5) / w * scale[0] % 1.0 * d.shape[1]).astype(int)
        return d[y][:, x, :3].astype(np.float32) * np.array(tint, np.float32) * strength * m[..., None]

    # --- surface maps -------------------------------------------------------------------------------------------

    def _channel(self, vtex: str | None, c: int) -> np.ndarray | None:
        t = self.texture(vtex, self.surface_side)
        return None if t is None else t[..., c].astype(np.float32) / 255.0

    def _value(self, spec):
        """A float, an array (0..1, one per texel) or None for one entry of a surface spec (see surface_spec)."""
        if spec is None:
            return None
        kind = spec[0]
        if kind == "const":
            return float(spec[1])
        if kind == "chan":
            return self._channel(spec[1], spec[2])
        if kind == "hero":
            # Dota's heroes: Blinn-Phong with a specular mask (Masks2 red) and an exponent (Masks2 alpha times the
            # material's exponent); roughness = the exponent's GGX equivalent, rougher where the mask is low.
            mask, exp = self._channel(spec[1], 0), self._channel(spec[1], 3)
            if mask is None:
                return None
            n = 1.0 + exp * float(spec[2])
            r = (2.0 / (n + 2.0)) ** 0.25
            return np.clip(1.0 - (1.0 - r) * np.clip(2.0 * mask, 0.0, 1.0), 0.0, 1.0)
        if kind == "spec":
            # Dota's world: a specular mask (red) times the material's intensity; rougher where there is less.
            mask = self._channel(spec[1], 0)
            if mask is None:
                return None
            return np.clip(1.0 - 0.9 * mask * float(spec[2]), 0.45, 1.0)
        return None

    def surface(self, spec: dict | None) -> Surface | None:
        """
        A material's surface maps from `spec` ({normal: vtex, scale, rough_alpha: bool, rough, metal, ao}, see
        surface_spec): the normal map as an RGB image (None when flat), the metal/roughness image (None when
        nothing varies: then the constants), stored once. None when nothing is known.
        """
        if not spec or not self.surface_side:
            return None
        key = json.dumps(spec, sort_keys=True)
        if key in self._surfaces:
            return self._surfaces[key]
        out = Surface(scale=float(spec.get("scale", 1.0)))
        found = False
        nrm = self.texture(spec.get("normal"), self.surface_side)
        rough = self._value(spec.get("rough"))
        if nrm is not None:
            found = True
            if spec.get("rough_alpha") and self.stem(spec["normal"]) in self.alpha_stored:
                rough = nrm[..., 3].astype(np.float32) / 255.0
            rgb = normal_rgb(nrm)
            if rgb is not None:
                out.normal = self.add(rgb, False, quality=90, data=True)
        values = {"rough": rough, "metal": self._value(spec.get("metal")), "ao": self._value(spec.get("ao"))}
        for k, v in values.items():
            if isinstance(v, np.ndarray):
                found = True
                if float(v.max() - v.min()) < 2.5 / 255:  # the same everywhere: a constant
                    values[k] = float(v.mean())
            elif v is not None:
                found = True
        if isinstance(values["ao"], float):
            values["ao"] = None  # an even occlusion changes nothing the viewer draws
        maps = {k: v for k, v in values.items() if isinstance(v, np.ndarray)}
        if maps:
            from PIL import Image

            h, w = max((v.shape for v in maps.values()), key=lambda hw: hw[0] * hw[1])

            def plane(v, default):
                if v is None:
                    return np.full((h, w), default, np.float32)
                if isinstance(v, float):
                    return np.full((h, w), v, np.float32)
                if v.shape != (h, w):
                    im = Image.fromarray(np.clip(v * 255 + 0.5, 0, 255).astype(np.uint8), "L")
                    return np.asarray(im.resize((w, h), Image.Resampling.BILINEAR), np.float32) / 255.0
                return v

            rgb = np.stack([plane(values["ao"], 1.0), plane(values["rough"], 1.0), plane(values["metal"], 0.0)], -1)
            out.mr = self.add(np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8), False, quality=90, data=True)
            out.ao = values["ao"] is not None
        # The constants (the maps' averages where there are maps): what a coarse level or an untextured part draws.
        out.rough = None if values["rough"] is None else round(float(np.mean(values["rough"])), 3)
        out.metal = None if values["metal"] is None else round(float(np.mean(values["metal"])), 3)
        result = out if found and (out.normal is not None or out.mr is not None or out.rough is not None
                                   or out.metal is not None) else None
        self._surfaces[key] = result
        return result


def normal_rgb(rgba: np.ndarray) -> np.ndarray | None:
    """
    A decoded tangent-space normal map as RGB (green up, as stored), or None
    when it is flat. Two-channel maps (blue not stored) get their blue
    rebuilt; texels that hold no normal (black, outside the model's islands)
    are made flat; every texel is put back to unit length.
    """
    a = rgba.astype(np.float32)
    x = a[..., 0] / 127.5 - 1.0
    y = a[..., 1] / 127.5 - 1.0
    if float(a[..., 2].mean()) < 64.0 and float(a[..., 0].std()) > 1.0:
        # Blue not stored (BC5 / two channels): rebuilt from red and green.
        z = np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0))
    else:
        z = a[..., 2] / 127.5 - 1.0
    length = np.sqrt(x * x + y * y + z * z)
    empty = (length < 0.5) | (z < -0.05)
    x[empty], y[empty], z[empty] = 0.0, 0.0, 1.0
    length = np.sqrt(x * x + y * y + z * z)
    n = np.stack([x, y, z], -1) / length[..., None]
    if float(np.abs(n[..., :2]).max()) < 0.02:
        return None
    return np.clip((n * 0.5 + 0.5) * 255.0 + 0.5, 0, 255).astype(np.uint8)


def _vec(vecs: dict, key: str, default=(1.0, 1.0, 1.0)) -> tuple:
    v = vecs.get(key)
    return tuple(float(x) for x in v[:3]) if v else default


def _has_alpha(images: Images, vtex: str | None) -> bool:
    t = images.texture(vtex)
    return t is not None and bool((t[..., 3] < 250).mean() > 0.002)


def surface_spec(shader: str, texs: dict, floats: dict, flags: dict, layer: int | None = None) -> dict | None:
    """
    Where a material keeps its normal, roughness, metal and occlusion (for
    Images.surface); `layer`: one of Dota's four painted layers (0-3) or
    CS2's two (1, 2). None for a material without any.
    """
    spec: dict = {}
    if shader.startswith("csgo_"):
        if layer == 2:
            spec["normal"] = texs.get("g_tLayer2NormalRoughness")
            ao = texs.get("g_tLayer2AmbientOcclusion")
        else:
            spec["normal"] = next((texs[k] for k in ("g_tNormal", "g_tNormalRoughness", "g_tLayer1NormalRoughness",
                                                     "g_tNormalA", "g_tNormal1") if k in texs), None)
            ao = texs.get("g_tAmbientOcclusion") or texs.get("g_tLayer1AmbientOcclusion")
        # CS2's normal maps carry the roughness in their alpha; the weapons' in the red of their metal map.
        spec["rough_alpha"] = True
        metal = texs.get("g_tMetalness") if layer != 2 else None
        if metal and "weapon" in shader:
            spec["rough"] = ("chan", metal, 0)
        if metal:
            spec["metal"] = ("chan", metal, 1)
        else:
            m = floats.get("g_flMetalness", floats.get("g_flMetalnessA"))
            if m is not None:
                spec["metal"] = ("const", float(m))
        if "g_flRoughness" in floats and "rough" not in spec:
            spec["rough"] = ("const", float(floats["g_flRoughness"]))
        if ao:
            spec["ao"] = ("chan", ao, 0)
    elif "multiblend" in shader and layer is not None:
        spec["normal"] = texs.get(f"g_tNormal{layer}")
        spec["scale"] = float(floats.get(f"g_flBumpStrength{layer}", floats.get("g_flBumpStrength", 1.0)))
        if texs.get(f"g_tSpecular{layer}"):
            spec["rough"] = ("spec", texs[f"g_tSpecular{layer}"], float(floats.get("g_flSpecularIntensity", 1.0)))
    elif shader.startswith("hero"):
        spec["normal"] = texs.get("g_tNormal")
        if texs.get("g_tMasks2") and flags.get("F_MASKS_2", 1):
            spec["rough"] = ("hero", texs["g_tMasks2"], float(floats.get("g_flSpecularExponent", 10.0)))
        if texs.get("g_tMasks1") and flags.get("F_MASKS_1", 1):
            spec["metal"] = ("chan", texs["g_tMasks1"], 2)
    else:
        if flags.get("F_NORMAL_MAP", 1):
            spec["normal"] = texs.get("g_tNormal")
        spec["scale"] = float(floats.get("g_flBumpStrength", 1.0))
        if texs.get("g_tSpecular") and flags.get("F_SPECULAR", 1):
            spec["rough"] = ("spec", texs["g_tSpecular"], float(floats.get("g_flSpecularIntensity", 1.0)))
    spec = {k: v for k, v in spec.items() if v is not None}
    return spec if set(spec) - {"scale", "rough_alpha"} else None


#: `hero.vfx`'s F_DETAIL modes that add the detail texture's colour (the others darken or replace).
DETAIL_ADDS = {2, 3}


def detail_glow(shader: str, texs: dict, floats: dict, vecs: dict, flags: dict) -> tuple | None:
    """The marks a hero's material adds over its colour: (detail texture, mask, strength, tiling, tint). The game may
    make them pulse and drift; here they stand still at the strength the material names."""
    if not shader.startswith("hero") or flags.get("F_DETAIL") not in DETAIL_ADDS or not flags.get("F_MASKS_1"):
        return None
    strength = float(floats.get("g_flDetailBlendFactor", 1.0))
    if strength <= 0 or not texs.get("g_tDetail") or not texs.get("g_tMasks1"):
        return None
    scale = vecs.get("g_vDetailTexCoordScale") or [1, 1]
    return (texs["g_tDetail"], texs["g_tMasks1"], strength, (float(scale[0]) or 1.0, float(scale[1]) or 1.0),
            _vec(vecs, "g_vDetail1ColorTint"))


def resolve(material: dict, images: Images, uri_stem: str | None = None) -> Look | None:
    """
    A glTF material of Source2Viewer's export as a Look; None for what is not
    drawn (tool brushes, sky, additive effects, the black void).
    """
    vmat = (material.get("extras") or {}).get("vmat") or {}
    name = str(vmat.get("Name") or material.get("name") or "material").replace("\\", "/").lower()
    shader = str(vmat.get("ShaderName") or "").lower()
    flags = _flags(vmat)
    floats = vmat.get("FloatParams") or {}
    vecs = vmat.get("VectorParams") or {}
    texs = {k: v for k, v in (vmat.get("TextureParams") or {}).items()}
    short = Path(name).stem
    if (
        "/tools/" in name or name.startswith("materials/tools") or shader.startswith("tools_")
        or "sky" in shader or "black_unlit" in shader or "spritecard" in shader or "particle" in shader
        or "csgo_effects" in shader
        or flags.get("F_ADDITIVE_BLEND") or flags.get("F_ADDITIVE")
        or (not texs and re.search(r"(^|/)(black|nodraw|invisible)[^/]*$", name))
    ):
        return None
    look = Look(name=short)
    look.double = bool(flags.get("F_RENDER_BACKFACES")) or "foliage" in shader
    if "water" in shader or "liquid" in shader:
        look.water = True
        look.kind = "water"
        tint = _vec(vecs, "g_vColorTint", WATER)
        look.color = tint if 0.05 < sum(tint) / 3 < 0.9 else WATER
        return look
    if "glass" in shader or "refract" in shader:
        look.alpha, look.kind, look.opacity = "BLEND", "glass", 0.35
        tint = _vec(vecs, "g_vGlassTintColor", GLASS) if "g_vGlassTintColor" in vecs else GLASS
        look.color = tint
        look.double = True
        return look
    if "multiblend" in shader:
        for k in range(4):
            if f"g_tColor{k}" not in texs:
                continue
            layer = Look(name=f"{short}_{k}")
            idx, avg = images.make(texs.get(f"g_tColor{k}"), _vec(vecs, f"g_vColorTint{k}"))
            layer.image = idx
            layer.color = avg or _vec(vecs, f"g_vColorTint{k}")
            s = float(floats.get(f"g_flTexCoordScale{k}", 1.0)) or 1.0
            off = vecs.get(f"g_vTexCoordOffset{k}") or [0, 0]
            layer.uv = (1.0 / s, 1.0 / s, float(off[0]), float(off[1]))
            layer.rotate = float(floats.get(f"g_flTexCoordRotate{k}", 0.0))
            layer.surface = images.surface(surface_spec(shader, texs, floats, flags, k))
            look.layers.append(layer)
        if not look.layers:
            return look
        look.blend = "dota"
        look.color = look.layers[0].color
        return look
    base = next((texs[k] for k in COLOR_KEYS if k in texs), None) or uri_stem
    tint = _vec(vecs, "g_vColorTint")
    mask = texs.get("g_tTintMask") if flags.get("F_TINT_MASK") else None
    if flags.get("F_LAYERS") and "g_tLayer2Color" in texs and base and not flags.get("F_ALPHA_TEST"):
        # CS2's two painted layers (a street under drifted sand): each triangle in the layer that wins it.
        for k, (tex, tint_k) in enumerate(((base, "g_vLayer1Tint"), (texs["g_tLayer2Color"], "g_vLayer2Tint"))):
            layer = Look(name=f"{short}_{k + 1}")
            t = tuple(a * b for a, b in zip(_vec(vecs, "g_vColorTint"), _vec(vecs, tint_k)))
            layer.image, avg = images.make(tex, t)
            layer.color = avg or t
            layer.surface = images.surface(surface_spec(shader, texs, floats, flags, k + 1))
            look.layers.append(layer)
        if all(ly.image is not None for ly in look.layers):
            look.blend = "cs2"
            look.color = look.layers[0].color
            return look
        look.layers = []
    if flags.get("F_OVERLAY") or "static_overlay" in shader:
        if "tint" in short:
            # A decal the map tints per placement to match the ground under it; untinted it is a grey smear.
            return None
        look.decal, look.kind = True, "decal"
    alpha_test = bool(flags.get("F_ALPHA_TEST"))
    translucent = bool(flags.get("F_TRANSLUCENT")) or look.decal
    if alpha_test and not _has_alpha(images, base):
        alpha_test = False  # flagged, but nothing in its texture is cut out (Dota's heroes): opaque, a JPEG
    if alpha_test or (translucent and _has_alpha(images, base)):
        look.alpha = "MASK"
        look.cutoff = float(floats.get("g_flAlphaTestReference", 0.5)) if alpha_test else 0.5
        look.cutoff = min(max(look.cutoff, 0.05), 0.95)
    elif translucent:
        # Translucent without alpha in its texture (a light cone, a haze card): nothing a texture can draw.
        if look.decal:
            return None
    glow = detail_glow(shader, texs, floats, vecs, flags)
    idx, avg = images.make(base, tint, mask, alpha=look.alpha == "MASK", cutoff=look.cutoff, glow=glow)
    look.made = ((base, mask, look.alpha == "MASK", look.cutoff, glow), tuple(tint))
    if avg is not None and min(avg) > 0.93 and mask and TINTED_FOLIAGE.search(name) and tint == (1.0, 1.0, 1.0):
        idx, avg = images.make(base, FOLIAGE_TINT, mask, alpha=look.alpha == "MASK", cutoff=look.cutoff)
    look.image = idx
    look.color = avg if avg is not None else (tint if any(abs(t - 1) > 1e-3 for t in tint) else GREY)
    look.surface = images.surface(surface_spec(shader, texs, floats, flags))
    look.rim = rim_light(shader, texs, floats, vecs, images)
    if base and idx is None and images.files:
        images.failed.append(f"{short}: no image for {base}")
    if look.image is None and look.alpha == "MASK":
        look.alpha = "OPAQUE"
    if look.image is None and look.decal:
        return None
    sc = vecs.get("g_vTexCoordScale")
    of = vecs.get("g_vTexCoordOffset")
    if sc or of:
        sc = sc or [1, 1]
        of = of or [0, 0]
        look.uv = (float(sc[0]) or 1.0, float(sc[1]) or 1.0, float(of[0]), float(of[1]))
    return look


# --- reading Source2Viewer's export -------------------------------------------------------------------------------


#: Textures a material names that Source2Viewer's glTF export may leave out (it writes what glTF has a slot for):
#: read from the game's packages instead (`fetch`).
FETCH_KEY = re.compile(r"^g_t(Masks[12]|Detail|Specular\d?|Normal\d?|Layer2NormalRoughness|TintMask|AmbientOcclusion)$")
_VTEX_INDEX: dict[str, dict[str, str]] = {}


def _vtex_index(pak: Path) -> dict[str, str]:
    """A package's compiled textures by file stem (lower case)."""
    key = str(pak)
    if key not in _VTEX_INDEX:
        from .vpk import Vpk

        index: dict[str, str] = {}
        for name in Vpk(pak).entries:
            if name.endswith(".vtex_c"):
                index.setdefault(name.rsplit("/", 1)[-1][: -len(".vtex_c")], name)
        _VTEX_INDEX[key] = index
    return _VTEX_INDEX[key]


def wanted_textures(docs) -> set[str]:
    """Stems (lower case) of the textures `FETCH_KEY` names in the materials of glTF docs."""
    out: set[str] = set()
    for doc in docs:
        for m in doc.get("materials", []):
            for k, v in (((m.get("extras") or {}).get("vmat") or {}).get("TextureParams") or {}).items():
                if FETCH_KEY.match(k) and v:
                    out.add(Images.stem(v))
    return out


def fetch(tool: str | Path, paks: list, stems: set[str], have: set[str], out: str | Path, batch: int = 120) -> int:
    """
    The textures in `stems` that are not in `have`, exported by
    Source2Viewer from the first of `paks` that holds them into `out` as
    PNGs. Returns how many were asked for; what fails stays missing (the
    material then goes without that map).
    """
    import subprocess

    todo = sorted(stems - have)
    asked = 0
    for pak in paks:
        pak = Path(pak)
        if not todo or not pak.is_file():
            continue
        index = _vtex_index(pak)
        here = [index[s] for s in todo if s in index]
        todo = [s for s in todo if s not in index]
        for k in range(0, len(here), batch):
            subprocess.run([str(tool), "-i", str(pak), "-d", "-f", ",".join(here[k:k + batch]), "-o", str(out)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
                           | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        asked += len(here)
    return asked



@dataclass
class Prim:
    node: str
    material: int | None
    positions: np.ndarray  # glTF frame, placed
    normals: np.ndarray | None
    triangles: np.ndarray
    uv: np.ndarray | None
    color: np.ndarray | None  # sRGB 0..1, n x 3
    extra: dict
    mesh: str = ""
    #: The primitive's place in its mesh: for a world node's aggregate, the draw call its tint belongs to.
    index: int = 0


def _srgb(linear: np.ndarray) -> np.ndarray:
    linear = np.clip(linear, 0, 1)
    return np.where(linear <= 0.0031308, linear * 12.92, 1.055 * np.power(linear, 1 / 2.4) - 0.055)


def prims(doc: dict, blob: bytes, scene: int | None = None):
    """Every triangle primitive of the scene, placed by its node's world transform."""

    def acc(i, rows=slice(None)):
        a = glb._accessor(doc, blob, i)[rows]
        info = doc["accessors"][i]
        if info.get("normalized") and info["componentType"] in (5121, 5123):
            a = a.astype(np.float32) / (255.0 if info["componentType"] == 5121 else 65535.0)
        return a

    def walk(index, parent):
        node = doc["nodes"][index]
        world = parent @ glb._local(node)
        if "mesh" in node:
            normal_m = np.linalg.inv(world[:3, :3]).T
            mesh = doc["meshes"][node["mesh"]]
            for pi, p in enumerate(mesh["primitives"]):
                if p.get("mode", 4) != 4:
                    continue
                at = p["attributes"]
                # Only the vertices the primitive uses: a big map's primitives share buffers of 250,000 vertices each
                # (dl_midtown: 8,200 million read for 34 million triangles, 45 minutes).
                if "indices" in p:
                    used, inverse = np.unique(acc(p["indices"]).ravel(), return_inverse=True)
                    tris = inverse.reshape(-1, 3).astype(np.int64)
                else:
                    used = np.arange(doc["accessors"][at["POSITION"]]["count"])
                    tris = used.reshape(-1, 3)
                pos = acc(at["POSITION"], used).astype(np.float64)
                placed = pos @ world[:3, :3].T + world[:3, 3]
                nrm = None
                if "NORMAL" in at:
                    nrm = acc(at["NORMAL"], used)[:, :3].astype(np.float64) @ normal_m.T
                    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
                uv = acc(at["TEXCOORD_0"], used)[:, :2].astype(np.float32) if "TEXCOORD_0" in at else None
                col = None
                if "COLOR_0" in at:
                    c = acc(at["COLOR_0"], used).astype(np.float32)
                    col = _srgb(c[:, :3])  # glTF vertex colours are linear
                extra = {k: acc(v, used) for k, v in at.items() if k.startswith("_TEXCOORD_")}
                yield Prim(node.get("name", ""), p.get("material"), placed, nrm, tris, uv, col, extra, mesh.get("name", ""), pi)
        for c in node.get("children", []):
            yield from walk(c, world)

    s = doc.get("scenes", [{}])[doc.get("scene", 0) if scene is None else scene]
    for root in s.get("nodes", []):
        yield from walk(root, np.eye(4))


def uri_stems(doc: dict) -> list[str | None]:
    """Per material, the stem of the image Source2Viewer chose as its base colour (a fallback)."""
    out = []
    for m in doc.get("materials", []):
        t = (m.get("pbrMetallicRoughness") or {}).get("baseColorTexture")
        stem = None
        if t is not None:
            try:
                img = doc["images"][doc["textures"][t["index"]]["source"]]
                stem = Path(img.get("uri", "")).stem or None
            except (IndexError, KeyError):
                stem = None
        out.append(stem)
    return out


def _uv(uv: np.ndarray, look: Look) -> np.ndarray:
    su, sv, ou, ov = look.uv
    if look.rotate:
        r = np.radians(look.rotate)
        c, s = np.cos(r), np.sin(r)
        d = uv - 0.5
        uv = np.stack([c * d[:, 0] - s * d[:, 1], s * d[:, 0] + c * d[:, 1]], axis=1) * np.array([su, sv]) + 0.5
        return (uv + np.array([ou, ov])).astype(np.float32)
    if (su, sv, ou, ov) == (1.0, 1.0, 0.0, 0.0):
        return uv
    return (uv * np.array([su, sv], np.float32) + np.array([ou, ov], np.float32)).astype(np.float32)


def blend_weights(extra: dict, n: int) -> np.ndarray:
    """Dota multiblend: the share of layers 0-3 at each vertex (layers 1-3 laid over 0 in turn by TEXCOORD1.xyz)."""
    t = extra.get("_TEXCOORD_1")
    if t is None:
        w = np.zeros((n, 4), np.float32)
        w[:, 0] = 1
        return w
    a = np.clip(t[:, :3].astype(np.float32), 0, 1)
    w3 = a[:, 2]
    w2 = a[:, 1] * (1 - w3)
    w1 = a[:, 0] * (1 - a[:, 1]) * (1 - w3)
    w0 = 1 - w1 - w2 - w3
    return np.stack([w0, w1, w2, w3], axis=1)


@dataclass
class Piece:
    """Geometry of one material in one class, in the glTF frame of the source."""

    positions: list = field(default_factory=list)
    triangles: list = field(default_factory=list)
    uv: list = field(default_factory=list)
    color: list = field(default_factory=list)
    count: int = 0

    def add(self, pos, tris, uv, col):
        used, inverse = np.unique(tris.ravel(), return_inverse=True)
        self.positions.append(pos[used].astype(np.float32))
        self.triangles.append((inverse.reshape(-1, 3) + self.count).astype(np.uint32))
        self.uv.append(uv[used].astype(np.float32) if uv is not None else np.zeros((len(used), 2), np.float32))
        self.color.append(col[used].astype(np.float32))
        self.count += len(used)

    def arrays(self):
        return (np.concatenate(self.positions), np.concatenate(self.triangles), np.concatenate(self.uv),
                np.concatenate(self.color))


def classify(up: np.ndarray, look: Look, ground: float) -> np.ndarray:
    """Per triangle: 0 ground, 1 structure, 2 water."""
    if look.water:
        return np.full(len(up), 2, np.int8)
    cls = np.where(up >= ground, 0, 1).astype(np.int8)
    if look.alpha != "OPAQUE" and not look.decal:
        cls[:] = 1  # foliage, fences, glass: never the ground the heat lies on
    return cls


CLASSES = ("ground", "structure", "water")


def world_parts(doc: dict, blob: bytes, images: Images, ground: float = 0.7, skip_node=None, stats: dict | None = None,
                tint=None):
    """
    Source2Viewer's export as textured parts: {(class, look key): Piece} and
    the looks, in the glTF frame of the export (the caller turns it into its
    own frame). `skip_node(name)` leaves nodes out (a 3D skybox). `tint(prim)`
    gives the sRGB tint the map sets on a primitive (a world node's per-object
    or per-draw-call `m_vTintColor`, which the export leaves out), or None.
    """
    stems = uri_stems(doc)
    tint_of = tint  # `tint` is a painted layer's vertex tint further down
    tinted: dict = {}
    looks: dict[int, Look | None] = {}
    pieces: dict[tuple[str, str], Piece] = {}
    by_key: dict[str, Look] = {}
    stats = stats if stats is not None else {}
    for p in prims(doc, blob):
        if skip_node and skip_node(p.node):
            stats["skipped_nodes"] = stats.get("skipped_nodes", 0) + len(p.triangles)
            continue
        if p.material is None:
            look = Look(name="untextured")
        else:
            if p.material not in looks:
                looks[p.material] = resolve(doc["materials"][p.material], images, stems[p.material])
            look = looks[p.material]
        if look is None:
            stats["dropped"] = stats.get("dropped", 0) + len(p.triangles)
            continue
        pos = p.positions
        if look.decal and p.normals is not None:
            pos = pos + p.normals * DECAL_LIFT
        a, b, c = (pos[p.triangles[:, k]] for k in range(3))
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n, axis=1)
        keep = ln > 1e-12
        tris = p.triangles[keep]
        up = n[keep, 1] / ln[keep]  # glTF Y is the game's up
        vcol = p.color if p.color is not None else None
        t = tint_of(p) if tint_of is not None else None
        if t is not None and any(abs(float(c) - 1) > 1e-3 for c in t):
            stats["tinted"] = stats.get("tinted", 0) + len(p.triangles)
            if look.image is not None and not look.layers:
                # The viewer draws a part's image alone, its vertex colour the fallback - unless the material says
                # the vertex colour multiplies it: then the tint rides in the vertices and the image stays one. Baked
                # into the image instead, a map's tints made 445 images 1,840.
                look = vertex_tinted(look, tinted)
            else:
                vcol = (vcol if vcol is not None else np.ones((len(pos), 3), np.float32)) * np.asarray(t, np.float32)
        if look.layers:
            if look.blend == "dota":
                w = blend_weights(p.extra, len(pos))
                layer_cols = np.array([ly.color for ly in look.layers] + [look.layers[-1].color] * (4 - len(look.layers)), np.float32)[:4]
                # TEXCOORD3 is the tint painted per vertex, sRGB as stored.
                tint = np.clip(p.extra["_TEXCOORD_3"][:, :3], 0, 1) if "_TEXCOORD_3" in p.extra else 1.0
            else:
                paint = p.extra.get("_TEXCOORD_4")
                w2 = np.clip(paint[:, 0], 0, 1) if paint is not None else np.zeros(len(pos), np.float32)
                w = np.stack([1 - w2, w2], axis=1).astype(np.float32)
                layer_cols = np.array([ly.color for ly in look.layers], np.float32)
                tint = vcol if vcol is not None else 1.0
            col = (w @ layer_cols) * tint
            win = w[tris].sum(axis=1).argmax(axis=1)
            win = np.minimum(win, len(look.layers) - 1)
            cls = classify(up, look, ground)
            for k, layer in enumerate(look.layers):
                key = f"{look.name}#{k}"
                by_key[key] = layer
                for ci, cname in enumerate(CLASSES):
                    sel = (win == k) & (cls == ci)
                    if sel.any():
                        uv = _uv(p.uv, layer) if p.uv is not None else None
                        pieces.setdefault((cname, key), Piece()).add(pos, tris[sel], uv, col)
            continue
        if look.tint_vertex:
            col = np.tile(np.asarray(t, np.float32)[:3], (len(pos), 1))
        else:
            col = np.tile(np.array(look.color, np.float32), (len(pos), 1))
            if vcol is not None:
                col = col * vcol
        uv = _uv(p.uv, look) if p.uv is not None else None
        key = look.name + ("" if look.image is None else f"@{look.image}") + f"/{look.alpha}"
        by_key[key] = look
        cls = classify(up, look, ground)
        for ci, cname in enumerate(CLASSES):
            sel = cls == ci
            if sel.any():
                pieces.setdefault((cname, key), Piece()).add(pos, tris[sel], uv, col)
    return pieces, by_key


def vertex_tinted(look: Look, cache: dict) -> Look:
    """`look` drawn with the map's tint in the vertex colour (`tint_vertex`): named apart, so its parts stay apart
    from the untinted ones (whose vertex colour is the image's average, the fallback), once per material."""
    import dataclasses

    key = (look.name, look.image, look.alpha)
    if key not in cache:
        cache[key] = dataclasses.replace(look, name=f"{look.name} tinted", tint_vertex=True)
    return cache[key]


def _untinted(key: str) -> str:
    """A part key without the tint vertex_tinted named it apart by, nor its image."""
    return re.sub(r"@\d+", "", re.sub(r" tint(ed| [0-9a-f]{6})", "", key))


#: Most triangles a level is written with; above it the biggest props are thinned (thin()). The playable shapes -
#: the terrain's painted layers and anything smaller than THIN_MIN - are never touched.
LEVEL_BUDGET = 5_000_000
THIN_MIN = 20_000


def _components(tris: np.ndarray, n: int) -> np.ndarray:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]]])
    _, lab = connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)), directed=False)
    return lab[tris[:, 0]]


def thin(pieces: dict, looks: dict, budget: int = LEVEL_BUDGET, stats: dict | None = None) -> dict:
    """
    The level's pieces within `budget` triangles: the biggest props (every
    piece of more than THIN_MIN triangles that is not painted terrain) lose
    the same share - cut-out foliage by leaving out whole cards and leaves
    (an even pick of its separate pieces), solid props by quadric
    simplification with their texture coordinates and colours carried over
    from the nearest original triangle. A level within its budget is left as
    it is. Works in `pieces` itself: a thinned piece takes the place of its
    whole one at once, because both sets together are gigabytes.
    """
    total = sum(sum(len(t) for t in p.triangles) for p in pieces.values())
    if total <= budget:
        return pieces
    # A material the map tints per placement is split into a piece per tint: they count together.
    size: dict = {}
    for k, p in pieces.items():
        g = (k[0], _untinted(k[1]))
        size[g] = size.get(g, 0) + sum(len(t) for t in p.triangles)
    big = {k: p for k, p in pieces.items() if size[(k[0], _untinted(k[1]))] > THIN_MIN and not looks[k[1]].layers
           and "#" not in k[1]}
    big_total = sum(sum(len(t) for t in p.triangles) for p in big.values())
    if not big_total:
        return pieces
    ratio = max(0.1, (budget - (total - big_total)) / big_total)
    out = pieces
    for key in list(big):
        pos, tris, uv, col = big.pop(key).arrays()
        whole = Piece([pos], [tris], [uv], [col], len(pos))
        out[key] = whole  # the same in one part each, until it is thinned
        own = size[(key[0], _untinted(key[1]))]
        want = max(int(len(tris) * THIN_MIN / 4 / own), int(len(tris) * ratio), min(len(tris), 16))
        look = looks[key[1]]
        new = Piece()
        if look.alpha != "OPAQUE":
            lab = _components(tris.astype(np.int64), len(pos))
            ids = np.unique(lab)
            step = max(1.0, len(tris) / want)
            keep_ids = ids[np.unique(np.floor(np.arange(0, len(ids), step)).astype(np.int64))]
            sel = np.isin(lab, keep_ids)
            new.add(pos, tris[sel], uv, col)
        else:
            try:
                import fast_simplification
                from scipy.spatial import cKDTree

                v2, f2 = fast_simplification.simplify(pos.astype(np.float64), tris.astype(np.int64),
                                                      target_count=want, agg=5)
            except Exception:  # noqa: BLE001 - a piece that does not simplify stays whole
                continue
            if not len(f2):
                continue
            ref = Painter(Images([], 1))
            ref.looks.append(look)
            ref.add(pos, tris, uv, 0)
            colours = col[cKDTree(pos).query(v2)[1]]
            for _, pv, pf, puv in ref.paint(v2, f2):
                pc = colours[cKDTree(v2).query(pv)[1]]
                new.add(pv, pf, puv, pc)
        if new.count:
            out[key] = new
    if stats is not None:
        stats["thinned_from"] = total
        stats["thinned_to"] = sum(sum(len(t) for t in p.triangles) for p in out.values())
    return out


# --- writing -------------------------------------------------------------------------------------------------------


def surface_fields(m: dict, surface: Surface | None, texture) -> None:
    """
    Puts a Surface into glTF material `m`: its images through `texture(image
    index) -> texture index` (None: the constants alone, as on a coarse
    level or an untextured part), else its roughness and metal factors.
    """
    if surface is None:
        return
    pbr = m["pbrMetallicRoughness"]
    if texture is not None and surface.normal is not None:
        m["normalTexture"] = {"index": texture(surface.normal), "texCoord": 0, "scale": round(surface.scale, 3)}
    if texture is not None and surface.mr is not None:
        pbr["metallicRoughnessTexture"] = {"index": texture(surface.mr)}
        pbr["metallicFactor"] = 1.0
        pbr["roughnessFactor"] = 1.0
        if surface.ao:
            m["occlusionTexture"] = {"index": texture(surface.mr)}
        return
    if surface.rough is not None:
        pbr["roughnessFactor"] = surface.rough
    if surface.metal is not None:
        pbr["metallicFactor"] = surface.metal


class Writer:
    """A .glb of textured parts (one node, one mesh, one primitive each), optional extra scenes of plain parts."""

    def __init__(self, generator: str):
        self.generator = generator
        self.blob = bytearray()
        self.views, self.accessors, self.meshes, self.nodes = [], [], [], []
        self.materials, self.textures, self.images = [], [], []
        self.scenes: list[dict] = [{"nodes": []}]
        self._mat: dict = {}
        self._img: dict[int, int] = {}

    def _view(self, raw: bytes, target: int | None = None) -> int:
        while len(self.blob) % 4:
            self.blob.append(0)
        v = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(raw)}
        if target:
            v["target"] = target
        self.views.append(v)
        self.blob.extend(raw)
        return len(self.views) - 1

    def _acc(self, array: np.ndarray, kind: str, comp: int, target: int, bounds=False, normalized=False) -> int:
        a = {"bufferView": self._view(array.tobytes(), target), "componentType": comp, "count": len(array), "type": kind}
        if bounds:
            a["min"] = array.min(axis=0).tolist()
            a["max"] = array.max(axis=0).tolist()
        if normalized:
            a["normalized"] = True
        self.accessors.append(a)
        return len(self.accessors) - 1

    def image(self, images: Images, index: int) -> int:
        if index not in self._img:
            data, mime = images.blobs[index]
            self.images.append({"bufferView": self._view(data), "mimeType": mime})
            self.textures.append({"source": len(self.images) - 1, "sampler": 0})
            self._img[index] = len(self.textures) - 1
        return self._img[index]

    def material(self, look: Look, images: Images | None) -> int:
        key = (look.name, look.image, look.alpha, look.cutoff, look.double, look.color, look.opacity,
               look.surface.key() if look.surface else None, look.tint_vertex)
        if key in self._mat:
            return self._mat[key]
        lin = [float(c) ** 2.2 for c in look.color]
        pbr: dict = {"metallicFactor": 0.0, "roughnessFactor": 1.0}
        m: dict = {"name": look.name, "pbrMetallicRoughness": pbr}
        if look.image is not None and images is not None:
            pbr["baseColorTexture"] = {"index": self.image(images, look.image)}
            pbr["baseColorFactor"] = [1.0, 1.0, 1.0, look.opacity]
            surface_fields(m, look.surface, lambda i: self.image(images, i))
        else:
            pbr["baseColorFactor"] = lin + [look.opacity]
            surface_fields(m, look.surface, None)
        if look.alpha == "MASK":
            m["alphaMode"], m["alphaCutoff"] = "MASK", round(look.cutoff, 3)
        elif look.alpha == "BLEND":
            m["alphaMode"] = "BLEND"
        if look.double:
            m["doubleSided"] = True
        if look.kind:
            m["extras"] = {"kind": look.kind}
        if look.tint_vertex and "baseColorTexture" in pbr:
            m.setdefault("extras", {})["tintByVertexColor"] = True
        self.materials.append(m)
        self._mat[key] = len(self.materials) - 1
        return self._mat[key]

    def part(self, name: str, positions, triangles, uv=None, color=None, material: int | None = None,
             scene: int = 0, extras: dict | None = None) -> None:
        attrs = {"POSITION": self._acc(np.ascontiguousarray(positions, np.float32), "VEC3", 5126, 34962, bounds=True)}
        if uv is not None:
            attrs["TEXCOORD_0"] = self._acc(np.ascontiguousarray(uv, np.float32), "VEC2", 5126, 34962)
        if color is not None:
            c8 = np.clip(np.asarray(color, np.float32) * 255 + 0.5, 0, 255).astype(np.uint8)
            c8 = np.concatenate([c8[:, :3], np.full((len(c8), 1), 255, np.uint8)], axis=1)
            attrs["COLOR_0"] = self._acc(np.ascontiguousarray(c8), "VEC4", 5121, 34962, normalized=True)
        prim = {"attributes": attrs, "indices": self._acc(np.ascontiguousarray(triangles, np.uint32).ravel(), "SCALAR", 5125, 34963)}
        if material is not None:
            prim["material"] = material
        self.meshes.append({"name": name, "primitives": [prim]})
        node = {"name": name, "mesh": len(self.meshes) - 1}
        if extras:
            node["extras"] = extras
        self.nodes.append(node)
        while len(self.scenes) <= scene:
            self.scenes.append({"nodes": []})
        self.scenes[scene]["nodes"].append(len(self.nodes) - 1)

    def flat_part(self, name: str, positions, triangles, scene: int) -> None:
        """A part as the earlier untextured levels wrote it: one vertex per corner, a normal per face."""
        corners = np.asarray(positions)[np.asarray(triangles)].reshape(-1, 3).astype(np.float32)
        a, b, c = corners[0::3], corners[1::3], corners[2::3]
        n = np.cross(b - a, c - a)
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        attrs = {
            "POSITION": self._acc(corners, "VEC3", 5126, 34962, bounds=True),
            "NORMAL": self._acc(np.repeat(n, 3, axis=0).astype(np.float32), "VEC3", 5126, 34962),
        }
        prim = {"attributes": attrs, "indices": self._acc(np.arange(len(corners), dtype=np.uint32), "SCALAR", 5125, 34963)}
        self.meshes.append({"name": name, "primitives": [prim]})
        self.nodes.append({"name": name, "mesh": len(self.meshes) - 1})
        while len(self.scenes) <= scene:
            self.scenes.append({"nodes": []})
        self.scenes[scene]["nodes"].append(len(self.nodes) - 1)

    def write(self, path: str | Path, extras: dict | None = None) -> None:
        doc: dict = {
            "asset": {"version": "2.0", "generator": self.generator},
            "scene": 0,
            "scenes": self.scenes,
            "nodes": self.nodes,
            "meshes": self.meshes,
            "accessors": self.accessors,
            "bufferViews": self.views,
            "buffers": [{"byteLength": len(self.blob)}],
        }
        if extras:
            doc["asset"]["extras"] = extras
        if self.materials:
            doc["materials"] = self.materials
        if self.textures:
            doc["textures"] = self.textures
            doc["images"] = self.images
            doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
        text = json.dumps(doc, separators=(",", ":")).encode()
        text += b" " * (-len(text) % 4)
        blob = bytes(self.blob) + b"\0" * (-len(self.blob) % 4)
        out = bytearray(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        out += struct.pack("<II", len(text), 0x4E4F534A) + text
        out += struct.pack("<II", len(blob), 0x004E4942) + blob
        path = Path(path)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(bytes(out))
        tmp.replace(path)


# --- models: materials painted onto a unit's meshes --------------------------------------------------------------


class Painter:
    """
    A model's materials, put onto the meshes the pack writes whatever was
    done to their shape: each triangle takes the material of the nearest
    triangle of the game's model, each corner its texture coordinate by where
    it lies on that triangle. On the game's own levels of detail (welded but
    not changed) that is exact; on a simplified level it is the nearest.
    """

    def __init__(self, images: Images):
        self.images = images
        self.looks: list[Look] = []
        self._looks_by: dict = {}
        self._pos: list[np.ndarray] = []
        self._uv: list[np.ndarray] = []
        self._tri: list[np.ndarray] = []
        self._mat: list[np.ndarray] = []
        self._n = 0
        self._tree = None

    def look_of(self, material: dict | None, stem: str | None) -> int:
        key = json.dumps(material, sort_keys=True)[:4000] if material else "none"
        if key not in self._looks_by:
            look = resolve(material, self.images, stem) if material else None
            if look is None:
                look = Look(name=(material or {}).get("name", "untextured"))
            if look.layers:  # a painted terrain material on a model: its first layer
                look = look.layers[0]
            self.looks.append(look)
            self._looks_by[key] = len(self.looks) - 1
        return self._looks_by[key]

    def add_glb(self, doc: dict, blob: bytes, transform, keep=None) -> None:
        """Every primitive of a Source2Viewer export, its positions put in the pack's frame by `transform`;
        `keep(mesh name)` picks meshes."""
        stems = uri_stems(doc)

        def walk(index, parent):
            node = doc["nodes"][index]
            world = parent @ glb._local(node)
            if "mesh" in node:
                mesh = doc["meshes"][node["mesh"]]
                name = mesh.get("name") or node.get("name") or ""
                if keep is None or keep(name):
                    for p in mesh["primitives"]:
                        if p.get("mode", 4) != 4 or "indices" not in p:
                            continue
                        at = p["attributes"]
                        pos = glb._accessor(doc, blob, at["POSITION"]).astype(np.float64)
                        pos = pos @ world[:3, :3].T + world[:3, 3]
                        tris = glb._accessor(doc, blob, p["indices"]).reshape(-1, 3).astype(np.int64)
                        mi = p.get("material")
                        li = self.look_of(doc["materials"][mi] if mi is not None else None,
                                          stems[mi] if mi is not None else None)
                        uv = (glb._accessor(doc, blob, at["TEXCOORD_0"])[:, :2].astype(np.float32)
                              if "TEXCOORD_0" in at else np.zeros((len(pos), 2), np.float32))
                        self.add(np.asarray(transform(pos), np.float64), tris, _uv(uv, self.looks[li]), li)
            for c in node.get("children", []):
                walk(c, world)

        s = doc.get("scenes", [{}])[doc.get("scene", 0)]
        for root in s.get("nodes", []):
            walk(root, np.eye(4))

    def add(self, positions: np.ndarray, triangles: np.ndarray, uv: np.ndarray, look: int) -> None:
        if not len(triangles):
            return
        self._pos.append(np.asarray(positions, np.float64))
        self._uv.append(np.asarray(uv, np.float32))
        self._tri.append(np.asarray(triangles, np.int64) + self._n)
        self._mat.append(np.full(len(triangles), look, np.int32))
        self._n += len(positions)
        self._tree = None

    @property
    def empty(self) -> bool:
        return not self._tri

    def _build(self):
        from scipy.spatial import cKDTree

        self.P = np.concatenate(self._pos)
        self.U = np.concatenate(self._uv)
        self.T = np.concatenate(self._tri)
        self.M = np.concatenate(self._mat)
        self._tree = cKDTree(self.P[self.T].mean(axis=1))

    def face_looks(self, v: np.ndarray, f: np.ndarray) -> np.ndarray:
        """Per triangle of (v, f), the look of the nearest triangle of the model."""
        if self._tree is None:
            self._build()
        _, j = self._tree.query(np.asarray(v, np.float64)[np.asarray(f, np.int64).reshape(-1, 3)].mean(axis=1))
        return self.M[j]

    def paint(self, v: np.ndarray, f: np.ndarray) -> list[tuple[int, np.ndarray, np.ndarray, np.ndarray]]:
        """One mesh as [(look, positions, triangles, uv)], one entry per material."""
        if self._tree is None:
            self._build()
        v = np.asarray(v, np.float64)
        f = np.asarray(f, np.int64).reshape(-1, 3)
        _, j = self._tree.query(v[f].mean(axis=1))
        ref = self.T[j]
        a, b, c = self.P[ref[:, 0]], self.P[ref[:, 1]], self.P[ref[:, 2]]
        e0, e1 = b - a, c - a
        d00, d01, d11 = (e0 * e0).sum(1), (e0 * e1).sum(1), (e1 * e1).sum(1)
        den = d00 * d11 - d01 * d01
        den = np.where(np.abs(den) < 1e-20, 1e-20, den)
        uv = np.empty((len(f), 3, 2), np.float32)
        for k in range(3):
            d = v[f[:, k]] - a
            d20, d21 = (d * e0).sum(1), (d * e1).sum(1)
            wb = (d11 * d20 - d01 * d21) / den
            wc = (d00 * d21 - d01 * d20) / den
            w = np.clip(np.stack([1 - wb - wc, wb, wc], axis=1), 0, None)
            w /= np.maximum(w.sum(1, keepdims=True), 1e-12)
            uv[:, k] = (w[:, :, None] * self.U[ref]).sum(axis=1)
        out = []
        mats = self.M[j]
        for li in np.unique(mats):
            sel = mats == li
            corners = v[f[sel]].reshape(-1, 3)
            cuv = uv[sel].reshape(-1, 2)
            key = np.concatenate([np.round(corners / 1e-5), np.round(cuv.astype(np.float64) / 1e-5)], axis=1).astype(np.int64)
            _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
            out.append((int(li), corners[first].astype(np.float32), inv.reshape(-1, 3), cuv[first]))
        return out


class Materials:
    """glTF materials, textures and images of a unit file, written into its binary buffer through `add(bytes,
    target)` (the pack's own buffer)."""

    def __init__(self, painter: Painter, add):
        self.painter = painter
        self._add = add
        self.materials: list[dict] = []
        self.textures: list[dict] = []
        self.images: list[dict] = []
        self._mat: dict[int, int] = {}
        self._img: dict[int, int] = {}

    def _texture(self, image: int) -> int:
        if image not in self._img:
            data, mime = self.painter.images.blobs[image]
            self.images.append({"bufferView": self._add(data, None), "mimeType": mime})
            self.textures.append({"source": len(self.images) - 1, "sampler": 0})
            self._img[image] = len(self.textures) - 1
        return self._img[image]

    def material(self, look_index: int, surface: bool = False) -> int:
        """The look's glTF material; with `surface` its normal and metal/roughness maps too (the finest level
        only: the coarser levels draw with the constants alone)."""
        if (look_index, surface) in self._mat:
            return self._mat[(look_index, surface)]
        look = self.painter.looks[look_index]
        pbr: dict = {"metallicFactor": 0.0, "roughnessFactor": 1.0}
        m: dict = {"name": look.name, "pbrMetallicRoughness": pbr}
        if look.image is not None:
            pbr["baseColorTexture"] = {"index": self._texture(look.image)}
            pbr["baseColorFactor"] = [1.0, 1.0, 1.0, look.opacity]
        else:
            pbr["baseColorFactor"] = [float(c) ** 2.2 for c in look.color] + [look.opacity]
        surface_fields(m, look.surface, self._texture if surface and look.image is not None else None)
        if look.alpha == "MASK":
            m["alphaMode"], m["alphaCutoff"] = "MASK", round(look.cutoff, 3)
        elif look.alpha == "BLEND":
            m["alphaMode"] = "BLEND"
        if look.double:
            m["doubleSided"] = True
        if look.kind:
            m["extras"] = {"kind": look.kind}
        if look.tint_vertex and "baseColorTexture" in pbr:
            m.setdefault("extras", {})["tintByVertexColor"] = True
        self.materials.append(m)
        self._mat[(look_index, surface)] = len(self.materials) - 1
        return self._mat[(look_index, surface)]

    def primitives(self, accessors: list, v: np.ndarray, f: np.ndarray, surface: bool = False) -> list[dict]:
        """The mesh (v, f) as one primitive per material: POSITION, TEXCOORD_0, COLOR_0, indices; with `surface`
        (the finest level) the materials' normal and metal/roughness maps too."""
        prims = []
        for li, pos, tri, uv in self.painter.paint(v, f):
            look = self.painter.looks[li]

            def acc(arr, kind, comp, target, bounds=False, normalized=False):
                a = {"bufferView": self._add(np.ascontiguousarray(arr).tobytes(), target), "componentType": comp,
                     "count": len(arr), "type": kind}
                if bounds:
                    a["min"] = arr.min(0).tolist()
                    a["max"] = arr.max(0).tolist()
                if normalized:
                    a["normalized"] = True
                accessors.append(a)
                return len(accessors) - 1

            col = np.empty((len(pos), 4), np.uint8)
            col[:, :3] = np.clip(np.array(look.color) * 255 + 0.5, 0, 255).astype(np.uint8)
            col[:, 3] = 255
            attrs = {"POSITION": acc(pos.astype(np.float32), "VEC3", 5126, 34962, bounds=True)}
            if look.image is not None:
                attrs["TEXCOORD_0"] = acc(uv.astype(np.float32), "VEC2", 5126, 34962)
            attrs["COLOR_0"] = acc(col, "VEC4", 5121, 34962, normalized=True)
            idx = tri.reshape(-1).astype(np.uint16 if len(pos) < 65536 else np.uint32)
            ia = acc(idx, "SCALAR", 5123 if idx.dtype == np.uint16 else 5125, 34963)
            prims.append({"attributes": attrs, "indices": ia, "mode": 4, "material": self.material(li, surface)})
        return prims

    def into(self, gltf: dict) -> None:
        if self.materials:
            gltf["materials"] = self.materials
        if self.textures:
            gltf["textures"] = self.textures
            gltf["images"] = self.images
            gltf["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
