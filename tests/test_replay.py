"""The demo converter on made-up readings: positions, deaths and their credit, the table, the units, the document."""

import json
import math
from collections import Counter
from pathlib import Path

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from heat3d_ext_deadlock import casts  # noqa: E402
from heat3d_ext_deadlock import replay as r  # noqa: E402
from heat3d_ext_deadlock.replay import Event  # noqa: E402


def test_coord_and_origin():
    assert r.coord(64, 100.0, 32768.0) == 64 * 512 - 32768 + 100.0
    assert r.coord(None, 1.0, 32768.0) is None
    # Heroes on the streets (z 0..1500) tell the origin; current builds 32768, early ones 16384.
    assert r.pick_origin([32768 + 300.0] * 10) == 32768.0
    assert r.pick_origin([16384 + 300.0] * 10) == 16384.0
    assert r.pick_origin([]) == 32768.0


def test_look():
    x, y, z = r.look(90.0, 0.0)
    assert (x, y, z) == pytest.approx((0.0, 1.0, 0.0), abs=1e-9)
    x, y, z = r.look(0.0, 90.0)
    assert z == pytest.approx(-1.0)
    assert r.look(None) == (None, None, None)
    assert r.look(math.nan) == (None, None, None)


def test_ability_kind():
    assert r.ability_kind("citadel_ability_chrono_pulse_grenade", 0) == "ability"
    assert r.ability_kind("upgrade_withering_whip", 5) == "item"
    assert r.ability_kind("citadel_ability_dash", 10) == "movement"
    assert r.ability_kind("citadel_weapon_hornet", 7) == "weapon"
    assert r.ability_kind("citadel_ability_something", 9) == "other"


def test_clock():
    at = r._clock({100: 0.0, 200: 10.0})
    assert at(100) == 0.0
    assert at(150) == pytest.approx(50 / 64)
    assert at(200) == 10.0
    assert at(36) == pytest.approx(-1.0)
    assert r._clock({})(64) == 1.0


class _Ctrl(dict):
    pass


def _reader():
    """A reader as the parse leaves it: two players, a few samples, a death with damage before it."""
    rd = r._Reader.__new__(r._Reader)
    o = 32768.0
    # (tick, slot, pawn, rawx, rawy, rawz, hp, mhp, level, yaw, pitch, team, extra)
    rd.raw = []
    for i in range(10):
        t = 1000 + 8 * i
        rd.raw.append((t, 0, 20, o + 100 + i, o - 200, o + 250, 500, 600, 3, 90.0, 0.0, 2, {"souls": 100.0 * i}))
        rd.raw.append((t, 1, 21, o - 100, o + 200 - i, o + 260, 550, 600, 4, 270.0, 5.0, 3, {}))
    rd.controllers = {
        1: _Ctrl(m_iTeamNum=2, m_nHeroID=6, m_iszPlayerName="alpha", m_steamID=r.STEAM_ID_BASE + 5, m_iDeaths=1,
                 m_iPlayerKills=0),
        2: _Ctrl(m_iTeamNum=3, m_nHeroID=10, m_iszPlayerName="bravo", m_steamID=0, m_iDeaths=0, m_iPlayerKills=1),
        3: _Ctrl(m_iTeamNum=1, m_iszPlayerName="SourceTV"),
    }
    rd.pawns = {20: None, 21: None}
    rd.life = {20: 0, 21: 0}
    rd.damage = {20: [(1040, 21, 120)]}
    rd.kill_msgs = []
    rd.boss_msgs = []
    rd.events = [Event(1060, 0.0, "death", 20), Event(1070, 0.0, "chat", -(1 + 2), text="gg"),
                 Event(1050, 0.0, "objective_kill", 21, o + 10, o + 20, o + 30, other="Walker", text="Amber")]
    rd.unit_raw = [(1000, 300, "CNPC_Trooper", 2, o + 1, o + 2, o + 3, 100, 100, 45.0, None),
                   (1064, 301, "CNPC_Boss_Tier2", 3, o, o, o, 0, 9000, None, 21)]
    rd.clock = {1000: 0.0}
    rd.match_id = 42
    rd.winner = 3
    rd.banned = [6]
    rd.game_over = {"winning_team": 3}
    rd.game_over_tick = 1100
    rd.rejuv = {2: 0, 3: 1}
    rd.messages = 7
    rd.hits, rd.objects, rd.mask_rows, rd.unit_names = [], [], [], {}
    rd.used, rd.stopped = [], []
    rd.seen_states = Counter()
    rd.name_of = {casts.token(n): n for n in ("ability_flask", "ability_wall")}
    rd.effects = r.effects_mod.Effects()
    rd.effect_names = {}
    return rd


def test_assemble_places_credits_and_maps_slots():
    rep = r.assemble(_reader(), Path("42-6895.dem"), 8.0)
    assert rep.match_id == "42"
    assert rep.info["cellOrigin"] == 32768.0
    first = rep.samples[0]
    assert (first.x, first.y, first.z) == (100.0, -200.0, 250.0)
    names = {p["slot"]: p for p in rep.players}
    assert set(names) == {0, 1}  # SourceTV (no team) is not a player
    assert names[0]["heroName"] == "Abrams" and names[0]["figure"] == "deadlock-abrams"
    assert names[0]["accountId"] == 5
    death = next(e for e in rep.events if e.event == "death")
    assert death.slot == 0 and death.other == "Paradox"
    kill = next(e for e in rep.events if e.event == "kill")
    assert kill.slot == 1 and kill.other == "Abrams"
    chat = next(e for e in rep.events if e.event == "chat")
    assert chat.slot == 1
    obj = next(e for e in rep.events if e.event == "objective_kill")
    assert obj.slot == 1 and (obj.x, obj.y, obj.z) == (10.0, 20.0, 30.0)
    assert {e.event for e in rep.events} >= {"damage", "damaged"}
    assert rep.info["winner"] == "Sapphire"
    assert rep.info["bannedHeroes"] == [{"id": 6, "name": "Abrams"}]
    assert rep.cross_check["deathsMatch"] == "2/2"
    assert rep.units[1][4] == "Walker" and rep.units[1][12] == 1


def test_kill_message_wins_over_damage():
    rd = _reader()

    class M:
        entindex_victim = 20
        entindex_attacker = 21
        entindex_assisters = []

    rd.damage = {}
    rd.kill_msgs = [(1062, M())]
    rep = r.assemble(rd, Path("x.dem"), 8.0)
    assert next(e for e in rep.events if e.event == "death").other == "Paradox"


def test_table_units_summary_and_write(tmp_path):
    rep = r.assemble(_reader(), Path("42.dem"), 8.0)
    t = r.table(rep)
    hints = json.loads(t.schema.metadata[b"heat3d"])
    assert hints["kind"] == "deadlock-demo" and hints["map"] == "dl_midtown"
    assert hints["axes"]["flipY"] is True
    names = t.column_names
    assert names.index("figure") < names.index("hero")  # the figure name is tried first
    rows = t.to_pylist()
    assert [x["time"] for x in rows] == sorted(x["time"] for x in rows)
    pos = [x for x in rows if x["event"] == "position"]
    assert len(pos) == 20
    death = next(x for x in rows if x["event"] == "death")
    # A death without a place is put where the hero last stood.
    assert death["x"] == pytest.approx(r.coord(0, 32768 + 100 + 7, 32768.0)) and death["player"] == "alpha"
    after = [x for x in pos if x["slot"] == 0 and x["tick"] > 1060]
    assert all(x["life"] == 2 for x in after)
    u = r.units_table(rep)
    assert u.num_rows == 2 and json.loads(u.schema.metadata[b"heat3d"])["kind"] == "deadlock-demo-units"
    s = r.summary(rep)
    assert s["format"] == "heat3d-deadlock-match" and s["winner"] == "Sapphire"
    assert s["objectives"][0]["what"] == "Walker"
    data, doc = r.write(rep, tmp_path)
    written = pq.read_table(data)
    assert written.num_rows == t.num_rows
    # Who won is on every row, and whether the demo is whole in the footer and the document.
    assert {(x["team"], x["matchWon"]) for x in written.to_pylist() if x["team"] in ("Amber", "Sapphire")} <= {
        ("Amber", 0), ("Sapphire", 1)}
    verdict = json.loads(written.schema.metadata[b"heat3d_check"])
    assert verdict["game"] == "deadlock" and {c["id"]: c["ok"] for c in verdict["checks"]}["winner"] is True
    assert json.loads(doc.read_text(encoding="utf-8"))["selfCheck"]["check"] == verdict
    assert (tmp_path / "42.units.parquet").exists()
    assert json.loads(doc.read_text(encoding="utf-8"))["match"] == "42"


def test_posture_words():
    # (ducked, the pawn's flags, the zip line's colour) -> crouch, airborne, zipline
    assert r.posture(False, 65665, 0) == {"crouch": 0.0, "airborne": 0.0, "zipline": 0.0}
    assert r.posture(True, 65667, 0) == {"crouch": 1.0, "airborne": 0.0, "zipline": 0.0}
    assert r.posture(False, 65664, 0)["airborne"] == 1.0
    # On the line the feet touch nothing either: riding, not jumping.
    assert r.posture(False, 65664, 4) == {"crouch": 0.0, "airborne": 0.0, "zipline": 1.0}
    assert r.posture(None, None, None) == {"crouch": None, "airborne": None, "zipline": None}


def test_the_table_carries_the_posture():
    rd = _reader()
    for i, row in enumerate(rd.raw):
        if row[1] == 0:
            row[12].update(r.posture(i >= 10, 65664 if i < 4 else 65665, 0))
    t = r.table(r.assemble(rd, Path("42.dem"), 8.0))
    assert {"crouch", "airborne"} <= set(json.loads(t.schema.metadata[b"heat3d"])["columns"]["extra"])
    rows = [x for x in t.to_pylist() if x["event"] == "position"]
    mine = [x for x in rows if x["slot"] == 0]
    assert [x["crouch"] for x in mine] == [0.0] * 5 + [1.0] * 5
    assert [x["airborne"] for x in mine] == [1.0] * 2 + [0.0] * 8
    assert all(x["crouch"] is None for x in rows if x["slot"] == 1)  # not said is not "standing"


def test_id_from_name():
    assert r._id_from_name(Path("123456789-6895.dem")) == "123456789"
    assert r._id_from_name(Path("mine.dem")) == "mine"


def test_brief_deaths_are_no_deaths():
    ev = [Event(100, 0.0, "death", 20), Event(100 + 64 * 3, 0.0, "respawn", 20),
          Event(500, 0.0, "death", 21), Event(500 + 64 * 25, 0.0, "respawn", 21), Event(4000, 0.0, "death", 20)]
    r.brief(ev)
    assert [e.event for e in ev] == ["vanish", "reappear", "death", "respawn", "death"]


def test_the_dead_do_not_wait_at_their_base():
    def at(tick, x, slot=1):
        return r.Sample(tick, tick / 64, slot, x, 0.0, 0.0, 0, 500, 1, None)
    # Dies at x 100, the body slides a little, lies four seconds, waits at the base (5000), is back there and walks on.
    samples = [at(0, 90.0), at(64, 100.0), at(128, 160.0), at(320, 160.0), at(384, 5000.0), at(1600, 5000.0),
               at(1664, 5000.0), at(1728, 5100.0), at(384, 5000.0, 2)]
    ev = [Event(60, 0.0, "death", 1), Event(1660, 0.0, "respawn", 1)]
    assert [(s.slot, s.tick) for s in r.without_waiting(samples, ev)] == [
        (1, 0), (1, 64), (1, 128), (1, 320), (1, 1664), (1, 1728), (2, 384)]
    # Never back before the end of the game: gone with the body.
    assert [s.tick for s in r.without_waiting(samples[:6], ev[:1])] == [0, 64, 128, 320]


def test_who_is_back_stands_where_they_came_back():
    rep = r.Replay(match_id="1", hz=8.0)
    rep.samples = [r.Sample(t, t / 64, 1, x, 0.0, 0.0, 1, 1, 1, None) for t, x in ((0, 100.0), (320, 160.0), (1664, 5000.0))]
    rep.events = [Event(300, 0.0, "death", 1), Event(1660, 0.0, "respawn", 1), Event(1000, 0.0, "modifier", 1)]
    r.place(rep)
    assert [e.x for e in rep.events] == [100.0, 5000.0, 160.0]


def test_cross_check_stops_at_the_end_of_the_game():
    rep = r.assemble(_reader(), Path("42.dem"), 8.0)
    late = Event(9000, 0.0, "death", 1)
    rep.events.append(late)
    assert r._cross_check(rep, 5000)["deathsMatch"] == "2/2"
    assert r._cross_check(rep)["deathsMatch"] == "1/2"


# ---------------------------------------------------------------- casts, objects, states


class _Entity(dict):
    def __init__(self, index, cname="CCitadelBaseAbility", **fields):
        super().__init__(fields)
        self.index, self.cname = index, cname

    def get_index(self):
        return self.index

    def get_class_name(self):
        return self.cname


def _live():
    """A reader mid-parse with one hero (pawn 20) and a clock that is the tick."""
    rd = _reader()
    rd.events = []
    rd.p = type("P", (), {"tick": 1000, "string_tables": type("T", (), {"get_by_name": staticmethod(lambda n: None)})()})()
    rd._now = lambda: rd.p.tick / 64
    rd.casts, rd.ability_owner, rd.ability_names, rd.live, rd.sliding = {}, {}, {}, {}, {}
    rd.pawns = {20: _Entity(20, r.PAWN, m_angEyeAngles=(0.0, 90.0, 0.0)), 21: _Entity(21, r.PAWN)}
    rd.plan_unit = None
    rd._pos = lambda e, plan: e.get("at")
    return rd


def _use(rd, tick, ability, **fields):
    rd.p.tick = tick
    ability.update(fields)
    rd._ability(ability, 0x02)


def test_a_cast_is_a_start_and_a_going_off_with_level_look_and_aim():
    rd = _live()
    a = _Entity(50, "ability_flask", m_hOwnerEntity=20, m_eAbilitySlot=2, m_flCastCompletedTime=0.0,
                m_nUpgradeInfo=(1 << 16) + (1 << 17), m_vTargetPosition=(1.0, 2.0, 3.0), m_hTarget=21)
    rd._ability(a, 0x01)
    _use(rd, 1010, a, m_bInCastDelay=True)
    _use(rd, 1020, a, m_bInCastDelay=False, m_flCastCompletedTime=16.0)
    start, off = rd.events
    assert (start.event, start.tick, off.event, off.tick) == ("cast_start", 1010, "ability", 1020)
    assert off.other == "ability"  # slot 2 is a signature ability (it was read as slot 4 and called `other`)
    assert off.value == 2.0 and off.dir == pytest.approx((0.0, 1.0, 0.0), abs=1e-9)
    assert off.to == (1.0, 2.0, 3.0) and off.to_from == "recorded" and (off.target, off.target_from) == ("#21", "recorded")


def test_a_broken_off_cast_and_a_channel():
    rd = _live()
    a = _Entity(50, "ability_flask", m_hOwnerEntity=20, m_eAbilitySlot=0, m_flCastCompletedTime=0.0)
    rd._ability(a, 0x01)
    _use(rd, 1010, a, m_bInCastDelay=True)
    _use(rd, 1012, a, m_bInCastDelay=False)
    _use(rd, 1100, a, m_bInCastDelay=True)
    _use(rd, 1110, a, m_bInCastDelay=False, m_bChanneling=True)
    _use(rd, 1174, a, m_bChanneling=False, m_flCastCompletedTime=18.0)
    assert [e.event for e in rd.events] == ["cast_start", "cast_stop", "cast_start", "ability", "channel_end"]
    assert rd.events[-1].value == 1.0  # seconds channelled


def test_a_channel_over_at_once_is_no_broken_off_cast():
    rd = _live()
    a = _Entity(50, "ability_flask", m_hOwnerEntity=20, m_eAbilitySlot=0, m_flCastCompletedTime=0.0, m_nUpgradeInfo=1 << 16)
    rd._ability(a, 0x01)
    for begin, end in ((1010, 1027), (1050, 1055)):
        _use(rd, begin, a, m_bInCastDelay=True)
        _use(rd, end, a, m_bInCastDelay=False)
    rd.used = [(1027, 20, "ability_flask")]  # the game says the first went off
    rep = r.assemble(rd, Path("42.dem"), 8.0)
    got = [(e.event, e.tick, e.value) for e in rep.events if e.event in ("cast_start", "cast_stop", "ability")]
    assert got == [("cast_start", 1010, None), ("ability", 1027, 1.0), ("cast_start", 1050, None), ("cast_stop", 1055, None)]
    assert rep.casts == {"saidByTheGame": 1, "found": 1}


def test_an_objects_rows_and_its_end_belong_to_the_caster():
    rd = _live()
    o = 32768.0
    e = _Entity(90, "CCitadelProjectile", m_abilityID=casts.token("ability_flask"), m_hOwnerEntity=20, at=(o, o, o))
    rd._object(e, 0x01)
    e["at"] = (o + 100, o, o)
    rd.p.tick = 1008
    for obj in rd.live.values():
        rd._moved(obj)
        rd._moved(obj)  # it has not moved since: no second row
    rd.p.tick = 1010
    rd._object(e, 0x04)
    rep = r.assemble(rd, Path("42.dem"), 8.0)
    got = [(x.event, x.tick, x.slot, x.x, x.value, x.text) for x in rep.events if x.event.startswith("ability_object")]
    assert got == [("ability_object", 1000, 0, 0.0, 90.0, "ability_flask"), ("ability_object", 1008, 0, 100.0, 90.0, "ability_flask"),
                   ("ability_object_end", 1010, 0, 100.0, 90.0, "ability_flask")]


def test_an_area_is_named_by_its_modifier_and_gives_the_cast_its_place():
    rd = _live()
    o = 32768.0
    rd.events = [Event(1010, 0.0, "ability", 20, text="ability_wall")]
    rd.p.tick = 1015
    rd._object(_Entity(91, r.AREA_CLASS, at=(o + 7, o + 8, o)), 0x01)
    rd._object(_Entity(92, r.AREA_CLASS, at=(o, o, o)), 0x01)  # nothing says whose: dropped
    rd.hits = [(1015, 20, casts.token("ability_wall"), 91), (1030, 20, casts.token("ability_wall"), 21)]
    rep = r.assemble(rd, Path("42.dem"), 8.0)
    cast = next(e for e in rep.events if e.event == "ability")
    assert cast.to == (7.0, 8.0, 0.0) and cast.to_from == "paired"
    assert (cast.target, cast.target_from) == ("bravo", "paired")
    assert [e.value for e in rep.events if e.event == "ability_object"] == [91.0]


def test_status_rows_only_when_the_demo_bears_the_bits_out():
    rd = _reader()
    bits = {"USING_ZIPLINE": 5, "IN_SHOP": 3, "STUNNED": 2, "FEARED": 9}
    line, shop = casts.FACTS.index("USING_ZIPLINE"), casts.FACTS.index("IN_SHOP")
    rd.mask_rows = [(1010, 20, 1 << 2), (1030, 20, 0), (1040, 20, 1 << 9)]
    rd.seen_states = Counter({(1 << 5, 1 << line): 100, (1 << 3, 1 << shop): 100, (0, 0): 100})
    rep = r.assemble(rd, Path("42.dem"), 8.0, [("build x", bits, False)])
    assert [(e.event, e.tick, e.text) for e in rep.events if "status" in e.event] == [
        ("status", 1010, "stunned"), ("status_end", 1030, "stunned")]  # feared lies above what was proven
    assert rep.states["passed"] and rep.states["notProven"] == ["feared"]
    rd = _reader()
    rd.mask_rows = [(1010, 20, 1 << 2)]
    rd.seen_states = Counter({(1 << 6, 1 << line): 100, (1 << 3, 1 << shop): 100})  # the zip line's bit moved
    rep = r.assemble(rd, Path("42.dem"), 8.0, [("build x", bits, False)])
    assert not [e for e in rep.events if "status" in e.event] and rep.states["passed"] is False


def test_the_table_carries_targets_and_places():
    rd = _live()
    rd.events = [Event(1010, 0.0, "ability", 20, text="ability_wall", to=(1.0, 2.0, 3.0), to_from="recorded",
                       target="#21", target_from="recorded")]
    row = next(x for x in r.table(r.assemble(rd, Path("42.dem"), 8.0)).to_pylist() if x["event"] == "ability")
    assert (row["toX"], row["toY"], row["toZ"], row["toFrom"]) == (1.0, 2.0, 3.0, "recorded")
    assert (row["target"], row["targetFrom"]) == ("bravo", "recorded")


def test_a_melee_swing_that_hits_nothing_is_an_attack():
    rd = _live()
    rd.ability_names[60] = "ability_melee_x"
    rd._swing(_Entity(60, m_hOwnerEntity=20, m_bUsingThisMelee=True, m_eCurrentAttackType=1), 0x02)
    rd._swing(_Entity(60, m_hOwnerEntity=20, m_bUsingThisMelee=False), 0x02)
    assert [(e.event, e.other, e.text) for e in rd.events] == [("attack", "light", "ability_melee_x")]
