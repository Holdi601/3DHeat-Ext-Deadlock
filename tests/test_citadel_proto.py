"""The game's own messages: every id has Valve's name; payloads decode by the definitions shipped here."""

import pytest

pytest.importorskip("google.protobuf")

from heat3d_ext_deadlock import citadel_proto, citadel_schema  # noqa: E402


def test_ids_have_classes():
    cat = citadel_proto.catalog()
    missing = [n for n, (name, cls) in cat.ids.items() if not cls]
    # Two ids whose messages Valve's definitions do not hold (as of the build the schema was made from).
    assert len(missing) <= 4
    assert cat.name(319) == "k_EUserMsg_HeroKilled"
    assert cat.name(450) == "GE_FireBullets"


def test_round_trip_hero_killed():
    cat = citadel_proto.catalog()
    cls_name = cat.ids[319][1]
    m = cat.classes[cls_name]()
    fields = {f.name: f for f in m.DESCRIPTOR.fields}
    assert "entindex_victim" in fields
    m.entindex_victim = 42
    m.entindex_inflictor = 7
    decoded = cat.decode(319, m.SerializeToString())
    assert decoded.entindex_victim == 42 and decoded.entindex_inflictor == 7


def test_unknown_id_decodes_to_none():
    cat = citadel_proto.catalog()
    assert cat.decode(299_999, b"") is None


def test_schema_is_complete_enough():
    assert len(citadel_schema.MESSAGES) >= 100
    assert "CitadelUserMessageIds" in citadel_schema.IDS
