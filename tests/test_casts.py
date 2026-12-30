"""Casts, names' numbers, modifier entries and state bits, on made-up values."""

import struct
from collections import Counter

from heat3d_ext_deadlock import casts


def names(rows):
    return [r[0] for r in rows]


def test_a_names_number_is_the_games():
    # The number a demo carries for the zip line's knockdown protection.
    assert casts.token("citadel_ability_zip_line/modifier_zipline_knockdown_immune") == 1968771556
    assert casts.token("Ability_X") == casts.token("ability_x")


def test_an_ability_without_a_delay_only_goes_off():
    c = casts.Cast(completed=5.0)
    assert names(c.step(5.0, False, False, 5.0)) == []
    assert names(c.step(6.0, False, False, 6.0)) == ["ability"]


def test_a_channel_goes_off_when_it_begins_and_once():
    c = casts.Cast()
    assert names(c.step(0.0, True, False, 1.0)) == ["cast_start"]
    assert names(c.step(0.0, False, True, 1.2)) == ["ability"]
    assert c.step(3.2, False, False, 3.2) == [("channel_end", 2.0, "completed")]
    c = casts.Cast()
    assert names(c.step(0.0, False, True, 1.0)) == ["cast_start", "ability"]  # a channel without a delay before it
    assert c.step(0.0, False, False, 1.5) == [("channel_end", 0.5, "stopped")]


def test_levels():
    assert [casts.level(v) for v in (65536, 196608, 458752, 983040)] == [1, 2, 3, 4]
    assert casts.level(0) is None and casts.level(None) is None


def test_a_modifier_entry():
    data = bytes([1 << 3, 1, 2 << 3, 0x94, 0x01]) + bytes([7 << 3 | 5]) + struct.pack("<f", 2.5) + bytes([13 << 3, 9])
    assert casts.modifier_entry(data) == {1: 1, 2: 148, 7: 2.5, 13: 9}
    assert casts.modifier_entry(data[:4]) == {1: 1}  # cut off: what was whole


def test_one_fact_proves_nothing():
    seen = Counter({(1 << 5, 1): 100, (0, 0): 100})
    use, report = casts.state_bits(seen, [("x", {"USING_ZIPLINE": 5, "STUNNED": 2}, True)])
    assert use == {} and report["passed"] is False


def test_the_demos_own_build_is_believed_whole():
    seen = Counter({(1 << 5, 1): 100, (1 << 6, 2): 100})
    bits = {"USING_ZIPLINE": 5, "IN_SHOP": 6, "FEARED": 9}
    assert casts.state_bits(seen, [("x", bits, True)])[0] == {9: "feared"}
    assert casts.state_bits(seen, [("x", bits, False)])[0] == {}


def test_a_cast_pairs_with_its_own_first_hit():
    hits = [(90, "early"), (105, "a"), (106, "b"), (205, "c"), (900, "late")]
    assert casts.pair([100, 200, 300], hits, 50) == {100: (105, "a"), 200: (205, "c")}


def test_state_bits_from_a_library(tmp_path):
    """A library with one section: the names, then the table of pointers and numbers."""
    raw, va, base = 0x400, 0x1000, 0x180000000
    text = b"\0MODIFIER_STATE_STUNNED\0MODIFIER_STATE_SILENCED\0"
    text += b"\0" * (-len(text) % 8)
    at = {n: base + va + text.index(b"MODIFIER_STATE_" + n) for n in (b"STUNNED", b"SILENCED")}
    body = text + struct.pack("<QqQq", at[b"STUNNED"], 20, at[b"SILENCED"], 17)
    head = bytearray(raw)
    struct.pack_into("<I", head, 0x3C, 0x80)
    struct.pack_into("<H", head, 0x80 + 6, 1)
    struct.pack_into("<H", head, 0x80 + 20, 0xF0)
    struct.pack_into("<Q", head, 0x80 + 24 + 24, base)
    struct.pack_into("<IIII", head, 0x80 + 24 + 0xF0 + 8, len(body), va, len(body), raw)
    f = tmp_path / "client.dll"
    f.write_bytes(bytes(head) + body)
    assert casts.bits_from_library(f) == {"STUNNED": 20, "SILENCED": 17}
