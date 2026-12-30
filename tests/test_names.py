"""Every name a function reads exists: reading a whole demo runs on no test, a name lost in a merge must show here."""

import builtins
import dis
import types

import pytest

from heat3d_ext_deadlock import casts, effects, keep, replay


def _codes(code: types.CodeType):
    yield code
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            yield from _codes(c)


@pytest.mark.parametrize("module", [casts, effects, keep, replay], ids=lambda m: m.__name__)
def test_no_undefined_names(module):
    with open(module.__file__, encoding="utf-8") as f:
        code = compile(f.read(), module.__file__, "exec")
    known = set(vars(module)) | set(vars(builtins))
    missing = {f"{c.co_name}: {i.argval}" for c in _codes(code) for i in dis.get_instructions(c)
               if i.opname == "LOAD_GLOBAL" and i.argval not in known}
    assert not missing
