"""s2tex: Source 2 materials as base-colour textures, on synthetic exports (no game files)."""

import numpy as np
import pytest

from heat3d_ext_deadlock import s2tex

PIL = pytest.importorskip("PIL.Image")


def png(folder, stem, rgba):
    PIL.fromarray(np.asarray(rgba, np.uint8), "RGBA").save(folder / f"{stem}.png")


def solid(colour, alpha=255, size=8):
    a = np.zeros((size, size, 4), np.uint8)
    a[..., :3] = colour
    a[..., 3] = alpha
    return a


def test_a_tint_mask_whose_alpha_is_zero_keeps_its_weight_when_resized(tmp_path):
    # The tint mask's alpha is not opacity: Pillow alone would weight its red (the tint weight) by it, to 0.
    png(tmp_path, "colour", solid((200, 200, 200), size=16))
    png(tmp_path, "mask", solid((255, 255, 255), alpha=0, size=32))
    images = s2tex.Images(tmp_path)
    _, avg = images.make("colour.vtex", tint=(0.5, 0.5, 0.5), mask="mask.vtex")
    assert abs(avg[0] * 255 - 100) <= 2
