"""
Which animation the game plays for what a hero does, read from the game's own animation graphs (`*.vnmgraph`, written
out by Source2Viewer as the editor's document).

A graph is a tree of blends and state machines whose transitions ask for parameters. An ability sets three of them:
`hero_action_source` (`m_strAG2SourceName`), `hero_action` (its casting, channeling and completed action) and, while
its modifier is on the hero, `hero_state`. `Player` walks the graph as the game does, without posing anything: given
the parameters it says which clip files play and on which layer. `ability_clips` plays an ability through its phases
and names the clips that were not there before. A condition this reader does not know counts as not met, so a clip is
missed rather than made up.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import vmdl

#: Standing still with the weapon in hand and doing nothing.
REST = {"hero_action": "", "hero_action_source": "weapon", "hero_state": "", "base_state": "", "base_action": "",
        "movement_type": "", "environment": "ground", "hero_action_is_instant": False, "hero_action_is_alt_cast": False,
        "time_scale": 1.0, "fl_TimeScale": 1.0}
#: How often a phase may pass on to a next state by itself.
STEPS = 6
#: Layers that only add to what is there (an aim, a lean, a flinch).
ADDS = ("Additive",)


@dataclass(frozen=True)
class Playing:
    clip: str
    loop: bool
    mask: str = ""  # the part of the body its layer moves, "" for all of it


class Graph:
    """One document: its nodes with their inputs found."""

    def __init__(self, doc: dict):
        self.root = doc.get("m_pRootGraph") or {}
        self.of: dict[int, tuple[dict, dict]] = {}

    def wires(self, flow: dict) -> tuple[dict, dict]:
        """The flow's nodes by id, and input pin -> the node it is fed by."""
        got = self.of.get(id(flow))
        if got is None:
            nodes = {n["m_ID"]: n for n in flow.get("m_nodes") or []}
            got = nodes, {c["m_inputPinID"]: nodes[c["m_fromNodeID"]] for c in flow.get("m_connections") or []
                          if c.get("m_fromNodeID") in nodes}
            self.of[id(flow)] = got
        return got


def _kind(node: dict) -> str:
    return node.get("_class", "").removeprefix("CNmGraphDoc")


class Player:
    """One hero's graph being played. `load` gives a graph by its file name, None where there is none."""

    def __init__(self, root: str, load: Callable[[str], Graph | None]):
        self.root, self.load = root, load
        self.params: dict = dict(REST)
        self.current: dict[tuple, str] = {}
        self.ends: dict[tuple, bool] = {}
        self.done = False

    def step(self, done: bool = False) -> list[Playing]:
        """The clips that play now, the lowest layer first. `done`: what plays once has come to its end."""
        self.done = done
        self.seen: set[tuple] = set()
        out = self._document(self.root, (), "", False)
        for key in [k for k in self.current if k not in self.seen]:  # left: begins anew when it is next entered
            del self.current[key]
        return list(dict.fromkeys(out))

    def _document(self, name: str, at: tuple, mask: str, adds: bool) -> list[Playing]:
        g = self.load(name) if name and len(at) < 60 else None
        return self._flow(g, g.root, at + (name,), mask, adds) if g else []

    def _flow(self, g: Graph, flow: dict, at: tuple, mask: str, adds: bool) -> list[Playing]:
        end = next((n for n in flow.get("m_nodes") or [] if _kind(n) == "PoseResultNode"), None)
        return self._poses(g, flow, end, at, mask, adds) if end else []

    def _poses(self, g, flow, node, at, mask, adds, kinds=("Pose", "Special")) -> list[Playing]:
        out = []
        for pin in node.get("m_inputPins") or []:
            if pin.get("m_type") in kinds:
                out += self._pin(g, flow, pin, at, mask, adds)
        return out

    def _pin(self, g, flow, pin, at, mask, adds) -> list[Playing]:
        node = g.wires(flow)[1].get(pin["m_ID"])
        return self._pose(g, flow, node, at, mask, adds) if node else []

    def _pose(self, g: Graph, flow: dict, node: dict, at: tuple, mask: str, adds: bool) -> list[Playing]:
        kind = _kind(node)
        at = at + (node["m_ID"],)
        data = node.get("m_pDefaultVariationData") or {}
        pins = [p for p in node.get("m_inputPins") or [] if p.get("m_type") == "Pose"]
        if kind in ("ClipNode", "TimeControlledClipNode"):
            clip = data.get("m_clip") or ""
            return [Playing(clip, bool(node.get("m_bAllowLooping")), mask)] if clip and not adds else []
        if kind == "AnimationPoseNode":
            return []  # one frame held: no animation
        if kind == "StateMachineNode":
            return self._machine(g, node.get("m_pChildGraph") or {}, at, mask, adds)
        if kind == "ReferencedGraphNode":
            return self._document(data.get("m_variation") or "", at, mask, adds)
        if kind == "StateMachineLayerNode" or kind == "LocalLayerNode":
            return self._poses(g, flow, node, at, mask, adds or node.get("m_blendMode") in ADDS)
        if kind in ("Blend1DNode", "Blend2DNode"):
            points = (node.get("m_blendSpace") or {}).get("m_points") or []
            if kind == "Blend1DNode":  # each point names its pin; in two dimensions they come in the pins' order
                x = self._input(g, flow, node, 0) or 0.0
                near = min(points, key=lambda p: abs((p.get("m_flValue") or 0.0) - x), default={}).get("m_pinID")
                pin = next((p for p in pins if p["m_ID"] == near), pins[0] if pins else None)
            else:
                x, y = (self._input(g, flow, node, i) or 0.0 for i in (0, 1))
                pin = min(zip(points, pins), key=lambda p: (p[0][0] - x) ** 2 + (p[0][1] - y) ** 2, default=(None, None))[1]
            return self._pin(g, flow, pin, at, mask, adds) if pin else []
        if kind.endswith("SelectorNode"):
            chosen = 0
            second = node.get("m_pSecondaryGraph") or {}
            tests = next((n for n in second.get("m_nodes") or [] if _kind(n) == "SelectorConditionNode"), None)
            for i in range(len(tests.get("m_inputPins") or [])) if tests else ():
                if self._input(g, second, tests, i):
                    chosen = i
                    break
            return self._pin(g, flow, pins[chosen], at, mask, adds) if chosen < len(pins) else []
        return self._poses(g, flow, node, at, mask, adds)

    # State machines -----------------------------------------------------------------------------------------------

    def _machine(self, g: Graph, machine: dict, at: tuple, mask: str, adds: bool) -> list[Playing]:
        states = {n["m_ID"]: n for n in machine.get("m_nodes") or [] if _kind(n) == "StateNode"}
        self.seen.add(at)
        was = self.current.get(at)
        now = self._next(g, machine, states, was, self.ends.get(at, False)) if was in states else self._entry(g, machine, states)
        if now is None:
            return []
        self.current[at] = now
        if now != was:  # what is inside begins anew
            for key in [k for k in self.current if len(k) > len(at) and k[:len(at)] == at]:
                del self.current[key]
        state = states[now]
        if state.get("m_type") == "OffState":
            self.ends[at] = False
            return []
        got = self._flow(g, state.get("m_pChildGraph") or {}, at + (now,), self._mask(g, state) or mask, adds)
        self.ends[at] = any(not p.loop for p in got)
        return got

    def _entry(self, g, machine, states) -> str | None:
        for n in machine.get("m_nodes") or []:
            if _kind(n) == "EntryStateOverrideConduitNode":
                flow = n.get("m_pSecondaryGraph") or {}
                for t in flow.get("m_nodes") or []:
                    if _kind(t) == "EntryStateOverrideConditionsNode":
                        for i, state in enumerate(t.get("m_pinToStateMapping") or []):
                            if state in states and self._input(g, flow, t, i):
                                return state
        entry = machine.get("m_entryStateID")
        return entry if entry in states else next(iter(states), None)

    def _next(self, g, machine, states, now: str, ends: bool) -> str:
        """The state after `now`: a transition of its own whose condition is met, else a global one, else itself."""
        self.over = self.done and ends
        for n in machine.get("m_nodes") or []:
            if _kind(n) == "TransitionConduitNode" and n.get("m_startStateID") == now and n.get("m_endStateID") in states:
                flow = n.get("m_pSecondaryGraph") or {}
                if any(_kind(t) == "TransitionNode" and self._input(g, flow, t, 0) for t in flow.get("m_nodes") or []):
                    return n["m_endStateID"]
        for n in machine.get("m_nodes") or []:
            if _kind(n) == "GlobalTransitionConduitNode":
                flow = n.get("m_pSecondaryGraph") or {}
                for t in flow.get("m_nodes") or []:
                    if _kind(t) == "GlobalTransitionNode" and t.get("m_stateID") in states and self._input(g, flow, t, 0):
                        return t["m_stateID"]
        return now

    def _mask(self, g, state) -> str:
        """The part of the body a state's layer moves: the name of its bone mask."""
        flow = state.get("m_pSecondaryGraph") or {}
        data = next((n for n in flow.get("m_nodes") or [] if _kind(n) == "StateLayerDataNode"), None)
        todo = [p for p in (data or {}).get("m_inputPins") or [] if p.get("m_type") == "BoneMask"]
        seen = 0
        while todo and seen < 40:
            seen += 1
            node = g.wires(flow)[1].get(todo.pop(0)["m_ID"])
            if node is None:
                continue
            if _kind(node) == "BoneMaskNode" and node.get("m_maskID"):
                return node["m_maskID"]
            todo += [p for p in node.get("m_inputPins") or [] if p.get("m_type") == "BoneMask"]
        return ""

    # Values -------------------------------------------------------------------------------------------------------

    def _input(self, g, flow, node, i: int):
        pins = node.get("m_inputPins") or []
        fed = g.wires(flow)[1].get(pins[i]["m_ID"]) if i < len(pins) else None
        return self._value(g, flow, fed) if fed else None

    def _value(self, g: Graph, flow: dict, node: dict):
        kind = _kind(node)
        n = len(node.get("m_inputPins") or [])
        if "ControlParameterNode" in kind:
            return self.params.get(node.get("m_name"))
        if kind.endswith("ParameterReferenceNode"):
            name = node.get("m_parameterName")
            return self._virtual(g, name) if name not in self.params else self.params[name]
        if kind == "AndNode":
            fed = [i for i in range(n) if g.wires(flow)[1].get(node["m_inputPins"][i]["m_ID"])]
            return bool(fed) and all(self._input(g, flow, node, i) for i in fed)
        if kind == "OrNode":
            return any(self._input(g, flow, node, i) for i in range(n))
        if kind == "NotNode":
            return not self._input(g, flow, node, 0)
        if kind == "IDComparisonNode":
            fed = self._input(g, flow, node, 0)
            same = (fed or "") in (node.get("m_values") or [])
            return same if node.get("m_comparison") != "DoesntMatch" else not same
        if kind == "FloatComparisonNode":
            a, b = self._input(g, flow, node, 0) or 0.0, self._input(g, flow, node, 1)
            b = node.get("m_flComparisonValue") or 0.0 if b is None else b
            how = str(node.get("m_comparison"))
            near = abs(a - b) <= (node.get("m_flEpsilon") or 0.0)
            return near if "Near" in how or how == "Equal" else (a > b or "Equal" in how and a == b) if "Greater" in how else (
                a < b or "Equal" in how and a == b)
        if kind in ("StateCompletedConditionNode", "TimeConditionNode"):
            return self.over
        if kind == "BoolResultNode":
            return self._input(g, flow, node, 0)
        if kind in ("ConstFloatNode", "ConstBoolNode", "ConstIDNode"):
            return node.get("m_flValue", node.get("m_bValue", node.get("m_value")))
        if kind == "IDSwitchNode" or kind == "FloatSwitchNode":
            yes = bool(self._input(g, flow, node, 0))
            v = self._input(g, flow, node, 1 if yes else 2)
            return v if v is not None else node.get(("m_flTrueValue", "m_trueValue")[kind == "IDSwitchNode"] if yes else (
                "m_flFalseValue", "m_falseValue")[kind == "IDSwitchNode"])
        return None

    def _virtual(self, g: Graph, name: str | None):
        """A value a graph works out for itself under a name."""
        node = next((n for n in g.root.get("m_nodes") or [] if "VirtualParameterNode" in _kind(n) and n.get("m_name") == name), None)
        flow = (node or {}).get("m_pChildGraph") or {}
        end = next((n for n in flow.get("m_nodes") or [] if _kind(n).endswith("ResultNode")), None)
        return self._input(g, flow, end, 0) if end else None


#: Layers that move the weapon or the fingers alone: no movement of the hero.
SMALL = re.compile(r"weapon|hand|finger|face|^zero$", re.I)


def _phase(player: Player, had: set[str], ends: bool, **params) -> list[Playing]:
    """What one sees under these parameters, each clip once in the order it comes, of those not in `had`. `ends`:
    clips that play once come to their end meanwhile, and the graph passes on."""
    player.params = {**player.params, **params}
    out: list[Playing] = []
    for i in range(STEPS):
        new = [p for p in player.step(done=ends and i > 1) if p.clip not in had and not SMALL.search(p.mask)]
        if new and (not out or new[-1] != out[-1]):  # the highest layer is what one sees
            out.append(new[-1])
    return out


def ability_clips(player: Player, source: str, actions: dict[str, str], states: list[str] = ()) -> dict[str, Playing]:
    """An ability's clips by phase, as the graph plays them: `cast` (its casting action begins), `channel` (what goes
    on while it channels), `release` (it goes off), `active` (what goes on while its modifier, one of `states`, is on
    the hero), `end` (after it, back to the weapon). A phase the graph plays nothing new for is left out."""
    def settle() -> None:
        player.params, player.current, player.ends = dict(REST), {}, {}
        for _ in range(STEPS):
            player.step()

    settle()
    rest = {p.clip for p in player.step()}
    out: dict[str, Playing] = {}
    now: set[str] = set()

    def run(name: str, last: bool, had: set[str], ends: bool = True, **params) -> None:
        nonlocal now
        got = _phase(player, rest | had, ends, **params)
        once = got if name in ("cast", "channel") else [p for p in got if not p.loop]  # a loop there is only a stance
        if once:
            out[name] = once[-1 if last else 0]
        if got:
            now = {p.clip for p in got}
            if name == "release" and got[-1].loop and got[-1] != got[0]:
                out["active"] = got[-1]  # what the release passes into

    def kept():
        return dict(player.params), dict(player.current), dict(player.ends)

    before = [kept()]  # where a modifier may set in: at rest, after the cast, after all of it
    if actions.get("cast"):
        run("cast", False, set(), False, hero_action=actions["cast"], hero_action_source=source)
        before.append(kept())
    if actions.get("channel"):
        run("channel", True, set(), hero_action=actions["channel"], hero_action_source=source)
        if out.get("channel") == out.get("cast") and "cast" in out and not out["cast"].loop:
            del out["channel"]  # the graph has no loop for it: the casting is all there is
    if actions.get("done"):
        run("release", False, now, hero_action=actions["done"], hero_action_source=source)
    if states:
        before.append(kept())
        seen = {p.clip for p in out.values()}
        found = []
        for state in states:
            for start in reversed(before):
                player.params, player.current, player.ends = map(dict, start)
                got = _phase(player, rest | seen, True, hero_action="", hero_state=state)
                if got:
                    found.append((got[-1], kept()))
                    break
        if found and "active" not in out:  # of several, one that goes on
            clip, left = next((x for x in found if x[0].loop), found[0])
            out["active"] = clip
            now = {clip.clip}
            player.params, player.current, player.ends = left
    if out:
        run("end", False, now | {p.clip for p in out.values()}, hero_action="", hero_state="", hero_action_source="weapon")
    return out


def under(player: Player, **params) -> list[Playing]:
    """What one sees, in the order it comes, when a hero at rest gets these parameters (a knockdown)."""
    player.params, player.current, player.ends = dict(REST), {}, {}
    for _ in range(STEPS):
        player.step()
    return _phase(player, {p.clip for p in player.step()}, True, **params)


REFERENCE = re.compile(r'"(animgraphs/[^"]+/hero\.vnmgraph(?:\+[^"]+)?)"')


def graph_of(model_text: str) -> str:
    """The graph a decompiled model (`.vmdl`) names as its own; "" for none."""
    m = REFERENCE.search(model_text)
    return m.group(1) if m else ""


def masks(skeleton: str) -> dict[str, set[str]]:
    """The parts of the body a hero's skeleton (`.vnmskel`) names, for a layer to move: the bones of each."""
    out = {}
    for m in (vmdl.parse_kv3(skeleton) or {}).get("m_boneMaskSetDefinitions") or []:
        listed = m.get("m_primaryWeightList") or {}
        out[m.get("m_ID", "")] = {b for b, w in zip(listed.get("m_boneIDs") or [], listed.get("m_weights") or []) if w >= 0.5}
    return out


def loader(folder: Path) -> Callable[[str], Graph | None]:
    """Graphs by their file name, read from Source2Viewer's output in `folder`; each read once."""
    have: dict[str, Graph | None] = {}

    def load(name: str) -> Graph | None:
        if name not in have:
            f = folder / name
            try:
                have[name] = Graph(vmdl.parse_kv3(f.read_text("utf-8", "replace")) or {}) if f.is_file() else None
            except (ValueError, IndexError, KeyError):  # a file that does not read: as if it were not there
                have[name] = None
        return have[name]

    return load
