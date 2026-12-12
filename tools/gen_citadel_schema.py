"""
Writes `heat3d_ext_deadlock/citadel_schema.py`: Deadlock's own network
messages (user messages, game events, entity messages) as a compact table of
fields, from Valve's protobuf definitions as SteamDatabase dumps them from the
game (https://github.com/SteamDatabase/GameTracking-Deadlock, `Protobufs/`).

    python tools/gen_citadel_schema.py <folder with citadel_usermessages.proto and citadel_gameevents.proto>

The table holds message names, field numbers, names, types and labels - what a
reader needs to split a message into its fields - and the enums that number
the messages. `citadel_proto.py` builds protobuf classes from it at run time,
so no generated protobuf code and no protoc are needed. Run it again when a
game update adds messages; old replays keep reading, as fields are only added.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FILES = ("citadel_usermessages.proto", "citadel_gameevents.proto")
#: The enums that number the messages, as `(enum, prefix of its values)`.
ID_ENUMS = ("CitadelUserMessageIds", "CitadelEntityMessageIds", "ECitadelGameEvents")
SCALARS = {"double", "float", "int32", "int64", "uint32", "uint64", "sint32", "sint64", "fixed32", "fixed64",
           "sfixed32", "sfixed64", "bool", "string", "bytes"}

FIELD = re.compile(r"^\s*(optional|repeated|required)\s+([.\w]+)\s+(\w+)\s*=\s*(\d+)")
VALUE = re.compile(r"^\s*(\w+)\s*=\s*(-?\d+)\s*;")


def parse(text: str) -> tuple[dict[str, list[tuple]], dict[str, dict[str, int]]]:
    """Messages by full name (`Outer.Inner`) -> [(number, name, type, label)], and every enum's values."""
    messages: dict[str, list[tuple]] = {}
    enums: dict[str, dict[str, int]] = {}
    stack: list[tuple[str, str]] = []  # (kind, full name)
    for raw in text.splitlines():
        line = raw.split("//")[0].strip()
        if not line:
            continue
        m = re.match(r"^(message|enum)\s+(\w+)\s*\{", line)
        if m:
            parent = next((n for k, n in reversed(stack) if k == "message"), "")
            full = f"{parent}.{m.group(2)}" if parent else m.group(2)
            stack.append((m.group(1), full))
            if m.group(1) == "message":
                messages.setdefault(full, [])
            else:
                enums.setdefault(full, {})
            continue
        if line.startswith("}"):
            if stack:
                stack.pop()
            continue
        if not stack:
            continue
        kind, full = stack[-1]
        if kind == "message":
            f = FIELD.match(line)
            if f:
                messages[full].append((int(f.group(4)), f.group(3), f.group(2).lstrip("."), f.group(1)))
        else:
            v = VALUE.match(line)
            if v:
                enums[full][v.group(1)] = int(v.group(2))
    return messages, enums


def resolve(messages: dict[str, list[tuple]], enums: dict[str, dict[str, int]]) -> dict[str, list[tuple]]:
    """Each field's type as a scalar, `enum`, or the full name of a message in the table; unknown types as bytes."""
    out: dict[str, list[tuple]] = {}
    for full, fields in messages.items():
        scope = full.split(".")
        rows = []
        for number, name, typ, label in fields:
            if typ in SCALARS:
                kind = typ
            else:
                kind = "bytes"
                # Innermost scope first, as protobuf looks names up.
                for k in range(len(scope), -1, -1):
                    cand = ".".join(scope[:k] + [typ]) if k else typ
                    if cand in messages:
                        kind = "." + cand
                        break
                    if cand in enums:
                        kind = "enum"
                        break
            rows.append((number, name, kind, label))
        out[full] = rows
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    folder = Path(argv[1])
    messages: dict[str, list[tuple]] = {}
    enums: dict[str, dict[str, int]] = {}
    # The shared vector types, which Deadlock's messages use; their own file is the engine's.
    messages["CMsgVector"] = [(1, "x", "float", "optional"), (2, "y", "float", "optional"), (3, "z", "float", "optional"),
                              (4, "w", "float", "optional")]
    messages["CMsgVector2D"] = [(1, "x", "float", "optional"), (2, "y", "float", "optional")]
    messages["CMsgQAngle"] = [(1, "x", "float", "optional"), (2, "y", "float", "optional"), (3, "z", "float", "optional")]
    for name in FILES:
        m, e = parse((folder / name).read_text(encoding="utf-8", errors="replace"))
        messages.update(m)
        enums.update(e)
    table = resolve(messages, enums)
    ids = {e: enums[e] for e in ID_ENUMS if e in enums}
    out = Path(__file__).resolve().parents[1] / "heat3d_ext_deadlock" / "citadel_schema.py"
    lines = [
        '"""',
        "Deadlock's own network messages, field by field: generated by tools/gen_citadel_schema.py from Valve's",
        "protobuf definitions (SteamDatabase/GameTracking-Deadlock, Protobufs/). Do not edit by hand.",
        "",
        "MESSAGES: full name -> [(field number, field name, type, label)]; a type is a protobuf scalar, `enum` (read as",
        "int32) or `.<message>`. IDS: the enums that number the messages.",
        '"""',
        "",
        "# fmt: off",
        "MESSAGES = {",
    ]
    for full in sorted(table):
        lines.append(f"    {full!r}: {table[full]!r},")
    lines += ["}", "", "IDS = {"]
    for e, values in ids.items():
        lines.append(f"    {e!r}: {dict(sorted(values.items(), key=lambda kv: kv[1]))!r},")
    lines += ["}", "# fmt: on", ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"{out}: {len(table)} messages, {sum(len(v) for v in ids.values())} message ids")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
