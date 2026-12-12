"""The keeper on made-up frames and messages: every one kept whole, decoded where it can be, counted."""

import json

import pytest

pq = pytest.importorskip("pyarrow.parquet")
pytest.importorskip("gem")

from heat3d_ext_deadlock import keep  # noqa: E402
from heat3d_ext_deadlock.citadel_proto import catalog  # noqa: E402


class _Parser:
    tick = 10

    def __init__(self):
        self.entity_callbacks = []

    def on_entity(self, cb):
        self.entity_callbacks.append(cb)

    def _dispatch_outer(self, msg_type, data):
        self.outer_seen = (msg_type, data)

    def _dispatch_inner_packet(self, data):
        self.packet_seen = data

    def _dispatch_inner(self, type_id, payload):
        self.inner_seen = (type_id, payload)


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def test_frames_and_messages_are_kept_and_counted(tmp_path):
    from gem.proto import demo_pb2, networkbasetypes_pb2

    p = _Parser()
    k = keep.Keeper(p, tmp_path, "demo")
    header = demo_pb2.CDemoFileHeader(demo_file_stamp="PBDEMS2", map_name="dl_midtown")
    k.outer(1, header.SerializeToString())
    assert k.document["DEM_FileHeader"]["map_name"] == "dl_midtown"
    # A packet of two messages: an engine one and one of the game's own (HeroKilled, 319).
    tick = networkbasetypes_pb2.CNETMsg_Tick(tick=10).SerializeToString()
    cat = catalog()
    killed = cat.classes[cat.ids[319][1]](entindex_victim=3, entindex_attacker=4).SerializeToString()
    game_over = cat.classes[cat.ids[346][1]]().SerializeToString()
    data = _packet([(4, tick), (319, killed), (346, game_over), (399, b"\x01\x02")])
    from gem.binary.packet import read_inner_messages

    assert [n for n, _ in read_inner_messages(data)] == [4, 319, 346, 399]
    k.outer(7, demo_pb2.CDemoPacket(data=data).SerializeToString())
    k.inner(data)
    c = k.finish(lambda t: t / 64.0, "42")
    assert c["lost"] == 0
    t = c["types"]
    assert t["k_EUserMsg_HeroKilled"]["partial"] == 1
    assert t["k_EUserMsg_GameOver"]["decoded"] == 1
    assert t["message 399"]["raw"] == 1
    assert "k_EUserMsg_GameOver" in k.document
    rows = pq.read_table(tmp_path / "42.packets.parquet").to_pylist()
    assert rows[0]["time"] == pytest.approx(10 / 64.0, abs=1e-4)
    hk = next(r for r in rows if r["id"] == 319)
    assert json.loads(hk["decoded"]) == {"entindex_victim": 3, "entindex_attacker": 4}
    assert hk["payload"] == killed
    assert sorted(c["sidecars"]) == ["42.entities.parquet", "42.packets.parquet", "42.strings.parquet"]
    assert not list(tmp_path.glob("*.part"))


class _Bits:
    """Bits written least significant first, as Source 2's packets are read."""

    def __init__(self):
        self.bits = []

    def put(self, value, count):
        self.bits += [(value >> i) & 1 for i in range(count)]

    def ubitvar(self, n):
        # Six bits: the low four of the number and how many more follow (0, 4, 8 or 28).
        if n < 16:
            self.put(n, 6)
        elif n < 256:
            self.put((n & 15) | 16, 6)
            self.put(n >> 4, 4)
        elif n < 4096:
            self.put((n & 15) | 32, 6)
            self.put(n >> 4, 8)
        else:
            self.put((n & 15) | 48, 6)
            self.put(n >> 4, 28)

    def raw(self, data):
        for b in data:
            self.put(b, 8)

    def bytes(self):
        bits = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(sum(bits[i + j] << j for j in range(8)) for i in range(0, len(bits), 8))


def _packet(messages):
    w = _Bits()
    for number, payload in messages:
        w.ubitvar(number)
        w.raw(_varint(len(payload)))
        w.raw(payload)
    return w.bytes()


def test_hook_routes_and_restores(tmp_path):
    import gem.state.string_table as gst

    before = gst._apply_items
    p = _Parser()
    k = keep.Keeper(p, tmp_path, "demo")
    seen = []
    k.outer = lambda t, d: seen.append(("outer", t))
    k.inner = lambda d: seen.append(("inner", d))
    k.table_message = lambda: seen.append(("table",))
    restore = keep.hook(p, k)
    assert gst._apply_items is not before
    p._dispatch_outer(1, b"x")
    p._dispatch_inner_packet(b"y")
    p._dispatch_inner(44, b"z")
    p._dispatch_inner(4, b"w")
    restore()
    assert gst._apply_items is before
    assert seen == [("outer", 1), ("inner", b"y"), ("table",)]
    assert p.inner_seen == (4, b"w")
    k.abandon()
    assert not list(tmp_path.glob("*.part"))


def test_to_json_bytes_and_enums():
    cat = catalog()
    m = cat.classes[cat.ids[322][1]](sender_player_slot=2, mapline=b"\x01\x02\x03")
    assert keep.to_json(m) == {"sender_player_slot": 2, "mapline": {"bytes": 3}}
