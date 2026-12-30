"""The effects on heroes and units (`effects.py`), on made-up entries only."""

from __future__ import annotations

import struct

import pytest

from heat3d_ext_deadlock import effects as fx

STUN, ALWAYS = fx.token("ability_made_up/stun"), fx.token("item_made_up/passive")


def _varint(v: int) -> bytes:
    out = b""
    while v > 0x7F:
        out += bytes([v & 0x7F | 0x80])
        v >>= 7
    return out + bytes([v])


def entry(kind: int, unit: int, serial: int, what: int = 0, applied: float | None = None, length: float | None = None,
          caster: int | None = None, ability: str = "", stacks: int | None = None) -> bytes:
    def num(n: int, v: int) -> bytes:
        return _varint(n << 3) + _varint(v)

    def real(n: int, v: float) -> bytes:
        return _varint(n << 3 | 5) + struct.pack("<f", v)

    out = num(1, kind) + num(2, unit | 5 << 14) + num(3, serial)
    if kind == 2:
        return out
    out += num(4, what)
    out += num(5, stacks) if stacks is not None else b""
    out += real(7, applied or 0.0)
    out += real(8, length) if length is not None else b""
    out += num(9, caster | 5 << 14) if caster is not None else b""
    out += num(13, fx.token(ability)) if ability else b""
    return out + _varint(40 << 3 | 2) + b"\x03abc"  # a field nobody reads


def test_token_is_the_engines_hash():
    # Lengths 0 to 5 past a whole word; case does not count. Values of the published algorithm (MurmurHash2, 32 bit).
    assert fx.token("Ability_Made_Up") == fx.token("ability_made_up")
    assert len({fx.token("abcdefgh"[:n]) for n in range(1, 9)}) == 8
    assert fx.token("citadel_ability_zip_line") == 2573821048


def test_an_effect_begins_changes_and_ends():
    e = fx.Effects()
    e.seen(100, 0, entry(1, 20, 7, STUN, 1.5, 2.0, 21, "ability_made_up"))
    e.seen(110, 0, entry(1, 20, 7, STUN, 1.5, 2.0, 21, "ability_made_up", stacks=3))  # only its stacks change
    e.seen(120, 0, entry(1, 20, 7, STUN, 1.8, 2.5, 21, "ability_made_up", stacks=2))  # renewed
    e.seen(280, 4, entry(2, 20, 7))
    [x] = e.all
    assert (x.unit, x.start, x.end, x.caster, x.length, x.stacks, x.renewed) == (20, 100, 280, 21, 2.5, 3, 1)


def test_a_reused_place_ends_what_stood_there():
    e = fx.Effects()
    e.seen(100, 0, entry(1, 20, 7, ALWAYS, length=999999.0))
    e.seen(300, 0, entry(1, 22, 9, ALWAYS))
    assert [(x.unit, x.end, x.length) for x in e.all] == [(20, 300, None), (22, None, None)]


def test_what_cannot_be_read_is_counted():
    e = fx.Effects()
    e.seen(1, 0, None)
    e.seen(1, 0, b"\x08")
    e.seen(1, 0, b"\x08\x01")
    assert (e.all, e.unread) == ([], 2)
    with pytest.raises(ValueError):
        fx.fields(b"\x3d\x00")


def test_rows_and_sidecar(tmp_path):
    from pathlib import Path

    import pyarrow.parquet as pq
    from test_replay import _reader

    from heat3d_ext_deadlock import replay as r

    rd = _reader()
    rd.effect_names = {fx.token(n): n for n in ("ability_made_up", "item_made_up")}
    for place, value in enumerate((entry(1, 20, 7, STUN, 0.1, 0.5, 21, "ability_made_up"),
                                   entry(1, 20, 8, ALWAYS, caster=20, ability="item_made_up"),
                                   entry(1, 300, 9, STUN, 0.1, 0.5, 21, "ability_made_up"))):
        rd.effects.seen(1016, place, value)
    rd.effects.seen(1048, 0, entry(2, 20, 7))
    rep = r.assemble(rd, Path("42-6895.dem"), 8.0)
    rows = [(e.event, e.slot, e.other, e.text, e.time) for e in rep.events if e.event.startswith("modifier")]
    assert rows == [("modifier", 0, "Paradox", "ability_made_up", 0.25), ("modifier_end", 0, "Paradox", "ability_made_up", 0.75)]
    r.write(rep, tmp_path)
    t = pq.read_table(tmp_path / "42.effects.parquet").to_pylist()
    assert [(x["unit"], x["slot"], x["from"], x["byPlayer"], x["length"]) for x in t] == [
        (20, 0, "ability_made_up", "bravo", 0.5), (20, 0, "item_made_up", "alpha", None), (300, -1, "ability_made_up", "bravo", 0.5)]
