"""Write docs/cli-reference.md from the code itself, so the reference cannot drift.

The options come from the program's own `--help`; the level's parts from the
part names the code gives them, the tables' columns from the column names the
code writes.

    python tools/gen_docs_reference.py          # rewrite the page
    python tools/gen_docs_reference.py --check  # exit 1 when the page is stale
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "cli-reference.md"
#: The command-line tool: its name, the module that runs it, its verbs.
COMMANDS = [("heat3d-deadlock", "heat3d_ext_deadlock", ["list", "level", "layouts", "convert"])]


def run(module, args):
    env = dict(os.environ, HEAT3D_NO_UPDATE="1", COLUMNS="88", PYTHONIOENCODING="utf-8",
               PYTHONPATH=str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    r = subprocess.run([sys.executable, "-m", module] + args, capture_output=True, text=True,
                       env=env, encoding="utf-8", cwd=ROOT)
    return (r.stdout or r.stderr).rstrip().replace("\r\n", "\n")


def outputs():
    sys.path.insert(0, str(ROOT))
    from heat3d_ext_deadlock import keep, layouts, level, replay as d

    cols = lambda names: ", ".join(f"`{c}`" for c in names)
    kinds = ", ".join(f"`{k}` ({name})" for _, k, name in layouts.OBJECTIVES.values())
    spawns = ", ".join(f"`{t}` ({what})" for t, what, _ in layouts.SPAWNS.values())
    return ["### `.glb` parts", "",
            "`ground:<surface>` and `structure:<surface>` for the surfaces `world`, `props`, `foliage`, `glass`, "
            f"`cover`; `structure:{level.BUILDINGS['destroyable_building']}` (the Shrines, placed). Maps cut to the "
            f"play area: {cols(level.PLAY_AREA_MAPS)}.", "",
            f"`asset.generator`: `{level.GENERATOR}`.", "",
            "### `<map>.layouts.json`", "", f"`format` `{layouts.FORMAT}`; objectives: {kinds}; spawns: {spawns}.", "",
            "### `<match>.parquet`", "", cols(d.COLUMNS) + ".", "",
            f"Footer `heat3d` hints: kind `{d.HINTS['kind']}`, axes {d.HINTS['axes']}, entity size "
            f"{d.HINTS['entity']['size']}.", "",
            "### `<match>.units.parquet`", "", f"Footer kind `{d.UNIT_HINTS['kind']}`; extra columns "
            + cols(d.UNIT_HINTS["columns"]["extra"]) + ".", "",
            "### Kept whole", "", ", ".join(f"`<match>.{n}.parquet`" for n in keep.SIDECARS) + ".", "",
            "### `<match>.effects.parquet`", "", "Every effect the game put on a unit: when it began and ended, on whom, by whom, "
            "its ability, stacks and stated length.", "",
            "### `<match>.match.json`", "", "`selfCheck.completeness` counts what was read and kept, "
            "`selfCheck.crossCheck` the deaths and kills against the game's own scoreboard.", ""]


def build():
    out = ["---", "title: Command reference", "nav_order: 90", "---", "", "# Command reference", "",
           "Generated from the code by `tools/gen_docs_reference.py`: do not edit by hand.",
           "The other pages explain each command step by step. The standalone program's own commands "
           "(`status`, `extract`, `convert`, `info`, `--check`) are on [The program](program.md).", ""]
    for command, module, verbs in COMMANDS:
        out += [f"## `{command}`", "", "```text", run(module, ["--help"]), "```", ""]
        for v in verbs:
            out += [f"### `{command} {v}`", "", "```text", run(module, [v, "--help"]), "```", ""]
    out += ["## Output", ""]
    return "\n".join(out + outputs())


if __name__ == "__main__":
    text = build()
    if "--check" in sys.argv:
        sys.exit(0 if OUT.exists() and OUT.read_text(encoding="utf-8") == text else 1)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", OUT.relative_to(ROOT))
