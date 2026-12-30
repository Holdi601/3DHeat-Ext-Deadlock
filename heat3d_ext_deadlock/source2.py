"""
Deadlock demos through gem's Source 2 reader.

gem (github.com/whanyu1212/gem-dota, MIT, pure Python) reads Dota 2 replays;
the container, the string tables, the send tables and the entity stream are
Source 2's own and the same in Deadlock. Six things differ, and are set right
here before a parse (`apply`, once; nothing outside this tool is changed):

- The build. gem takes the build from the server's game folder
  (`dota_v<build>`) and applies Dota's patches for old builds when it finds
  none. Deadlock's folder is `citadel_v<build>`: no Dota patch applies to it.
- Types gem does not list. Its fallback is a 32-bit varint; Deadlock sends a
  64-bit one for its own types (item ids, packed upgrade states, build ids),
  as the other Source 2 readers (haste, demoparser) read them.
- Hero ids (`HeroID_t`): unsigned in Deadlock (signed, zigzag, in Dota),
  so Abrams (6) would read as 3.
- Ability slots (`EAbilitySlots_t`): signed (zigzag, -1 for none); read
  unsigned, the third ability (slot 2) would be slot 4.
- A lone `char`: a number (a varint), not the start of a string, when it is
  not an array (`char[N]` stays text).
- Lists of vectors, transforms or floats (`CNetworkUtlVectorBase< Vector >`):
  each element is read as the field says (its bit count and encoder), not as
  a number.

`DeadlockParser` is gem's `ReplayParser` with Deadlock's own messages (ids 300
and up: user messages, entity messages, game events) handed to callbacks
instead of to gem's Dota handlers, which would read them as Dota's.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

#: Message ids from here up are the game's own (Deadlock's), not the engine's.
GAME_MESSAGES = 300
#: An entity handle's index part (the rest is the serial).
HANDLE_INDEX = 0x3FFF
NO_HANDLE = 0xFFFFFF
#: A build past every Dota patch gem knows, so none applies.
NO_PATCH_BUILD = 1_000_000

_applied = False


def apply() -> None:
    """Sets gem's field decoding right for Deadlock (see the module's note). Safe to call again."""
    global _applied
    if _applied:
        return
    from gem.schema.field_decoder import scalar_codecs as sc
    from gem.schema.field_decoder import type_resolver as tr
    from gem.schema.sendtable import models as m

    tr.default_decoder = sc.unsigned64_decoder
    tr._FIELD_TYPE_DECODERS["HeroID_t"] = sc.unsigned_decoder
    tr._FIELD_TYPE_DECODERS["EAbilitySlots_t"] = sc.signed_decoder
    tr._FIELD_TYPE_DECODERS.pop("GameTime_t", None)
    tr._FIELD_TYPE_FACTORIES["GameTime_t"] = tr._float_factory
    original = m.Field.set_model

    def set_model(self: Any, model: int) -> None:
        original(self, model)
        if model == m.FIELD_MODEL_VARIABLE_ARRAY and self.field_type.generic_type is not None:
            base = self.field_type.generic_type.base_type
            if base in tr._FIELD_TYPE_FACTORIES:
                element = copy.copy(self)
                element.field_type = self.field_type.generic_type
                self.child_decoder = tr._FIELD_TYPE_FACTORIES[base](element)
        elif (model == m.FIELD_MODEL_SIMPLE and self.field_type.base_type == "char" and not self.field_type.count
              and "[" not in (self.var_type or "")):
            self.decoder = sc.unsigned64_decoder

    m.Field.set_model = set_model
    _applied = True


def handle_index(handle: int | None) -> int | None:
    """An entity handle's entity index; None for no entity."""
    if handle is None or handle < 0 or handle == NO_HANDLE or handle == 0xFFFFFFFF:
        return None
    return int(handle) & HANDLE_INDEX


def build_of(game_dir: str) -> int:
    """The build in a Deadlock server's game folder (`.../citadel_v6895/citadel`), 0 when none is."""
    import re

    m = re.search(r"citadel_v(\d+)", game_dir or "")
    return int(m.group(1)) if m else 0


def parser_class() -> type:
    """gem's ReplayParser made to read Deadlock (`apply` is called)."""
    apply()
    from gem.parser import ReplayParser

    class DeadlockParser(ReplayParser):  # type: ignore[misc, valid-type]
        def __init__(self, source: Any) -> None:
            super().__init__(source)
            self.deadlock_build = 0
            self.game_messages: list[Callable[[int, int, bytes], None]] = []

        def _on_server_info(self, msg: Any) -> None:
            super()._on_server_info(msg)
            self.deadlock_build = build_of(getattr(msg, "game_dir", ""))
            self.game_build = NO_PATCH_BUILD

        def _dispatch_inner(self, type_id: int, payload: bytes) -> None:
            if type_id >= GAME_MESSAGES:
                for cb in self.game_messages:
                    cb(self.tick, type_id, payload)
                return
            super()._dispatch_inner(type_id, payload)

    return DeadlockParser
