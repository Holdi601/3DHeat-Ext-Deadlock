"""
Deadlock's own network messages as protobuf classes, built at run time from
the field table in `citadel_schema.py` (no generated code, no protoc): a
message's id -> its name and class, for the user messages (`k_EUserMsg_*`),
entity messages and game events (`GE_*`) Deadlock adds to Source 2's.
"""

from __future__ import annotations

from typing import Any

from .citadel_schema import IDS, MESSAGES

PACKAGE = "heat3d_deadlock"
_TYPES = {
    "double": 1, "float": 2, "int64": 3, "uint64": 4, "int32": 5, "fixed64": 6, "fixed32": 7, "bool": 8,
    "string": 9, "bytes": 12, "uint32": 13, "sfixed32": 15, "sfixed64": 16, "sint32": 17, "sint64": 18,
    "enum": 5,  # an enum is read as the int32 it is sent as
}  # fmt: skip
_LABELS = {"optional": 1, "required": 1, "repeated": 3}
_MESSAGE = 11


def _flat(name: str) -> str:
    """A nested message's name in the built file: `Outer.Inner` -> `Outer_Inner`."""
    return name.replace(".", "_")


class Catalog:
    """Message classes by full name, and message ids -> (Valve's id name, class name)."""

    def __init__(self) -> None:
        from google.protobuf import descriptor_pb2, descriptor_pool

        try:
            from google.protobuf.message_factory import GetMessageClass
        except ImportError:  # protobuf before 4.21
            from google.protobuf import message_factory

            factory = message_factory.MessageFactory()
            GetMessageClass = factory.GetPrototype  # noqa: N806

        fd = descriptor_pb2.FileDescriptorProto(name=f"{PACKAGE}.proto", package=PACKAGE, syntax="proto2")
        for full, fields in MESSAGES.items():
            m = fd.message_type.add(name=_flat(full))
            for number, name, kind, label in fields:
                f = m.field.add(name=name, number=number, label=_LABELS.get(label, 1))
                if kind.startswith("."):
                    f.type = _MESSAGE
                    f.type_name = f".{PACKAGE}.{_flat(kind[1:])}"
                else:
                    f.type = _TYPES.get(kind, 12)
        pool = descriptor_pool.DescriptorPool()
        pool.Add(fd)
        self.classes: dict[str, Any] = {
            full: GetMessageClass(pool.FindMessageTypeByName(f"{PACKAGE}.{_flat(full)}")) for full in MESSAGES
        }
        #: id -> (Valve's name of the id, the message's full name or "").
        self.ids: dict[int, tuple[str, str]] = {}
        for enum, values in IDS.items():
            for id_name, number in values.items():
                self.ids[number] = (id_name, self._message_of(id_name))

    def _message_of(self, id_name: str) -> str:
        """`k_EUserMsg_HeroKilled` -> `CCitadelUserMsg_HeroKilled` (or `CCitadelUserMessage_...`), `GE_FireBullets` -> `CMsgFireBullets`."""
        for prefix, candidates in (
            ("k_EUserMsg_", ("CCitadelUserMsg_", "CCitadelUserMessage_")),
            ("k_EEntityMsg_", ("CCitadelEntityMsg_",)),
            ("GE_", ("CMsg",)),
        ):
            if id_name.startswith(prefix):
                rest = id_name[len(prefix):]
                for c in candidates:
                    if c + rest in self.classes:
                        return c + rest
        return ""

    def name(self, number: int) -> str:
        return self.ids.get(number, ("", ""))[0]

    def decode(self, number: int, payload: bytes) -> Any | None:
        """The message of an id read from its bytes; None for an id without a known class."""
        _, cls_name = self.ids.get(number, ("", ""))
        cls = self.classes.get(cls_name)
        if cls is None:
            return None
        m = cls()
        m.ParseFromString(payload)
        return m


_CATALOG: Catalog | None = None


def catalog() -> Catalog:
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = Catalog()
    return _CATALOG
