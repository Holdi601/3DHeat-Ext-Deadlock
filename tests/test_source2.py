"""gem made to read Deadlock: the field decoders set right, the build, handles, the game's messages routed."""

import struct

import pytest

gem = pytest.importorskip("gem")

from heat3d_ext_deadlock import source2  # noqa: E402


def _field(var_type, field_type, model):
    from gem.schema.sendtable import models as m

    source2.apply()
    f = m.Field(var_type and "m_test", var_type, "", "C", 0, "", None, None, None, None, field_type=field_type)
    f.set_model(model)
    return f


def _reader(data: bytes):
    from gem.binary.reader import BitReader

    return BitReader(data)


def test_hero_id_is_unsigned():
    # Abrams is hero 6: sent as the varint 6. Read zigzag (as Dota's HeroID_t) it would be 3.
    from gem.schema.sendtable import models as m

    f = _field("HeroID_t", m.FieldType("HeroID_t"), m.FIELD_MODEL_SIMPLE)
    assert f.decoder(_reader(bytes([6]))) == 6
    assert f.decoder(_reader(bytes([0x9F, 0x01]))) == 159


def test_lone_char_is_a_number():
    from gem.schema.sendtable import models as m

    f = _field("char", m.FieldType("char"), m.FIELD_MODEL_SIMPLE)
    assert f.decoder(_reader(bytes([0x96, 0x01]))) == 150


def test_char_array_stays_text():
    from gem.schema.sendtable import models as m

    f = _field("char[128]", m.FieldType("char", count=128), m.FIELD_MODEL_FIXED_ARRAY)
    assert f.decoder(_reader(b"abc\0")) == "abc"


def test_vector_list_elements_are_vectors():
    from gem.schema.sendtable import models as m

    ft = m.FieldType("CNetworkUtlVectorBase", generic_type=m.FieldType("Vector"))
    f = _field("CNetworkUtlVectorBase< Vector >", ft, m.FIELD_MODEL_VARIABLE_ARRAY)
    v = f.child_decoder(_reader(struct.pack("<3f", 1.5, -2.0, 3.25)))
    assert tuple(v) == pytest.approx((1.5, -2.0, 3.25))


def test_unknown_types_read_64_bits():
    from gem.schema.field_decoder import type_resolver as tr

    source2.apply()
    big = (1 << 40) + 5
    data = bytearray()
    v = big
    while True:
        b = v & 0x7F
        v >>= 7
        data.append(b | (0x80 if v else 0))
        if not v:
            break
    assert tr.default_decoder(_reader(bytes(data))) == big


def test_apply_twice_is_harmless():
    source2.apply()
    source2.apply()


def test_handles_and_build():
    assert source2.handle_index(0xFFFFFF) is None
    assert source2.handle_index(None) is None
    assert source2.handle_index((7 << 14) | 123) == 123
    assert source2.build_of("/opt/srcds/deadlock/citadel_v6895/citadel") == 6895
    assert source2.build_of("/opt/srcds/dota/dota_v1234/dota") == 0


def test_game_messages_go_to_callbacks():
    cls = source2.parser_class()
    p = cls.__new__(cls)
    p.game_messages = []
    p.tick = 77
    got = []
    p.game_messages.append(lambda tick, number, payload: got.append((tick, number, payload)))
    p._dispatch_inner(319, b"\x08\x01")
    assert got == [(77, 319, b"\x08\x01")]


def test_ability_slot_is_signed():
    # The third ability is slot 2, sent zigzag as 4; -1 is none.
    from gem.schema.sendtable import models as m

    f = _field("EAbilitySlots_t", m.FieldType("EAbilitySlots_t"), m.FIELD_MODEL_SIMPLE)
    assert f.decoder(_reader(bytes([4]))) == 2
    assert f.decoder(_reader(bytes([1]))) == -1
