"""
Deadlock demos (.dem): every hero's track, who played it, and what happened
where.

A Deadlock demo is a Source 2 demo, as a CS2 or Dota 2 one: Snappy-compressed
protobuf frames, 64 ticks a second, with every networked entity's state as
field deltas. It is read with gem's Source 2 reader (see `source2.py` for the
six things set right for Deadlock) and Deadlock's own messages are read from
Valve's definitions (`citadel_proto.py`). A demo is the server's recording
(the game's replay download, or a match broadcast), so it has all twelve
players every tick.

What becomes what
-----------------
* Heroes (`CCitadelPlayerPawn`, with its `CCitadelPlayerController` for the
  player): sampled `HZ` times a second - position, facing, health, level,
  souls, kills, deaths, assists, last hits, denies, hero and objective damage
  - one `position` row per sample.
* Deaths: the moment a hero's life state leaves "alive" (`death` at the hero),
  with the killer from the game's kill message where the demo has one, else
  the last hero that damaged it in the 15 seconds before; a `kill` row at the
  killer, `assist` rows at each other enemy hero that damaged the victim in
  that time. A `respawn` row where the hero comes back. A hero gone for
  less than six seconds (carried, teleporting) is no death: a `vanish` and a
  `reappear` row.
* Objectives: the Guardians, Walkers, Base Guardians, Shrines, the Patron,
  base sentries and the Mid-Boss, each an `objective_kill` row where it stood
  when it fell, credited to the last hero that damaged it; the Patron's phase
  changes, the Mid-Boss's spawn, and each Rejuvenator a team gets.
* Abilities: every cast of every ability and active item (an ability entity's
  cast time changing): an `ability` row at the caster, `text` the ability's
  game name (`citadel_ability_chrono_pulse_grenade`), `other` what it is
  (`ability` for the four hero abilities, `item`, `movement`, `weapon`),
  `value` its level (1 unlocked, 2-4 with its upgrades), the direction the
  hero looks. An ability with a channel goes off when the channel begins.
  Around it `cast_start` (the cast animation begins), `cast_stop` (broken off
  without going off) and `channel_end` (`value` the seconds channelled).
  What a cast was aimed at (`toX`, `toY`, `toZ`) and the unit it hit
  (`target`, a player's name or the `unit` of the units table) are given
  where the demo holds them, with where from (`toFrom`, `targetFrom`):
  `recorded` (the ability's own field) or `paired` (the first object it made,
  the first unit its damage or effect reached, within three seconds).
* What abilities put into the world (projectiles, walls, traps, turrets,
  areas): `ability_object` rows, one where it appears and one per sample
  while it moves, `value` its entity number, and an `ability_object_end`.
* States of a hero (`status`, `status_end`: stunned, silenced, slowed ...)
  from the game's own state bits, left out when the demo does not bear out
  which bit is which (`casts.py`; `selfCheck.states` in the document).
* Melee swings (`attack`, `other` light or heavy, hit or miss) and a hero's
  other form (`transform`, `transform_end`).
* Shots: every bullet the game sends (`GE_FireBullets`), a `shot` row at the
  muzzle with the shot's direction: tracers.
* Damage between heroes, item buys and sells, ability upgrades, souls gained,
  chat, map pings and map lines: rows at the player.
* Every other unit (troopers, neutrals, the objectives, summons): once a
  second into `<match>.units.parquet`.

Coordinates
-----------
Deadlock's world is Source 2's: X, Y level, Z up, in game units (an inch; a
hero is 40 across). An entity's position is a 512-unit cell plus an offset in
it, `world = cell * 512 - origin + offset`; the cells' origin is 32768 in
current builds (16384 in early ones), which the converter tells by where the
heroes stand (`cellOrigin` in the match document). The map tool writes its
level in the same units with the same axes, so a demo lands on its map.

Time is the game clock: seconds since the match started (negative before),
standing while the game is paused.
"""

from __future__ import annotations

import bisect
import json
import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import effects as effects_mod
from . import heat3d_check
from . import casts
from . import heroes as hero_table
from .source2 import handle_index

TICK_RATE = 64
#: Samples a second per hero: every eighth tick.
HZ = 8.0
CELL = 512.0
#: The cells' origin: current builds, then early ones.
ORIGINS = (32768.0, 16384.0)
#: Seconds before a death in which a hero's damage counts towards the kill.
CREDIT_SECONDS = 15.0
#: A hero "dead" for less than this is not dead: the game hides heroes for a moment (a carry, a teleport) the same
#: way. Such a pair is a `vanish` and a `reappear` row, no death; the shortest real respawn is far longer.
BRIEF_SECONDS = 6.0
TEAMS = {2: "Amber", 3: "Sapphire"}
#: A Steam id's individual-account base: id - base = the account id the game's own APIs use.
STEAM_ID_BASE = 0x0110000100000000

PAWN = "CCitadelPlayerPawn"
CONTROLLER = "CCitadelPlayerController"
RULES = "CCitadelGameRulesProxy"
#: Objective classes -> what the rows call them.
OBJECTIVES = {
    "CNPC_TrooperBoss": "Guardian",
    "CNPC_Boss_Tier2": "Walker",
    "CNPC_BarrackBoss": "Base Guardian",
    "CNPC_Boss_Tier3": "Patron",
    "CCitadel_Destroyable_Building": "Shrine",
    "CNPC_BaseDefenseSentry": "Base sentry",
    "CNPC_MidBoss": "Mid-Boss",
}
#: Units sampled once a second besides the objectives: any class starting with these.
UNIT_PREFIXES = ("CNPC_", "CCitadel_Destroyable_Building")
#: Abilities that move the hero, by their game name.
MOVEMENT = ("dash", "jump", "slide", "sprint", "mantle", "zip_line", "zipline", "climb_rope", "melee_parry", "hold_melee",
            "_melee", "teleport", "ping", "innate")

PAWN_FIELDS = (
    "CBodyComponent.m_cellX", "CBodyComponent.m_cellY", "CBodyComponent.m_cellZ",
    "CBodyComponent.m_vecX", "CBodyComponent.m_vecY", "CBodyComponent.m_vecZ",
    "m_angEyeAngles", "m_iHealth", "m_iMaxHealth", "m_lifeState", "m_iTeamNum", "m_nLevel", "m_nHeroID",
    "m_pMovementServices.m_bDucked", "m_fFlags", "m_eZipLineLaneColor", "m_bInItemShopZone",
)  # fmt: skip
CONTROLLER_FIELDS = {
    "souls": "m_iGoldNetWorth", "unspentSouls": "m_iGold", "kills": "m_iPlayerKills", "deaths": "m_iDeaths",
    "assists": "m_iPlayerAssists", "lastHits": "m_iLastHits", "denies": "m_iDenies", "heroDamage": "m_iHeroDamage",
    "heroHealing": "m_iHeroHealing", "selfHealing": "m_iSelfHealing", "objectiveDamage": "m_iObjectiveDamage",
    "abilityPoints": "m_iAPNetWorth", "killStreak": "m_iKillStreak",
}  # fmt: skip
#: The hero state's columns in the table after the fixed ones (numbers).
STATE_COLUMNS = ("pitch", *CONTROLLER_FIELDS, "crouch", "airborne", "zipline")
#: The words of the pawn's state bits: those the server sets, those the client predicts too.
MASK_FIELDS = tuple(f"m_pModifierProp.m_bvEnabled{which}StateMask.{k:04d}" for which in ("", "Predicted")
                    for k in range(casts.WORDS))
CAST_FIELDS = ("m_flCastCompletedTime", "m_bInCastDelay", "m_bChanneling", "m_eAbilitySlot")
#: Fields of an ability that name its target and the place it is aimed at.
TARGET_FIELDS = ("m_hTarget", "m_hGrabTarget")
AIM_FIELDS = ("m_vTargetPosition", "m_vLookTarget")
#: Fields of an object in the world that lead to the ability it is from.
SOURCE_FIELDS = ("m_hAbility", "m_hAbilityOwner", "m_hOwnerEntity")
#: Objects that name no ability: the class says which one.
OBJECT_ABILITY = {
    "CCitadel_FissureWall": "citadel_ability_fissure_wall", "CCitadel_Priest_SlideTrap": "ability_priest_beartrap",
    "CCitadelBulletTimeWarp": "citadel_ability_chrono_time_wall",
}  # fmt: skip
#: The class of an area an ability keeps in the world; its modifier names the ability.
AREA_CLASS = "CBaseEntity"
#: An object that moved less than this (game units) since its last row stands.
MOVED = 1.0
#: The swing types of a held melee attack (`m_eCurrentAttackType`): the tap, and the two charged ones.
SWINGS = {1: "light", 2: "heavy", 3: "heavy"}
#: Abilities that change the hero's form while a field of theirs is on: script name -> the form.
FORMS = {"ability_werewolf_transformation": "werewolf"}
#: The pawn's flag bit for standing on something (`m_fFlags`, as in every Source game).
ON_GROUND = 1


def posture(ducked: Any, flags: Any, zip_lane: Any) -> dict[str, float | None]:
    """Crouched, in the air, riding a zip line: 1 or 0 each, None where the demo does not say.

    A rider hangs on the line and touches no ground either; that is not a jump, so it is no `airborne` row.
    """
    riding = None if zip_lane is None else float(bool(zip_lane))
    air = None if flags is None else float(not int(flags) & ON_GROUND and not riding)
    return {"crouch": None if ducked is None else float(bool(ducked)), "airborne": air, "zipline": riding}


@dataclass
class Sample:
    tick: int
    time: float
    slot: int
    x: float
    y: float
    z: float
    health: int | None
    max_health: int | None
    level: int | None
    yaw: float | None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Event:
    tick: int
    time: float
    event: str
    slot: int
    x: float | None = None
    y: float | None = None
    z: float | None = None
    other: str = ""
    value: float | None = None
    text: str = ""
    dir: tuple[float, float, float] | None = None
    target: str = ""
    target_from: str = ""
    to: tuple[float, float, float] | None = None
    to_from: str = ""


@dataclass
class WorldObject:
    """Something an ability put into the world: its rows as (tick, x, y, z), raw (the cells' origin not taken off)."""

    index: int
    entity: Any
    born: int
    ability: str | int | None  # its script name, or the number of that name
    owner: int | None  # the caster's pawn index
    still: bool = False  # an area or a placed thing, not a projectile
    rows: list[tuple[int, float, float, float]] = field(default_factory=list)
    gone: int | None = None


@dataclass
class Replay:
    match_id: str
    hz: float = HZ
    players: list[dict[str, Any]] = field(default_factory=list)
    samples: list[Sample] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    #: (tick, time, index, class, name, team, x, y, z, health, max health, yaw, owner slot)
    units: list[tuple] = field(default_factory=list)
    info: dict[str, Any] = field(default_factory=dict)
    document: dict[str, Any] = field(default_factory=dict)
    completeness: dict[str, Any] = field(default_factory=dict)
    #: Every buff, debuff and shield on a unit (`effects.py`), as the arguments of `effects.table`.
    effects: tuple | None = None
    cross_check: dict[str, Any] = field(default_factory=dict)
    #: What the check of the state bits found (`casts.state_bits`).
    states: dict[str, Any] = field(default_factory=dict)
    casts: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------- small pieces


def coord(cell: int | None, offset: float | None, origin: float) -> float | None:
    """A world coordinate from an entity's cell and its offset in it."""
    if cell is None or offset is None:
        return None
    return cell * CELL - origin + offset


def pick_origin(raw_z: list[float]) -> float:
    """
    The cells' origin, from heroes' raw heights (`cell * 512 + offset`): the
    one that puts the median hero between 3000 under and 9000 over the
    world's zero (the map's streets are at 0..1500); 32768 when none does.
    """
    if raw_z:
        mid = sorted(raw_z)[len(raw_z) // 2]
        for o in ORIGINS:
            if -3000.0 <= mid - o <= 9000.0:
                return o
    return ORIGINS[0]


def look(yaw: float | None, pitch: float | None = 0.0) -> tuple[float | None, float | None, float | None]:
    """A direction from Source's yaw and pitch (degrees; pitch down is positive)."""
    if yaw is None or not math.isfinite(yaw):
        return (None, None, None)
    p = math.radians(pitch or 0.0)
    y = math.radians(yaw)
    return (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), -math.sin(p))


def ability_kind(name: str, slot: int | None) -> str:
    """What an ability is, by its game name and slot: `ability`, `item`, `movement`, `weapon`."""
    n = name.lower()
    if n.startswith("upgrade_") or n.startswith("citadel_item") or n.startswith("item_"):
        return "item"
    if "weapon" in n or "primary" in n:
        return "weapon"
    if any(m in n for m in MOVEMENT):
        return "movement"
    if slot is not None and 0 <= slot <= 3:
        return "ability"
    return "ability" if slot is None else "other"


def _vec(v: Any) -> tuple[float, float, float] | None:
    if v is None:
        return None
    return (float(v.x), float(v.y), float(v.z))


# ---------------------------------------------------------------- reading


class _Reader:
    """Everything taken from one parse: the sampler, the events, the units."""

    def __init__(self, parser: Any, hz: float, names: dict[str, str] | None = None) -> None:
        from gem.schema.sendtable.models import FieldAccessPlan

        from .citadel_proto import catalog

        self.p = parser
        self.cat = catalog()
        self.step = max(1, round(TICK_RATE / hz))
        self.names = names or {}
        self.plan_pawn = FieldAccessPlan(PAWN_FIELDS)
        self.plan_ctrl = FieldAccessPlan(tuple(CONTROLLER_FIELDS.values()) + (
            "m_iszPlayerName", "m_steamID", "m_nHeroID", "m_iTeamNum", "m_hHeroPawn", "m_hPawn", "m_nAssignedLane",
            "m_unLobbyPlayerSlot", "m_nOriginalLaneAssignment"))
        self.plan_unit = FieldAccessPlan(("CBodyComponent.m_cellX", "CBodyComponent.m_cellY", "CBodyComponent.m_cellZ",
                                          "CBodyComponent.m_vecX", "CBodyComponent.m_vecY", "CBodyComponent.m_vecZ",
                                          "m_iHealth", "m_iMaxHealth", "m_iTeamNum", "m_lifeState",
                                          "CBodyComponent.m_angRotation", "m_hOwnerEntity"))
        self.pawns: dict[int, Any] = {}
        self.controllers: dict[int, Any] = {}
        self.units: dict[int, Any] = {}
        self.rules: Any = None
        self.raw: list[tuple] = []  # (tick, slot, rawx, rawy, rawz, health, maxhealth, level, yaw, pitch, extra)
        self.unit_raw: list[tuple] = []
        self.events: list[Event] = []
        self.clock: dict[int, float] = {}
        self.last_tick = -10**9
        self.last_unit_tick = -10**9
        self.life: dict[int, int] = {}  # pawn index -> last life state
        self.objective_down: set[int] = set()
        self.objective_health: dict[int, tuple] = {}
        self.patron_phase: dict[int, int] = {}
        self.damage: dict[int, list[tuple[int, int, int]]] = {}  # victim index -> [(tick, attacker index, damage)]
        self.kill_msgs: list[tuple[int, Any]] = []
        self.boss_msgs: list[tuple[int, Any]] = []
        self.banned: list[int] = []
        self.game_over: dict[str, Any] = {}
        self.game_over_tick: int | None = None
        self.rejuv = {2: 0, 3: 0}
        self.casts: dict[int, casts.Cast] = {}
        self.ability_owner: dict[int, int | None] = {}  # ability entity -> its hero's pawn index
        self.name_of: dict[int, str] = {}  # an ability name's number -> the name
        self.sliding: dict[int, bool] = {}
        self.masks: dict[int, int] = {}
        self.mask_rows: list[tuple[int, int, int]] = []  # (tick, pawn index, state bits)
        self.seen_states: Counter = Counter()  # (state bits, facts) -> samples
        self.modifiers: dict[int, tuple[int, int, int]] = {}  # table index -> (carrier, modifier, serial)
        self.stated: Counter = Counter()  # (carrier, fact) -> modifiers on that state it
        self.hits: list[tuple[int, int, int, int]] = []  # (tick, attacker index, ability's number, victim index)
        self.used: list[tuple[int, int, str]] = []  # (tick, pawn index, ability) the game's own message of a cast
        self.stopped: list[tuple[Event, Event]] = []  # a cast's end without a completion, and as it would be if it went off
        self.objects: list[WorldObject] = []
        self.live: dict[int, WorldObject] = {}
        self.unit_names: dict[int, list[tuple[int, str]]] = {}  # entity index -> [(tick, class)]
        self.ability_names: dict[int, str] = {}
        self.chat: list[dict[str, Any]] = []
        self.effects = effects_mod.Effects()
        self.effect_names: dict[int, str] = {}
        self.match_id = 0
        self.winner: int | None = None
        self.messages = 0
        parser._on_entity_filtered(self._pawn, class_names=(PAWN,))
        parser._on_entity_filtered(self._controller, class_names=(CONTROLLER,))
        parser._on_entity_filtered(self._rules, class_names=(RULES,))
        parser._on_entity_filtered(self._unit, class_prefixes=UNIT_PREFIXES)
        parser._on_entity_fields(self._ability, required_fields=("m_flCastCompletedTime",), changed_fields=CAST_FIELDS)
        self.plan_mask = FieldAccessPlan(MASK_FIELDS)
        for call, name in ((self._state, MASK_FIELDS[0]), (self._slide, "m_bIsSliding"), (self._swing, "m_bUsingThisMelee"),
                           (self._form, "m_bIsTransformed")):
            parser._on_entity_fields(call, required_fields=(name,), changed_fields=MASK_FIELDS if call == self._state else (name,))
        # A field that never changes: called when an entity appears and goes, not each time it moves.
        parser._on_entity_fields(self._object, required_fields=("CBodyComponent.m_cellX",), changed_fields=("m_flCreateTime",))
        parser.on_tick_start(self._tick)
        parser.game_messages.append(self._message)

    # ------------------------------------------------------------ entities

    def _pawn(self, e: Any, op: Any) -> None:
        idx = e.get_index()
        if op & 0x04:  # deleted
            self.pawns.pop(idx, None)
            return
        self.pawns[idx] = e
        state = e.get("m_lifeState")
        before = self.life.get(idx)
        if state is not None and before is not None and (before == 0) != (state == 0):
            self.events.append(Event(self.p.tick, 0.0, "death" if state != 0 else "respawn", idx, value=float(state)))
        if state is not None:
            self.life[idx] = state

    def _controller(self, e: Any, op: Any) -> None:
        if op & 0x04:
            return
        self.controllers[e.get_index()] = e

    def _rules(self, e: Any, op: Any) -> None:
        self.rules = e
        mid = e.get("m_pGameRules.m_unMatchID")
        if mid:
            self.match_id = int(mid)
        w = e.get("m_pGameRules.m_iWinningTeam")
        if isinstance(w, int) and w in TEAMS:
            self.winner = w
        for team, key in ((2, "m_pGameRules.m_iAmberRejuvCount"), (3, "m_pGameRules.m_iSapphireRejuvCount")):
            n = e.get(key)
            if isinstance(n, int) and n > self.rejuv[team]:
                self.events.append(Event(self.p.tick, 0.0, "rejuvenator", -1, other=TEAMS[team], value=float(n),
                                         text=f"team {team}"))
                self.rejuv[team] = n

    def _unit(self, e: Any, op: Any) -> None:
        idx = e.get_index()
        cname = e.get_class_name()
        if op & 0x04:
            if cname in OBJECTIVES and idx not in self.objective_down and idx in self.objective_health:
                self._objective_down(idx, cname, self.objective_health[idx])
            self.units.pop(idx, None)
            return
        self.units[idx] = e
        if op & 0x01:
            self.unit_names.setdefault(idx, []).append((self.p.tick, cname))
        if cname in OBJECTIVES:
            hp = e.get("m_iHealth")
            life = e.get("m_lifeState")
            pos = self._pos(e, self.plan_unit)
            team = e.get("m_iTeamNum")
            if op & 0x01 and cname == "CNPC_MidBoss":
                self.events.append(Event(self.p.tick, 0.0, "mid_boss_spawn", -1, *(pos or (None, None, None)), other="Mid-Boss"))
            if pos is not None:
                self.objective_health[idx] = (pos, team, hp)
            if cname == "CNPC_Boss_Tier3":
                phase = e.get("m_ePhase")
                if isinstance(phase, int) and self.patron_phase.get(idx, phase) != phase and pos:
                    self.events.append(Event(self.p.tick, 0.0, "patron_phase", -1, *pos, other=TEAMS.get(team, ""),
                                             value=float(phase)))
                if isinstance(phase, int):
                    self.patron_phase[idx] = phase
            if idx not in self.objective_down and ((isinstance(hp, int) and hp <= 0 and not op & 0x01)
                                                   or (isinstance(life, int) and life != 0)):
                self._objective_down(idx, cname, self.objective_health.get(idx))

    def _objective_down(self, idx: int, cname: str, seen: tuple | None) -> None:
        self.objective_down.add(idx)
        pos, team = (seen[0], seen[1]) if seen else (None, None)
        x, y, z = pos if pos else (None, None, None)
        killer = self._last_hero_attacker(idx, self.p.tick)
        self.events.append(Event(self.p.tick, 0.0, "objective_kill", killer if killer is not None else -1, x, y, z,
                                 other=OBJECTIVES[cname], text=TEAMS.get(team, "") if isinstance(team, int) else ""))

    def _ability(self, e: Any, op: Any) -> None:
        idx = e.get_index()
        if op & 0x04:
            self.casts.pop(idx, None)
            self.ability_owner.pop(idx, None)
            return
        owner = handle_index(e.get("m_hOwnerEntity"))
        slot = e.get("m_eAbilitySlot")
        if op & 0x01 or idx not in self.casts:
            name = self.ability_names[idx] = self._entity_name(e) or e.get_class_name()
            self.name_of[casts.token(name)] = name
            self.ability_owner[idx] = owner
            self.casts[idx] = casts.Cast(e.get("m_flCastCompletedTime") or 0.0, bool(e.get("m_bInCastDelay")),
                                         bool(e.get("m_bChanneling")), self._now(), slot if _signature(slot) else None)
            return
        cast = self.casts[idx]
        if _signature(slot):
            cast.slot = slot
        rows = cast.step(e.get("m_flCastCompletedTime"), e.get("m_bInCastDelay"), e.get("m_bChanneling"), self._now())
        if not rows or owner not in self.pawns:
            return
        name = self.ability_names[idx]
        kind = ability_kind(name, slot if cast.slot is None else cast.slot)
        look_at = self.pawns[owner].get("m_angEyeAngles") if self.pawns[owner] is not None else None
        d = look(look_at[1], look_at[0]) if look_at else (None, None, None)
        for event, value, how in rows:
            ev = Event(self.p.tick, 0.0, event, owner, other=how or kind, value=value, text=name,
                       dir=d if d[0] is not None and event in ("ability", "cast_start") else None)
            went = ev if event == "ability" else None
            if event == "cast_stop":
                went = Event(self.p.tick, 0.0, "ability", owner, other=kind, text=name, dir=d if d[0] is not None else None)
                self.stopped.append((ev, went))
            if went:
                lvl = casts.level(e.get("m_nUpgradeInfo"))
                went.value = None if lvl is None else float(lvl)
                self._aimed(e, went)
            self.events.append(ev)

    def _aimed(self, e: Any, ev: Event) -> None:
        """The target and the place the ability itself names, where it has such fields."""
        for f in TARGET_FIELDS:
            hit = handle_index(e.get(f))
            if hit is not None:
                ev.target, ev.target_from = f"#{hit}", "recorded"  # named when the match is put together
                break
        for f in AIM_FIELDS:
            v = e.get(f)
            if v is not None and all(math.isfinite(c) and abs(c) < 1e6 for c in v) and any(v):
                ev.to, ev.to_from = (float(v[0]), float(v[1]), float(v[2])), "recorded"
                break

    def _slide(self, e: Any, op: Any) -> None:
        owner = handle_index(e.get("m_hOwnerEntity"))
        if owner is not None:
            self.sliding[owner] = bool(e.get("m_bIsSliding")) and not op & 0x04

    def _swing(self, e: Any, op: Any) -> None:
        owner = handle_index(e.get("m_hOwnerEntity"))
        if op & 0x05 or not e.get("m_bUsingThisMelee") or owner not in self.pawns:
            return
        self.events.append(Event(self.p.tick, 0.0, "attack", owner, other=SWINGS.get(e.get("m_eCurrentAttackType"), ""),
                                 text=self.ability_names.get(e.get_index(), "")))

    def _form(self, e: Any, op: Any) -> None:
        owner = handle_index(e.get("m_hOwnerEntity"))
        form = FORMS.get(self.ability_names.get(e.get_index(), ""))
        if op & 0x05 or form is None or owner not in self.pawns:
            return
        self.events.append(Event(self.p.tick, 0.0, "transform" if e.get("m_bIsTransformed") else "transform_end", owner, text=form))

    # ------------------------------------------------------------ states

    def _state(self, e: Any, op: Any) -> None:
        if e.get_class_name() != PAWN or op & 0x04:
            return
        idx = e.get_index()
        g = e._get_resolved
        words = [g(f) for f in e._resolve_fields(self.plan_mask)]
        mask = casts.mask_of(words[:casts.WORDS], words[casts.WORDS:])
        if mask != self.masks.get(idx, 0):
            self.masks[idx] = mask
            self.mask_rows.append((self.p.tick, idx, mask))

    def table_entries(self, table: Any, items: Any) -> None:
        """Entries the stream set in a string table: of `ActiveModifiers`, who carries what from whose ability."""
        if table.name != "ActiveModifiers":
            return
        for item in items:
            if not item.value:
                continue
            m = casts.modifier_entry(item.value)
            before = self.modifiers.get(item.index)
            on = m.get(casts.ENTRY_KIND) == casts.ENTRY_ON
            carrier = handle_index(m.get(casts.ENTRY_PARENT))
            now = (carrier, m.get(casts.ENTRY_MODIFIER), m.get(casts.ENTRY_SERIAL)) if on and carrier is not None else None
            if now == before:
                continue
            for entry, by in ((before, -1), (now, 1)):
                fact = casts.FACT_MODIFIERS.get(entry[1]) if entry else None
                if fact:
                    self.stated[entry[0], fact] += by
            if now is None:
                self.modifiers.pop(item.index, None)
                continue
            self.modifiers[item.index] = now
            caster, ability = handle_index(m.get(casts.ENTRY_CASTER)), m.get(casts.ENTRY_ABILITY)
            if caster is not None and ability:
                self.hits.append((self.p.tick, caster, ability, carrier))

    # ------------------------------------------------------------ objects

    def _object(self, e: Any, op: Any) -> None:
        idx = e.get_index()
        if op & 0x04:
            o = self.live.pop(idx, None)
            if o is not None:
                self._moved(o)
                o.gone = self.p.tick
            return
        cname = e.get_class_name()
        if not op & 0x01 or cname == PAWN or idx in self.casts:
            return
        ability: str | int | None = e.get("m_abilityID") or None
        owner = handle_index(e.get("m_hOwnerEntity"))
        still = ability is None
        for f in SOURCE_FIELDS if ability is None else ():
            source = handle_index(e.get(f))
            if source in self.ability_owner:
                ability, owner = self.ability_names[source], self.ability_owner[source]
                break
        if ability is None:
            ability = OBJECT_ABILITY.get(cname)
            if ability is None and cname != AREA_CLASS:
                return
        if owner in self.ability_owner:
            owner = self.ability_owner[owner]
        if owner not in self.pawns and isinstance(ability, str):
            # The object names nobody: the one hero in the match with this ability.
            of = {self.ability_owner[i] for i, n in self.ability_names.items() if n == ability and i in self.ability_owner}
            owner = of.pop() if len(of) == 1 else None
        o = WorldObject(idx, e, self.p.tick, ability, owner, still)
        self._moved(o)
        if o.rows:
            self.live[idx] = o
            self.objects.append(o)

    def _moved(self, o: WorldObject) -> None:
        """A row for the object where it is now, if it is not where its last row has it (or fixed to another entity)."""
        if handle_index(o.entity.get("CBodyComponent.m_hParent")) is not None:
            return
        at = self._pos(o.entity, self.plan_unit)
        if at is not None and (not o.rows or max(abs(a - b) for a, b in zip(at, o.rows[-1][1:])) > MOVED):
            o.rows.append((self.p.tick, *at))

    def _entity_name(self, e: Any) -> str:
        i = e.get("m_pEntity.m_nameStringTableIndex")
        table = self.p.string_tables.get_by_name("EntityNames")
        if table is None or i is None or i < 0:
            return ""
        item = table.items.get(i)
        return item[0] if item else ""

    # ------------------------------------------------------------ messages

    def _message(self, tick: int, number: int, payload: bytes) -> None:
        self.messages += 1
        name = self.cat.name(number)
        if name not in WANTED:
            return
        try:
            m = self.cat.decode(number, payload)
        except Exception:  # noqa: BLE001 - kept whole by the keeper; nothing to take from it here
            return
        if m is None:
            return
        if name == "k_EUserMsg_Damage":
            v, a = m.entindex_victim, m.entindex_attacker
            if v >= 0 and a >= 0:
                self.damage.setdefault(v, []).append((tick, a, int(m.damage)))
                if m.ability_id:
                    self.hits.append((tick, a, m.ability_id, v))
        elif name == "k_EUserMsg_AbilityNotify":
            v, a = handle_index(m.victim), handle_index(m.attacker)
            if v is not None and a is not None:
                self.hits.append((tick, a, m.ability_id, v))
        elif name == "k_EUserMsg_ImportantAbilityUsed":
            a = handle_index(m.caster)
            if a is not None:
                self.used.append((tick, a, m.ability_name))
        elif name == "k_EUserMsg_HeroKilled":
            self.kill_msgs.append((tick, m))
        elif name == "k_EUserMsg_BossKilled":
            self.boss_msgs.append((tick, m))
        elif name == "GE_FireBullets":
            o = _vec(m.origin) if m.HasField("origin") else None
            if o is not None and m.shooter_entity >= 0:
                a = m.angles
                d = look(a.y, a.x) if m.HasField("angles") else (None, None, None)
                self.events.append(Event(tick, 0.0, "shot", m.shooter_entity, *o, other="bullet",
                                         value=float(m.weapon_subclass_id) if m.weapon_subclass_id else None,
                                         dir=d if d[0] is not None else None))
        elif name == "k_EUserMsg_ChatMsg":
            self.events.append(Event(tick, 0.0, "chat", -(m.player_slot + 2), other="all" if m.all_chat else "team",
                                     text=m.text))
        elif name == "k_EUserMsg_MapPing":
            d = m.ping_data
            loc = _vec(d.ping_location) if d.HasField("ping_location") else None
            self.events.append(Event(tick, 0.0, "ping", -(d.sender_player_slot + 2), *(loc or (None, None, None)),
                                     other="minimap" if m.is_minimap_ping else "world", text=m.pinged_hero_name,
                                     value=float(d.ping_message_id) if d.ping_message_id else None))
        elif name == "k_EUserMsg_MapLine":
            ev = _map_line(m)
            if ev is not None:
                self.events.append(Event(tick, 0.0, "map_line", -(ev[0] + 2), ev[1], ev[2], None, value=ev[3]))
        elif name == "k_EUserMsg_ItemPurchaseNotification":
            self.events.append(Event(tick, 0.0, "item_sell" if m.sell else "item_buy", -(m.userid + 2),
                                     value=float(m.ability_id), other="quickbuy" if m.quickbuy else ""))
        elif name == "k_EUserMsg_AbilitiesChanged":
            change = {0: "purchased", 1: "upgraded", 2: "sold", 3: "swapped", 4: "leveled_up", 5: "failure"}.get(m.change, str(m.change))
            self.events.append(Event(tick, 0.0, "upgrade", -(m.purchaser_player_slot + 2), value=float(m.ability_id),
                                     other=change))
        elif name == "k_EUserMsg_CurrencyChanged":
            if m.delta:
                self.events.append(Event(tick, 0.0, "souls" if m.currency_type == 1 else f"currency_{m.currency_type}",
                                         -(m.userid + 2), value=float(m.delta), other=str(m.currency_source)))
        elif name == "k_EUserMsg_BannedHeroes":
            self.banned = list(m.banned_hero_ids)
        elif name == "k_EUserMsg_GameOver":
            from .keep import to_json

            self.game_over = to_json(m)
            self.game_over_tick = self.p.tick

    # ------------------------------------------------------------ sampling

    def _now(self) -> float:
        r = self.rules
        nt = self.p.net_tick
        if r is None:
            return nt / TICK_RATE
        start = r.get("m_pGameRules.m_flGameStartTime") or 0.0
        paused = r.get("m_pGameRules.m_nTotalPausedTicks") or 0
        if r.get("m_pGameRules.m_bGamePaused"):
            since = r.get("m_pGameRules.m_nPauseStartTick") or nt
            paused += max(0, nt - since)
        return (nt - paused) / TICK_RATE - (start if start > 0 else 0.0)

    def _tick(self, _net_tick: int) -> None:
        tick = self.p.tick
        self.clock[tick] = self._now()
        if tick - self.last_tick < self.step:
            return
        self.last_tick = tick
        by_pawn = {}
        for c in self.controllers.values():
            f = c._resolve_fields(self.plan_ctrl)
            pawn = handle_index(c._get_resolved(f[len(CONTROLLER_FIELDS) + 4])) or handle_index(c._get_resolved(f[len(CONTROLLER_FIELDS) + 5]))
            if pawn is not None:
                by_pawn[pawn] = (c, f)
        for idx, e in list(self.pawns.items()):
            f = e._resolve_fields(self.plan_pawn)
            g = e._get_resolved
            cx, cy, cz, vx, vy, vz = (g(f[k]) for k in range(6))
            if None in (cx, cy, cz, vx, vy, vz):
                continue
            ang = g(f[6]) or (None, None, None)
            ctrl = by_pawn.get(idx)
            extra = {}
            slot = -1
            if ctrl is not None:
                c, cf = ctrl
                slot = c.get_index() - 1
                for k, (name, _) in enumerate(CONTROLLER_FIELDS.items()):
                    extra[name] = c._get_resolved(cf[k])
            extra.update(posture(g(f[13]), g(f[14]), g(f[15])))
            facts = {"USING_ZIPLINE": g(f[15]), "IN_SHOP": g(f[16]), "SLIDING": self.sliding.get(idx),
                     "STUNNED": self.stated[idx, "STUNNED"] > 0, "BARRIER_ACTIVE": self.stated[idx, "BARRIER_ACTIVE"] > 0}
            self.seen_states[self.masks.get(idx, 0), sum(1 << k for k, n in enumerate(casts.FACTS) if facts[n])] += 1
            self.raw.append((tick, slot, idx, cx * CELL + vx, cy * CELL + vy, cz * CELL + vz, g(f[7]), g(f[8]), g(f[11]),
                             ang[1], ang[0], g(f[10]), extra))
        for o in self.live.values():
            self._moved(o)
        if tick - self.last_unit_tick >= TICK_RATE:
            self.last_unit_tick = tick
            for idx, e in list(self.units.items()):
                f = e._resolve_fields(self.plan_unit)
                g = e._get_resolved
                cx, cy, cz, vx, vy, vz = (g(f[k]) for k in range(6))
                if None in (cx, cy, cz, vx, vy, vz):
                    continue
                rot = g(f[10]) or (None, None, None)
                self.unit_raw.append((tick, idx, e.get_class_name(), g(f[8]), cx * CELL + vx, cy * CELL + vy,
                                      cz * CELL + vz, g(f[6]), g(f[7]), rot[1], handle_index(g(f[11]))))

    def _pos(self, e: Any, plan: Any) -> tuple[float, float, float] | None:
        f = e._resolve_fields(plan)
        g = e._get_resolved
        v = [g(f[k]) for k in range(6)]
        if None in v:
            return None
        return (v[0] * CELL + v[3], v[1] * CELL + v[4], v[2] * CELL + v[5])

    # ------------------------------------------------------------ credit

    def _last_hero_attacker(self, victim: int, tick: int) -> int | None:
        """The pawn index of the last hero that damaged `victim` in the credit window before `tick`."""
        for t, a, _ in reversed(self.damage.get(victim, [])):
            if t > tick:
                continue
            if tick - t > CREDIT_SECONDS * TICK_RATE:
                break
            if a in self.pawns or a in self.life:
                return a
        return None

    def assisters(self, victim: int, tick: int, killer: int | None) -> list[int]:
        out: list[int] = []
        for t, a, _ in reversed(self.damage.get(victim, [])):
            if t > tick:
                continue
            if tick - t > CREDIT_SECONDS * TICK_RATE:
                break
            if a != killer and a != victim and (a in self.pawns or a in self.life) and a not in out:
                out.append(a)
        return out


#: The game's messages the reader takes rows from (the keeper keeps every one).
WANTED = {
    "k_EUserMsg_Damage", "k_EUserMsg_AbilityNotify", "k_EUserMsg_ImportantAbilityUsed", "k_EUserMsg_HeroKilled", "k_EUserMsg_BossKilled", "GE_FireBullets", "k_EUserMsg_ChatMsg",
    "k_EUserMsg_MapPing", "k_EUserMsg_MapLine", "k_EUserMsg_ItemPurchaseNotification", "k_EUserMsg_AbilitiesChanged",
    "k_EUserMsg_CurrencyChanged", "k_EUserMsg_BannedHeroes", "k_EUserMsg_GameOver",
}  # fmt: skip


def _signature(slot: Any) -> bool:
    """One of the hero's four ability slots."""
    return isinstance(slot, int) and 0 <= slot <= 3


def _map_line(m: Any) -> tuple[int, float, float, float] | None:
    """A map line's (sender slot, x, y, 1 if it starts a line) - its fields vary by build; None when it has no point."""
    from .keep import to_json

    d = to_json(m)
    slot = int(d.get("sender_player_slot", d.get("player_slot", -1)) or -1)
    line = d.get("mapline") or d.get("map_line") or d
    x, y = line.get("x"), line.get("y")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None
    return slot, float(x), float(y), 1.0 if line.get("initial") else 0.0


# ---------------------------------------------------------------- assembling


def _table_hook(call: Callable[[Any, Any], None]) -> Callable[[], None]:
    """`call` for every string table entry the stream sets, after gem has set it; returns what undoes it."""
    import gem.state.string_table as gst

    before = gst._apply_items

    def applying(table: Any, items: Any) -> None:
        items = list(items)
        before(table, items)
        call(table, items)

    gst._apply_items = applying

    def restore() -> None:
        gst._apply_items = before

    return restore


def state_tables(build: int, game: str | None = None) -> list[tuple[str, dict[str, int], bool]]:
    """Tables of the state bits to try on a demo of `build`: the installed game's when it is the same build, the one
    kept here, then the installed game's of another build (a demo newer than this tool)."""
    from . import install

    kept = ("build 6965", casts.BITS_6965, build == 6965)
    if build == 6965:
        return [kept]
    try:
        folder = install.game_folder(game)
        bits = casts.bits_from_library(folder / "bin" / "win64" / "client.dll")
        have = install.game_build(folder)
    except (OSError, ValueError):
        return [kept]
    if not bits:
        return [kept]
    own = str(have) == str(build)
    installed = (f"installed build {have}", bits, own)
    return [installed, kept] if own else [kept, installed]


def read(path: str | Path, hz: float = HZ, keep: str | Path | None = None,
         say: Callable[[str], None] = lambda _: None, game: str | None = None) -> Replay:
    """One demo read whole; with `keep` (a folder), everything else it holds written beside (`keep.py`)."""
    from . import source2

    path = Path(path)
    parser_cls = source2.parser_class()
    p = parser_cls(str(path))
    reader = _Reader(p, hz)
    keeper = None
    if keep is not None:
        from .keep import Keeper, hook

        keeper = Keeper(p, keep, path.stem)
    undo = [effects_mod.hook(p, reader.effects), _table_hook(reader.table_entries)]
    if keeper is not None:
        undo.append(hook(p, keeper))
    say(f"reading {path.name}")
    try:
        p.parse()
    except BaseException:
        if keeper is not None:
            keeper.abandon()
        raise
    finally:
        for restore in reversed(undo):
            restore()
    reader.effect_names = effects_mod.names(p)
    replay = assemble(reader, path, hz, state_tables(p.deadlock_build, game))
    if not replay.states["passed"]:
        say("the demo does not bear out which state bit is which (another build of the game): no status rows")
    if keeper is not None:
        replay.completeness = keeper.finish(_clock(reader.clock), replay.match_id)
        replay.document.update(keeper.document)
    if p.parse_error is not None:
        replay.info["incomplete"] = {"reason": str(p.parse_error), "atTick": p.truncated_at_tick}
    replay.info["gameBuild"] = str(getattr(p, "deadlock_build", "") or "")
    return replay


def _clock(clock: dict[int, float]) -> Callable[[int], float]:
    ticks = sorted(clock)
    times = [clock[t] for t in ticks]

    def at(tick: int) -> float:
        if not ticks:
            return tick / TICK_RATE
        i = bisect.bisect_right(ticks, tick) - 1
        if i < 0:
            return times[0] - (ticks[0] - tick) / TICK_RATE
        return times[i] + (tick - ticks[i]) / TICK_RATE if tick != ticks[i] else times[i]

    return at


def _went_off(r: _Reader, rep: Replay) -> None:
    """Casts against the game's own message of a signature ability used, which comes in the same tick. A channel that
    is over in the tick it begins (a leap that strikes at once) never shows in the ability's fields: its cast looked
    broken off, and only the message says it went off."""
    said = set(r.used)
    went = {id(stop): ev for stop, ev in r.stopped if (stop.tick, stop.slot, stop.text) in said}
    r.events = [went.get(id(e), e) for e in r.events]
    if said:
        found = {(e.tick, e.slot, e.text) for e in r.events if e.event == "ability"}
        rep.casts = {"saidByTheGame": len(said), "found": len(said & found)}


def assemble(r: _Reader, path: Path, hz: float, tables: list[tuple[str, dict[str, int], bool]] | None = None) -> Replay:
    """The reader's raw takings as a Replay: positions in the world, players, events placed and credited."""
    at = _clock(r.clock)
    origin = pick_origin([row[5] for row in r.raw[:2000]])
    match_id = str(r.match_id or _id_from_name(path))
    rep = Replay(match_id=match_id, hz=hz)
    pawn_slot: dict[int, int] = {}
    for row in r.raw:
        tick, slot, pawn, rx, ry, rz, hp, mhp, lvl, yaw, pitch, team, extra = row
        if slot < 0:
            continue
        pawn_slot[pawn] = slot
        s = Sample(tick, at(tick), slot, rx - origin, ry - origin, rz - origin, hp, mhp, lvl, yaw,
                   dict(extra, pitch=pitch))
        rep.samples.append(s)
    rep.players = _players(r, pawn_slot)
    by_slot = {p["slot"]: p for p in rep.players}

    _went_off(r, rep)
    _pair_casts(r, origin)
    # Events: pawn indexes -> slots; message slots (stored as -(slot + 2)) -> slots; time on the game clock.
    brief(r.events)
    for e in r.events:
        e.time = at(e.tick)
        if e.event in AT_PAWN:
            pawn = e.slot
            e.slot = pawn_slot.get(pawn, -1)
            if e.event == "death":
                _credit(r, rep, e, pawn, pawn_slot, at)
        elif e.event == "shot":
            e.slot = pawn_slot.get(e.slot, -1)
            if e.x is not None:
                e.x, e.y, e.z = e.x, e.y, e.z  # bullets come in world units already
        elif e.event == "objective_kill":
            if e.slot >= 0:
                e.slot = pawn_slot.get(e.slot, -1)
            if e.x is not None:
                e.x, e.y, e.z = e.x - origin, e.y - origin, e.z - origin
        elif e.event in ("mid_boss_spawn", "patron_phase"):
            if e.x is not None:
                e.x, e.y, e.z = e.x - origin, e.y - origin, e.z - origin
        elif e.slot <= -2:
            e.slot = -e.slot - 2
        rep.events.append(e)
    rep.events = [e for e in rep.events if e.event != "shot" or e.slot >= 0]
    _hero_damage(r, rep, pawn_slot, at)
    _boss_messages(r, rep, pawn_slot, at)
    _named_targets(r, rep, pawn_slot)
    _object_rows(r, rep, pawn_slot, at, origin)
    _status_rows(r, rep, pawn_slot, at, tables or [("build 6965", casts.BITS_6965, False)])
    _effects(r, rep, pawn_slot, at)
    rep.events.sort(key=lambda e: (e.tick, e.event))
    for u in r.unit_raw:
        tick, idx, cname, team, rx, ry, rz, hp, mhp, yaw, owner = u
        rep.units.append((tick, at(tick), idx, cname, OBJECTIVES.get(cname, _unit_name(cname)), team, rx - origin,
                          ry - origin, rz - origin, hp, mhp, yaw, pawn_slot.get(owner, -1) if owner is not None else -1))
    duration = rep.samples[-1].time if rep.samples else 0.0
    rep.samples = without_waiting(rep.samples, rep.events)
    rep.info = {
        "map": "dl_midtown",
        "cellOrigin": origin,
        "durationSeconds": round(duration, 1),
        "winner": TEAMS.get(r.winner) if r.winner else None,
        "bannedHeroes": [{"id": h, "name": hero_table.hero_name(h)} for h in r.banned],
        "gameOver": r.game_over or None,
        "rejuvenators": {TEAMS[k]: v for k, v in r.rejuv.items()},
        "gameMessages": r.messages,
    }
    rep.info["gameOverTime"] = round(at(r.game_over_tick), 2) if r.game_over_tick is not None else None
    rep.cross_check = _cross_check(rep, r.game_over_tick)
    return rep


#: Events the reader stores by the hero's pawn index.
AT_PAWN = ("death", "respawn", "ability", "vanish", "reappear", "cast_start", "cast_stop", "channel_end", "attack",
           "transform", "transform_end")


def _number(r: _Reader, ability: str | int | None) -> int | None:
    return casts.token(ability) if isinstance(ability, str) else ability


def _areas(r: _Reader) -> None:
    """Each area without an ability gets the one whose modifier it carried when it appeared; the others are dropped."""
    by_index: dict[int, list[WorldObject]] = {}
    for o in r.objects:
        if o.ability is None:
            by_index.setdefault(o.index, []).append(o)
    for tick, caster, ability, carrier in r.hits:
        for o in by_index.get(carrier, ()):
            if o.ability is None and 0 <= tick - o.born + 2 <= 4:
                o.ability, o.owner = ability, caster
    r.objects = [o for o in r.objects if o.ability is not None]


def _pair_casts(r: _Reader, origin: float) -> None:
    """Where the ability itself names neither: a cast's target from the first unit it reached (a hero before others),
    its place from the first object it made (an area or a placed thing before where a projectile ended)."""
    _areas(r)
    window = int(casts.PAIR_SECONDS * TICK_RATE)
    cast_of: dict[tuple[int, int], list[Event]] = {}
    for e in r.events:
        if e.event == "ability":
            cast_of.setdefault((e.slot, casts.token(e.text)), []).append(e)
    hits: dict[tuple[int, int], list[tuple]] = {}
    for h in r.hits:
        key = (h[1], h[2])
        if key in cast_of and h[3] != h[1] and (h[3] in r.life or h[3] in r.unit_names):
            hits.setdefault(key, []).append(h)
    made: dict[tuple[int, int], list[tuple]] = {}
    for o in r.objects:
        key = (o.owner, _number(r, o.ability))
        if key in cast_of and o.rows:
            made.setdefault(key, []).append((o.born, o))
    for key, events in cast_of.items():
        times = sorted({e.tick for e in events})
        own = sorted(hits.get(key, []), key=lambda h: h[0])
        first = casts.pair(times, own, window)
        first.update(casts.pair(times, [h for h in own if h[3] in r.life], window))
        things = sorted(made.get(key, []), key=lambda m: m[0])
        place = casts.pair(times, things, window)
        place.update(casts.pair(times, [m for m in things if m[1].still], window))
        for e in events:
            if not e.target and e.tick in first:
                e.target, e.target_from = f"#{first[e.tick][3]}", "paired"
            if e.to is None and e.tick in place:
                _, x, y, z = place[e.tick][1].rows[-1]
                e.to, e.to_from = (x - origin, y - origin, z - origin), "paired"


def _named_targets(r: _Reader, rep: Replay, pawn_slot: dict[int, int]) -> None:
    """Targets by entity index (`#<index>`) -> the player's name, or the unit as the units table calls it."""
    for e in rep.events:
        if not e.target:
            continue
        idx = int(e.target[1:])
        name = rep_player(rep, pawn_slot[idx]).get("name", "") if idx in pawn_slot else ""
        if not name:
            was = [c for t, c in r.unit_names.get(idx, []) if t <= e.tick + casts.PAIR_SECONDS * TICK_RATE]
            name = f"{OBJECTIVES.get(was[-1], _unit_name(was[-1]))} #{idx}" if was else ""
        e.target = name
        if not name:
            e.target_from = ""


def _object_rows(r: _Reader, rep: Replay, pawn_slot: dict[int, int], at: Callable[[int], float], origin: float) -> None:
    for o in r.objects:
        slot = pawn_slot.get(o.owner, -1) if o.owner is not None else -1
        name = r.name_of.get(o.ability, "") if isinstance(o.ability, int) else o.ability
        if slot < 0 or not name:
            continue  # a tower's or a creep's
        kind = ability_kind(name, 0)
        for tick, x, y, z in o.rows:
            rep.events.append(Event(tick, at(tick), "ability_object", slot, x - origin, y - origin, z - origin, other=kind,
                                    value=float(o.index), text=name))
        if o.gone is not None:
            _, x, y, z = o.rows[-1]
            rep.events.append(Event(o.gone, at(o.gone), "ability_object_end", slot, x - origin, y - origin, z - origin,
                                    other=kind, value=float(o.index), text=name))


def _status_rows(r: _Reader, rep: Replay, pawn_slot: dict[int, int], at: Callable[[int], float],
                 tables: list[tuple[str, dict[str, int], bool]]) -> None:
    """`status` and `status_end` rows from the state bits, when the demo bears out one of `tables`."""
    use, rep.states = casts.state_bits(r.seen_states, tables)
    before: dict[int, int] = {}
    for tick, pawn, mask in r.mask_rows:
        slot = pawn_slot.get(pawn, -1)
        changed = mask ^ before.get(pawn, 0)
        before[pawn] = mask
        if slot < 0:
            continue
        for bit, word in use.items():
            if changed >> bit & 1:
                rep.events.append(Event(tick, at(tick), "status" if mask >> bit & 1 else "status_end", slot, text=word))


#: A dead hero this far (world units, about 20 m) from where they died is no body any more.
WAITING_UNITS = 800.0


def without_waiting(samples: list[Sample], events: list[Event]) -> list[Sample]:
    """The samples but those of a dead hero moved to the base: four seconds after a death the game takes the body away
    and keeps the hero, dead, at the base until they are back. Shown there they lay in the middle of their base."""
    spans: dict[int, list[list[float]]] = {}
    for e in events:
        if e.event == "death":
            spans.setdefault(e.slot, []).append([e.tick, math.inf])
        elif e.event == "respawn" and spans.get(e.slot):
            spans[e.slot][-1][1] = min(spans[e.slot][-1][1], e.tick)
    at: dict[int, int] = {}
    fell: dict[tuple[int, int], tuple[float, float]] = {}
    out = []
    for s in samples:
        own = spans.get(s.slot, [])
        i = at.get(s.slot, 0)
        while i < len(own) and s.tick >= own[i][1]:
            i += 1
        at[s.slot] = i
        if i < len(own) and s.tick >= own[i][0]:
            x, y = fell.setdefault((s.slot, i), (s.x, s.y))
            if math.hypot(s.x - x, s.y - y) > WAITING_UNITS:
                continue
        out.append(s)
    return out


def brief(events: list[Event]) -> None:
    """Deaths undone within `BRIEF_SECONDS` (by pawn, in tick order) become `vanish` / `reappear`, in place."""
    open_death: dict[int, Event] = {}
    for e in events:
        if e.event == "death":
            open_death[e.slot] = e
        elif e.event == "respawn":
            d = open_death.pop(e.slot, None)
            if d is not None and e.tick - d.tick < BRIEF_SECONDS * TICK_RATE:
                d.event, e.event = "vanish", "reappear"


def _credit(r: _Reader, rep: Replay, death: Event, pawn: int, pawn_slot: dict[int, int], at: Callable[[int], float]) -> None:
    """The killer and assisters of a hero's death: the game's kill message if one is near, else the damage before."""
    killer = None
    assist: list[int] = []
    for t, m in r.kill_msgs:
        if abs(t - death.tick) <= TICK_RATE and m.entindex_victim == pawn:
            killer = m.entindex_attacker if m.entindex_attacker >= 0 else None
            assist = [a for a in m.entindex_assisters if a != killer]
            break
    else:
        killer = r._last_hero_attacker(pawn, death.tick)
        assist = r.assisters(pawn, death.tick, killer)
    victim = rep_player(rep, death.slot)
    k_slot = pawn_slot.get(killer, -1) if killer is not None else -1
    death.other = rep_player(rep, k_slot).get("heroName", "") if k_slot >= 0 else ""
    if k_slot >= 0:
        rep.events.append(Event(death.tick, death.time, "kill", k_slot, other=victim.get("heroName", "")))
    for a in assist:
        a_slot = pawn_slot.get(a, -1)
        if a_slot >= 0:
            rep.events.append(Event(death.tick, death.time, "assist", a_slot, other=victim.get("heroName", "")))


def rep_player(rep: Replay, slot: int) -> dict[str, Any]:
    for p in rep.players:
        if p["slot"] == slot:
            return p
    return {}


def _hero_damage(r: _Reader, rep: Replay, pawn_slot: dict[int, int], at: Callable[[int], float]) -> None:
    """Damage between heroes as rows: `damage` at the attacker, `damaged` at the victim, `value` the damage."""
    for victim, hits in r.damage.items():
        v_slot = pawn_slot.get(victim, -1)
        for tick, attacker, dmg in hits:
            a_slot = pawn_slot.get(attacker, -1)
            if v_slot < 0 and a_slot < 0:
                continue
            t = at(tick)
            if a_slot >= 0:
                rep.events.append(Event(tick, t, "damage", a_slot, value=float(dmg),
                                        other=rep_player(rep, v_slot).get("heroName", "") if v_slot >= 0 else ""))
            if v_slot >= 0:
                rep.events.append(Event(tick, t, "damaged", v_slot, value=float(dmg),
                                        other=rep_player(rep, a_slot).get("heroName", "") if a_slot >= 0 else ""))


def _boss_messages(r: _Reader, rep: Replay, pawn_slot: dict[int, int], at: Callable[[int], float]) -> None:
    """The game's own objective kill messages, where the demo has them: their killer replaces the guessed one."""
    for tick, m in r.boss_msgs:
        killer = pawn_slot.get(handle_index(m.entity_killer) or -1, -1)
        near = [e for e in rep.events if e.event == "objective_kill" and abs(e.tick - tick) <= TICK_RATE]
        if near and killer >= 0:
            near[0].slot = killer


def _effects(r: _Reader, rep: Replay, pawn_slot: dict[int, int], at: Callable[[int], float]) -> None:
    """
    What was put on the heroes, as `modifier` and `modifier_end` rows at the hero it was on: everything somebody
    else caused, and what of their own runs out. `text` is the ability or item it is from, `other` the hero (or
    nothing: a unit) who caused it, `value` its length in seconds. What a hero always carries is in the sidecar only.
    """
    found = r.effects.all
    if not found:
        return
    heroes = {p["slot"]: p.get("heroName", "") for p in rep.players}
    for e in found:
        slot = pawn_slot.get(e.unit, -1)
        name = r.effect_names.get(e.ability)
        if slot < 0 or not name or (e.caster in (None, e.unit) and e.length is None):
            continue
        other = "" if e.caster == e.unit else heroes.get(pawn_slot.get(e.caster, -1), "") if e.caster is not None else ""
        for tick, what in ((e.start, "modifier"), (e.end, "modifier_end")):
            if tick is not None:
                rep.events.append(Event(tick, at(tick), what, slot, other=other, value=e.length, text=name))
    rep.effects = (found, r.effect_names, at, pawn_slot, {p["slot"]: p.get("name", "") for p in rep.players}, rep.match_id)


def _unit_name(cname: str) -> str:
    n = cname.removeprefix("CNPC_").removeprefix("CCitadel_")
    return {"Trooper": "Trooper", "TrooperNeutral": "Neutral", "Neutral_Bug": "Neutral"}.get(n, n.replace("_", " "))


def _players(r: _Reader, pawn_slot: dict[int, int]) -> list[dict[str, Any]]:
    out = []
    for idx, c in sorted(r.controllers.items()):
        team = c.get("m_iTeamNum")
        if team not in TEAMS:
            continue
        hero = c.get("m_nHeroID")
        steam = c.get("m_steamID")
        row = {
            "slot": idx - 1,
            "name": c.get("m_iszPlayerName") or "",
            "steamId": str(steam) if steam else "",
            "accountId": int(steam) - STEAM_ID_BASE if isinstance(steam, int) and steam > STEAM_ID_BASE else None,
            "team": TEAMS[team],
            "teamNumber": team,
            "heroId": hero,
            "heroName": hero_table.hero_name(hero),
            "heroCode": hero_table.hero_code(hero),
            "figure": hero_table.figure_name(hero),
            "lane": c.get("m_nOriginalLaneAssignment"),
        }
        for name, key in CONTROLLER_FIELDS.items():
            row[name] = c.get(key)
        out.append(row)
    return out


def _cross_check(rep: Replay, end_tick: int | None = None) -> dict[str, Any]:
    """
    Deaths and kills counted from the stream against the game's own
    scoreboard, per player; up to the game's end where the demo has it (the
    scoreboard stops there, the demo runs on a few seconds).
    """
    deaths: dict[int, int] = {}
    kills: dict[int, int] = {}
    for e in rep.events:
        if end_tick is not None and e.tick > end_tick:
            continue
        if e.event == "death":
            deaths[e.slot] = deaths.get(e.slot, 0) + 1
        elif e.event == "kill":
            kills[e.slot] = kills.get(e.slot, 0) + 1
    rows = []
    for p in rep.players:
        rows.append({"slot": p["slot"], "deaths": [deaths.get(p["slot"], 0), p.get("deaths")],
                     "kills": [kills.get(p["slot"], 0), p.get("kills")]})
    same_d = sum(1 for x in rows if x["deaths"][0] == x["deaths"][1])
    same_k = sum(1 for x in rows if x["kills"][0] == x["kills"][1])
    return {"note": "[from the stream, the game's scoreboard] per player", "players": rows,
            "deathsMatch": f"{same_d}/{len(rows)}", "killsMatch": f"{same_k}/{len(rows)}"}


def _id_from_name(path: Path) -> str:
    import re

    m = re.match(r"(\d+)", path.stem)
    return m.group(1) if m else path.stem


# ---------------------------------------------------------------- writing

#: How the viewer should read the table (the `heat3d` key in the Parquet footer).
HINTS = {
    "version": 1,
    "kind": "deadlock-demo",
    "map": "dl_midtown",
    # Source 2's world, as CS2's and Dota's: Z up, drawn with Y negated so the map is not mirrored.
    "axes": {"up": "z", "flipX": False, "flipY": True, "flipZ": False, "scale": 1},
    # Game units are inches: 32 makes the viewer's figures true size (40 units a metre), as CS2's tables.
    "entity": {"size": 32},
    "columns": {
        "x": "x", "y": "y", "z": "z", "time": "time", "timeUnit": "seconds",
        "personId": "player", "teamId": "team", "sessionId": "life",
        "lookMode": "vector", "dirX": "dirX", "dirY": "dirY", "dirZ": "dirZ",
        "extra": ["event", "hero", "figure", "other", "health", "level", "match", "value", "text", "souls", "target",
                  "crouch", "airborne"],
    },
}  # fmt: skip

#: What a cast was aimed at and whom it hit, and where each is from.
AIM_COLUMNS = ("target", "targetFrom", "toX", "toY", "toZ", "toFrom")
COLUMNS = ("time", "tick", "event", "slot", "player", "figure", "hero", "team", "life", "x", "y", "z", "health",
           "maxHealth", "level", "other", "value", "text", "dirX", "dirY", "dirZ", *AIM_COLUMNS, *STATE_COLUMNS)


def place(rep: Replay) -> None:
    """Each event without a position gets its player's then: the last sample at or before it, else the first after. One
    who is back stands where the first sample from then on has them, not where they died."""
    by_slot: dict[int, list[Sample]] = {}
    for s in rep.samples:
        by_slot.setdefault(s.slot, []).append(s)
    ticks = {slot: [s.tick for s in track] for slot, track in by_slot.items()}
    for e in rep.events:
        track = by_slot.get(e.slot)
        if not track:
            continue
        i = bisect.bisect_right(ticks[e.slot], e.tick)
        s = track[i - 1] if i > 0 else track[0]
        if e.event == "respawn" and s.tick < e.tick and i < len(track):
            s = track[i]
        if e.x is None or e.y is None:
            e.x, e.y, e.z = s.x, s.y, s.z
        elif e.z is None:
            e.z = s.z


def table(rep: Replay) -> Any:
    """Positions and events as one table, in time order, with the hints in its footer."""
    import numpy as np
    import pyarrow as pa

    place(rep)
    by_slot = {p["slot"]: p for p in rep.players}
    deaths: dict[int, list[int]] = {}
    for e in rep.events:
        if e.event == "death":
            deaths.setdefault(e.slot, []).append(e.tick)
    rows: dict[str, list[Any]] = {k: [] for k in COLUMNS}

    def add(tick: int, t: float, event: str, slot: int, x: float, y: float, z: float, hp: Any, mhp: Any, lvl: Any,
            other: str, value: Any, text: str, d: tuple, state: dict[str, Any], aim: Event | None = None) -> None:
        p = by_slot.get(slot, {})
        life = 1 + bisect.bisect_left(deaths.get(slot, []), tick)
        for k, v in (("time", t), ("tick", tick), ("event", event), ("slot", slot), ("player", p.get("name", "")),
                     ("figure", p.get("figure", "")), ("hero", p.get("heroName", "")), ("team", p.get("team", "")),
                     ("life", life), ("x", x), ("y", y), ("z", z), ("health", hp), ("maxHealth", mhp), ("level", lvl),
                     ("other", other), ("value", value), ("text", text), ("dirX", d[0]), ("dirY", d[1]),
                     ("dirZ", d[2])):
            rows[k].append(v)
        to = aim.to if aim is not None and aim.to is not None else (None, None, None)
        for k, v in zip(AIM_COLUMNS, (aim.target, aim.target_from, *to, aim.to_from) if aim is not None else ("", "", *to, "")):
            rows[k].append(v)
        for k in STATE_COLUMNS:
            v = state.get(k)
            rows[k].append(None if v is None else float(v))

    for s in rep.samples:
        add(s.tick, s.time, "position", s.slot, s.x, s.y, s.z, s.health, s.max_health, s.level, "", None, "",
            look(s.yaw, 0.0), s.extra)
    for e in rep.events:
        if e.x is None or e.y is None or e.slot < 0 and e.event not in ("objective_kill", "mid_boss_spawn", "patron_phase"):
            continue
        add(e.tick, e.time, e.event, e.slot, e.x, e.y, 0.0 if e.z is None else e.z, None, None, None, e.other, e.value,
            e.text, e.dir or (None, None, None), {}, e)
    n = len(rows["time"])
    order = np.lexsort((np.array(rows["slot"], dtype=np.int64),
                        np.array([0 if ev == "position" else 1 for ev in rows["event"]], dtype=np.int64),
                        np.array(rows["tick"], dtype=np.int64))) if n else np.zeros(0, dtype=np.int64)

    def ints(name: str, kind: Any) -> Any:
        values = [rows[name][i] for i in order]
        mask = np.array([v is None for v in values], dtype=bool)
        data = np.array([0 if v is None else v for v in values], dtype=np.int64)
        return pa.array(data, type=kind, mask=mask if mask.any() else None)

    def floats(name: str, kind: Any) -> Any:
        values = np.array([np.nan if rows[name][i] is None else rows[name][i] for i in order], dtype=np.float64)
        return pa.array(values, type=kind, from_pandas=True)

    def text(name: str) -> Any:
        return pa.array([rows[name][i] for i in order], type=pa.string()).dictionary_encode()

    columns = {
        "match": pa.array([rep.match_id] * n, type=pa.string()).dictionary_encode(),
        "map": pa.array([rep.info.get("map", "dl_midtown")] * n, type=pa.string()).dictionary_encode(),
        "time": floats("time", pa.float64()),
        "tick": ints("tick", pa.int32()),
        "event": text("event"),
        "slot": ints("slot", pa.int8()),
        "player": text("player"),
        "figure": text("figure"),
        "hero": text("hero"),
        "team": text("team"),
        "life": ints("life", pa.int16()),
        "x": floats("x", pa.float32()),
        "y": floats("y", pa.float32()),
        "z": floats("z", pa.float32()),
        "health": ints("health", pa.int32()),
        "maxHealth": ints("maxHealth", pa.int32()),
        "level": ints("level", pa.int16()),
        "other": text("other"),
        "value": floats("value", pa.float32()),
        "text": text("text"),
        "dirX": floats("dirX", pa.float32()),
        "dirY": floats("dirY", pa.float32()),
        "dirZ": floats("dirZ", pa.float32()),
        **{k: floats(k, pa.float32()) if k.startswith("to") and k != "toFrom" else text(k) for k in AIM_COLUMNS},
        **{k: floats(k, pa.float32()) for k in STATE_COLUMNS},
    }
    hints = dict(HINTS, hz=rep.hz, map=rep.info.get("map", "dl_midtown"))
    return pa.table(columns).replace_schema_metadata({"heat3d": json.dumps(hints)})


UNIT_HINTS = {
    **HINTS,
    "kind": "deadlock-demo-units",
    "columns": {**HINTS["columns"], "personId": "unit", "sessionId": "match",
                "extra": ["name", "class", "team", "health", "owner", "match"]},
}


def units_table(rep: Replay) -> Any:
    """Every unit but the heroes, once a second: troopers, neutrals, the objectives, summons."""
    import numpy as np
    import pyarrow as pa

    u = rep.units

    def col(i: int) -> list[Any]:
        return [row[i] for row in u]

    def floats(values: list[Any], kind: Any = pa.float32()) -> Any:
        return pa.array(np.array([np.nan if v is None else v for v in values], dtype=np.float64), type=kind, from_pandas=True)

    yaw = np.array([np.nan if v is None else v for v in col(11)], dtype=np.float64) if u else np.zeros(0)
    columns = {
        "match": pa.array([rep.match_id] * len(u), type=pa.string()).dictionary_encode(),
        "map": pa.array([rep.info.get("map", "dl_midtown")] * len(u), type=pa.string()).dictionary_encode(),
        "time": floats(col(1), pa.float64()),
        "tick": pa.array(col(0), type=pa.int32()),
        "unit": pa.array([f"{name} #{index}" for index, name in zip(col(2), col(4))], type=pa.string()).dictionary_encode(),
        "class": pa.array(col(3), type=pa.string()).dictionary_encode(),
        "name": pa.array(col(4), type=pa.string()).dictionary_encode(),
        "team": pa.array([TEAMS.get(t, "Neutral" if t in (0, 4) else str(t if t is not None else "")) for t in col(5)],
                         type=pa.string()).dictionary_encode(),
        "x": floats(col(6)),
        "y": floats(col(7)),
        "z": floats(col(8)),
        "health": floats(col(9)),
        "maxHealth": floats(col(10)),
        "dirX": pa.array(np.cos(np.radians(yaw)), type=pa.float32(), from_pandas=True),
        "dirY": pa.array(np.sin(np.radians(yaw)), type=pa.float32(), from_pandas=True),
        "dirZ": pa.array(np.where(np.isfinite(yaw), 0.0, np.nan), type=pa.float32(), from_pandas=True),
        "owner": pa.array(col(12), type=pa.int16()),
    }
    return pa.table(columns).replace_schema_metadata({"heat3d": json.dumps(dict(UNIT_HINTS, hz=1.0))})


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 1)


def summary(rep: Replay) -> dict[str, Any]:
    """The match as one document: teams, result, every player's line, deaths, objectives, the self-check."""
    place(rep)

    def at(e: Event) -> dict[str, Any]:
        return {"time": round(e.time, 1), "slot": e.slot, "x": _r(e.x), "y": _r(e.y), "z": _r(e.z)}

    counts: dict[str, int] = {}
    for e in rep.events:
        counts[e.event] = counts.get(e.event, 0) + 1
    check: dict[str, Any] = {}
    if rep.completeness:
        c = dict(rep.completeness)
        c["sidecars"] = [*c.get("sidecars", []), *([f"{rep.match_id}.units.parquet"] if rep.units else []),
                         *([f"{rep.match_id}.effects.parquet"] if rep.effects else [])]
        check["completeness"] = c
    if rep.cross_check:
        check["crossCheck"] = rep.cross_check
    if rep.states:
        check["states"] = rep.states
    if rep.casts:
        check["casts"] = rep.casts
    return {
        "format": "heat3d-deadlock-match",
        "version": 1,
        "match": rep.match_id,
        "game": "deadlock",
        **rep.info,
        "teams": {"Amber": "The Hidden King (team 2)", "Sapphire": "The Archmother (team 3)"},
        "players": rep.players,
        "deaths": [{**at(e), "by": e.other} for e in rep.events if e.event == "death"],
        "objectives": [{**at(e), "what": e.other, "team": e.text} for e in rep.events if e.event == "objective_kill"],
        "samples": {"hz": rep.hz, "rows": len(rep.samples)},
        "units": {"hz": 1.0, "rows": len(rep.units), "count": len({u[2] for u in rep.units})},
        "events": dict(sorted(counts.items())),
        **rep.document,
        "selfCheck": check,
        "conventions": {
            "coordinates": "Deadlock world units (an inch): x, y level, z up; the minimap spans -10752..10752",
            "time": "the game clock in seconds since the match started, standing while paused",
            "teams": "Amber is the game's team 2, Sapphire team 3",
            "places": "a death where the hero fell, a kill where the killer stood, an objective where it stood, "
                      "an ability where its caster stood, a shot at the muzzle",
        },
    }


def write(rep: Replay, folder: str | Path) -> tuple[Path, Path]:
    """`<match>.parquet`, `<match>.match.json`, `<match>.units.parquet` and `<match>.effects.parquet` in `folder`."""
    import pyarrow.parquet as pq

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data = folder / f"{rep.match_id}.parquet"
    doc = folder / f"{rep.match_id}.match.json"
    document = summary(rep)
    # A Deadlock match ends with a Patron destroyed.
    heroes = heat3d_check.with_outcome(table(rep), document.get("winner"), "objective")
    pq.write_table(heat3d_check.stamp(heroes, document, "deadlock"), data, compression="snappy", row_group_size=256_000)
    if rep.units:
        pq.write_table(units_table(rep), folder / f"{rep.match_id}.units.parquet", compression="snappy",
                       row_group_size=256_000)
    if rep.effects:
        effects_mod.write(folder / f"{rep.match_id}.effects.parquet", *rep.effects)
    doc.write_text(json.dumps(document, ensure_ascii=False, default=str, separators=(",", ":")), encoding="utf-8")
    return data, doc


def convert(path: str | Path, folder: str | Path, hz: float = HZ, keep: bool = True,
            say: Callable[[str], None] = lambda _: None, game: str | None = None) -> tuple[Path, Path]:
    """One demo into `folder`: read, with everything else it holds kept beside (`keep.py`), then written."""
    return write(read(path, hz, keep=folder if keep else None, say=say, game=game), folder)
