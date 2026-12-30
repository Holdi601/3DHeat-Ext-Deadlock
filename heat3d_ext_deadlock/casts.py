"""
Casts, unit states and ability objects from what a Deadlock demo networks, apart from the reader (`replay.py`), so
each rule can be tried on made-up values.

- `Cast` follows one ability entity's fields: when its cast delay begins (`m_bInCastDelay`), when it goes off
  (`m_flCastCompletedTime`, or the start of its channel), when it is broken off, and how long it channelled.
- A name's number: the game names abilities and modifiers on the wire by a hash of their script name (`token`), a
  modifier inside an ability by the path to it (`ability/modifier`).
- `modifier_entry` reads an entry of the `ActiveModifiers` string table: which unit carries which modifier, from whose
  ability.
- Unit states (stunned, silenced ...) are bits of `m_pModifierProp.m_bvEnabledStateMask`; which bit is which is the
  game's own enum (`MODIFIER_STATE_*`), which can change between builds. `state_bits` checks a table of bits against
  facts the same demo states in another way, and gives only the bits those facts bear out.
"""

from __future__ import annotations

import re
import struct
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HASH_SEED = 0x31415926


def token(name: str) -> int:
    """The number the game sends for a script name (MurmurHash2 of the lower-case name)."""
    d = name.lower().encode()
    m, n, mask = 0x5BD1E995, len(d), 0xFFFFFFFF
    h = (HASH_SEED ^ n) & mask
    i = 0
    while n - i >= 4:
        k = int.from_bytes(d[i:i + 4], "little") * m & mask
        k = (k ^ k >> 24) * m & mask
        h = h * m & mask ^ k
        i += 4
    if i < n:
        h = (h ^ int.from_bytes(d[i:], "little")) * m & mask
    h = (h ^ h >> 13) * m & mask
    return h ^ h >> 15


# ---------------------------------------------------------------- casts


@dataclass
class Cast:
    """One ability entity's cast fields as last seen; `step` says what a change of them means."""

    completed: float = 0.0
    delay: bool = False
    channel: bool = False
    channel_from: float = 0.0
    #: The hero slot (0-3) the ability has or had: an ability with a second use leaves its slot while that is on.
    slot: int | None = None

    def step(self, completed: float | None, delay: Any, channel: Any, now: float) -> list[tuple[str, float | None, str]]:
        """(row, value, how) for the fields' new values: `cast_start`, `ability`, `cast_stop`, `channel_end` (`value`
        the seconds channelled, `how` "completed" or "stopped")."""
        completed, delay, channel = completed or 0.0, bool(delay), bool(channel)
        done = completed > self.completed
        out: list[tuple[str, float | None, str]] = []
        begun = channel and not self.channel
        if (delay and not self.delay) or (begun and not self.delay):
            out.append(("cast_start", None, ""))
        if self.channel and not channel:
            out.append(("channel_end", round(now - self.channel_from, 3), "completed" if done else "stopped"))
        # A channel's completion is its end, not a second cast.
        went = begun or (done and not self.channel)
        if went:
            out.append(("ability", None, ""))
        elif self.delay and not delay:
            out.append(("cast_stop", None, ""))
        if begun:
            self.channel_from = now
        self.completed, self.delay, self.channel = completed, delay, channel
        return out


def level(upgrade_info: Any) -> int | None:
    """An ability's level from its packed upgrades: 1 unlocked, 2-4 with its first, second and third upgrade; None
    before it is unlocked."""
    if not isinstance(upgrade_info, int) or upgrade_info <= 0:
        return None
    return bin(upgrade_info >> 16 & 0xFFFF).count("1") or None


# ---------------------------------------------------------------- active modifiers


def modifier_entry(data: bytes) -> dict[int, Any]:
    """The first value of each field of an `ActiveModifiers` entry (a protobuf message), by field number."""
    out: dict[int, Any] = {}
    i, n = 0, len(data)

    def varint() -> int:
        nonlocal i
        r = shift = 0
        while True:
            c = data[i]
            i += 1
            r |= (c & 127) << shift
            shift += 7
            if c < 128:
                return r

    try:
        while i < n:
            key = varint()
            kind = key & 7
            if kind == 0:
                v: Any = varint()
            elif kind == 5:
                v = struct.unpack_from("<f", data, i)[0]
                i += 4
            elif kind == 1:
                v = struct.unpack_from("<d", data, i)[0]
                i += 8
            elif kind == 2:
                size = varint()
                v = data[i:i + size]
                i += size
            else:
                break
            out.setdefault(key >> 3, v)
    except (IndexError, struct.error):
        pass
    return out


#: Fields of an entry: what it says (1 on, 2 off), the unit that carries the modifier, the entry's serial, the
#: modifier, who caused it, the ability it is from (its name's number).
ENTRY_KIND, ENTRY_PARENT, ENTRY_SERIAL, ENTRY_MODIFIER, ENTRY_CASTER, ENTRY_ABILITY = 1, 2, 3, 4, 9, 13
ENTRY_ON, ENTRY_OFF = 1, 2


# ---------------------------------------------------------------- unit states

#: The game's state -> what the rows call it. BLIND, FEARED: the names exist in the game; see `state_bits`.
STATUS = {
    "STUNNED": "stunned", "SILENCED": "silenced", "IMMOBILIZED": "rooted", "DISARMED": "disarmed", "SLOWED": "slowed",
    "INVISIBLE_TO_ENEMY": "invisible", "INVULNERABLE": "invulnerable", "STATUS_IMMUNE": "immune", "FEARED": "feared",
    "IS_ASLEEP": "asleep", "BLIND": "blind", "MUTED": "muted", "BARRIER_ACTIVE": "shielded",
    "UNSTOPPABLE": "unstoppable",
}  # fmt: skip
#: Facts a demo states without the bits -> the state that must say the same.
FACTS = ("USING_ZIPLINE", "IN_SHOP", "SLIDING", "STUNNED", "BARRIER_ACTIVE")
#: Facts that hold one way only: the fact implies the bit, the bit may be on for other reasons.
IMPLIES = ("STUNNED", "BARRIER_ACTIVE")
#: Modifiers whose effect is known by what they are: a knockdown or a parried melee stuns, a barrier shields.
FACT_MODIFIERS = {
    **{token(n): "STUNNED" for n in (
        "modifier_citadel_knockdown", "modifier_citadel_stunned", "modifier_citadel_stunned_no_cc_diminish",
        "citadel_ability_melee_parry/modifier_citadel_parried_stun")},
    **{token(n): "BARRIER_ACTIVE" for n in (
        "upgrade_guardian_ward/modifier_guardian_ward", "ability_bookworm_knightbarrier/knightbarrier")},
}  # fmt: skip
#: The bits of `MODIFIER_STATE_*` in the game's client library, build 6965 (a build 6895 demo bears them out).
BITS_6965 = {
    "BLIND": 8, "IMMOBILIZED": 13, "DISARMED": 14, "MUTED": 15, "SILENCED": 17, "STUNNED": 20, "INVULNERABLE": 21,
    "STATUS_IMMUNE": 26, "UNSTOPPABLE": 28, "INVISIBLE_TO_ENEMY": 34, "IN_SHOP": 51, "SLOWED": 67, "SLIDING": 71,
    "IS_ASLEEP": 81, "USING_ZIPLINE": 89, "BARRIER_ACTIVE": 317, "FEARED": 351,
}  # fmt: skip
#: Samples (8 a second, per hero) a fact needs before it can prove anything, and the share that must agree.
EVIDENCE = 24
AGREE = 0.95
#: 32-bit words of the mask.
WORDS = 12


def mask_of(*masks: list[Any]) -> int:
    """The state words of one or more masks as one number (a state on in any of them is on)."""
    out = 0
    for words in masks:
        for k, w in enumerate(words):
            if w:
                out |= (int(w) & 0xFFFFFFFF) << (32 * k)
    return out


def agreement(seen: Counter, bits: dict[str, int]) -> dict[str, tuple[int, float]]:
    """Per fact (samples it was on, how far its bit agrees: both on / either on, or for `IMPLIES` / fact on).

    `seen` counts the samples by (mask, facts on: a bit per `FACTS`).
    """
    out = {}
    for k, name in enumerate(FACTS):
        if name not in bits:
            continue
        both = fact = either = 0
        for (mask, facts), n in seen.items():
            f, b = facts >> k & 1, mask >> bits[name] & 1
            fact += n * f
            both += n * (f & b)
            either += n * (f | b)
        out[name] = (fact, both / (fact if name in IMPLIES else either) if fact else 0.0)
    return out


def state_bits(seen: Counter, tables: list[tuple[str, dict[str, int], bool]]) -> tuple[dict[int, str], dict[str, Any]]:
    """
    Bit -> status word for the first of `tables` ((where from, state -> bit, from the demo's own build)) the demo bears
    out, and what the check found.

    A table passes when at least two facts have evidence and every one that has agrees. A state added to the enum moves
    all later ones, so a table of another build is only believed up to the highest bit a fact proves; one of the demo's
    own build is believed whole.
    """
    tried = []
    for source, bits, own in tables:
        found = agreement(seen, bits)
        proven = {n: a for n, (fact, a) in found.items() if fact >= EVIDENCE}
        report = {n: {"samples": fact, "agree": round(a, 4)} for n, (fact, a) in found.items()}
        if len(proven) >= 2 and all(a >= AGREE for a in proven.values()):
            top = max(bits[n] for n in proven)
            use = {b: STATUS[n] for n, b in bits.items() if n in STATUS and (own or b <= top)}
            left = sorted(STATUS[n] for n, b in bits.items() if n in STATUS and b not in use)
            return use, {"bitsFrom": source, "facts": report, "passed": True, "notProven": left}
        tried.append({"bitsFrom": source, "facts": report, "passed": False})
    return {}, {"passed": False, "tried": tried}


_STATE = re.compile(rb"\x00MODIFIER_STATE_([A-Z0-9_]+)(?=\x00)")


def bits_from_library(path: str | Path, wanted: Any = None) -> dict[str, int]:
    """`MODIFIER_STATE_*` -> bit from the game's client library on disk (the enum's table: a pointer to each name,
    then its number); names without one plain number are left out."""
    b = Path(path).read_bytes()
    try:
        pe = struct.unpack_from("<I", b, 0x3C)[0]
        count = struct.unpack_from("<H", b, pe + 6)[0]
        optional = struct.unpack_from("<H", b, pe + 20)[0]
        base = struct.unpack_from("<Q", b, pe + 24 + 24)[0]
        sections = [struct.unpack_from("<IIII", b, pe + 24 + optional + 40 * k + 8) for k in range(count)]
    except struct.error:
        return {}
    wanted = set(wanted) if wanted is not None else {*STATUS, *FACTS}
    out: dict[str, int] = {}
    for m in _STATE.finditer(b):
        name = m[1].decode()
        if name not in wanted:
            continue
        at = m.start() + 1
        address = next((base + va + at - raw for _, va, size, raw in sections if raw <= at < raw + size), None)
        if address is None:
            continue
        pointer = struct.pack("<Q", address)
        values = set()
        i = b.find(pointer)
        while i >= 0:
            if i % 8 == 0 and i + 16 <= len(b):
                v = struct.unpack_from("<q", b, i + 8)[0]
                if 0 <= v < 32 * WORDS:
                    values.add(v)
            i = b.find(pointer, i + 1)
        if len(values) == 1:
            out[name] = values.pop()
    return out


# ---------------------------------------------------------------- what a cast hit, and where


#: Seconds after a cast in which a unit it reaches first counts as its target, and an object it makes as its place.
PAIR_SECONDS = 3.0


def pair(times: list[int], hits: list[tuple], window: int) -> dict[int, tuple]:
    """
    For each cast tick of one hero's ability the first of `hits` ((tick, ...), in tick order) from it up to `window`
    ticks later and before the next cast: cast tick -> hit.
    """
    out = {}
    j = 0
    for k, t in enumerate(times):
        end = t + window if k + 1 >= len(times) else min(t + window, times[k + 1] - 1)
        while j < len(hits) and hits[j][0] < t:
            j += 1
        if j < len(hits) and hits[j][0] <= end:
            out[t] = hits[j]
    return out
