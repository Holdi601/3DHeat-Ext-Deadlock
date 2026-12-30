"""Maps get 3DHeat-GameFiles' detail steps by default; `level --no-lod-steps` keeps one mesh."""

from __future__ import annotations

import inspect

from heat3d_ext_deadlock import cli


def test_the_level_command_passes_the_switch(monkeypatch, tmp_path):
    from heat3d_ext_deadlock import level as mod

    assert inspect.signature(mod.export_map).parameters["lod_steps"].default is True
    seen = []
    monkeypatch.setattr(mod, "export_map", lambda *a, **kw: seen.append(kw["lod_steps"]) or "ok")
    out = str(tmp_path / "x.glb")
    cli.main(["level", "x", "-o", out])
    cli.main(["level", "x", "-o", out, "--no-lod-steps"])
    assert seen == [True, False]
