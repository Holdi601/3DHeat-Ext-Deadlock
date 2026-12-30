"""An animation graph's walk, on a small made-up graph: one state machine that asks for the action and its source."""

from itertools import count

from heat3d_ext_deadlock import animgraph

_ids = count()


def node(kind, inputs=(), **data):
    """A node and the nodes that feed it; `inputs` are (type, node or None)."""
    pins = [{"m_ID": f"p{next(_ids)}", "m_type": t} for t, _ in inputs]
    return {"_class": "CNmGraphDoc" + kind, "m_ID": f"n{next(_ids)}", "m_inputPins": pins, "fed": [n for _, n in inputs], **data}


def flow(*ends):
    """The graph under these nodes: every node below them, and who feeds whom."""
    nodes, wires, todo = [], [], list(ends)
    while todo:
        n = todo.pop()
        nodes.append(n)
        for pin, by in zip(n["m_inputPins"], n.pop("fed", [])):
            if by is not None:
                wires.append({"m_inputPinID": pin["m_ID"], "m_fromNodeID": by["m_ID"]})
                todo.append(by)
    return {"m_nodes": nodes, "m_connections": wires}


def clip(name, loop=False):
    return node("ClipNode", m_bAllowLooping=loop, m_pDefaultVariationData={"m_clip": name})


def is_(param, value):
    return node("IDComparisonNode", [("ID", node("IDControlParameterNode", m_name=param))], m_values=[value], m_comparison="Matches")


def both(a, b):
    return node("AndNode", [("Bool", a), ("Bool", b)])


def state(name, pose, mask=None):
    n = {"_class": "CNmGraphDocStateNode", "m_ID": name, "m_type": "BlendTreeState", "m_pChildGraph": flow(node("PoseResultNode", [("Pose", pose)]))}
    if mask:
        n["m_pSecondaryGraph"] = flow(node("StateLayerDataNode", [("BoneMask", node("BoneMaskNode", m_maskID=mask))]))
    return n


def way(a, b, condition):
    return {"_class": "CNmGraphDocTransitionConduitNode", "m_ID": f"{a}{b}", "m_startStateID": a, "m_endStateID": b,
            "m_pSecondaryGraph": flow(node("TransitionNode", [("Bool", condition)]))}


def graph(mask="upper"):
    over = lambda: node("StateCompletedConditionNode")  # noqa: E731
    nodes = [
        state("rest", clip("idle", True)), state("cast", clip("burst_cast"), mask), state("loop", clip("burst_loop", True), mask),
        state("off", clip("burst_release"), mask), state("back", clip("burst_end"), mask), state("on", clip("burst_state", True), mask),
        way("rest", "cast", both(is_("hero_action", "casting"), is_("hero_action_source", "burst"))),
        way("cast", "loop", is_("hero_action", "channeling")), way("loop", "off", is_("hero_action", "completed")),
        way("off", "on", is_("hero_state", "bursting")), way("on", "back", is_("hero_action_source", "weapon")), way("back", "rest", over()),
    ]
    machine = node("StateMachineNode", m_pChildGraph={"m_nodes": nodes, "m_entryStateID": "rest"})
    return animgraph.Graph({"m_pRootGraph": flow(node("PoseResultNode", [("Pose", machine)]))})


def player(**k):
    g = graph(**k)
    return animgraph.Player("hero", lambda name: g if name == "hero" else None)


ACTIONS = {"cast": "casting", "channel": "channeling", "done": "completed"}


def test_an_ability_through_its_phases():
    got = animgraph.ability_clips(player(), "burst", ACTIONS, ["bursting"])
    assert {k: v.clip for k, v in got.items()} == {
        "cast": "burst_cast", "channel": "burst_loop", "release": "burst_release", "active": "burst_state", "end": "burst_end"}
    assert got["cast"].mask == "upper" and got["channel"].loop and not got["release"].loop


def test_another_abilitys_action_plays_nothing():
    assert animgraph.ability_clips(player(), "smoke", ACTIONS) == {}


def test_a_layer_of_the_fingers_alone_is_no_clip():
    assert animgraph.ability_clips(player(mask="Fingers"), "burst", ACTIONS) == {}


def test_a_hero_without_a_graph():
    assert animgraph.ability_clips(animgraph.Player("none", lambda name: None), "burst", ACTIONS) == {}


def test_the_nearest_animation_of_a_blend():
    def number(v):
        return ("Float", node("ConstFloatNode", m_flValue=v))

    def plays(blend):
        g = animgraph.Graph({"m_pRootGraph": flow(node("PoseResultNode", [("Pose", blend)]))})
        return [p.clip for p in animgraph.Player("x", lambda name: g).step()]

    poses = [("Pose", clip("ahead", True)), ("Pose", clip("left", True)), ("Pose", clip("still", True))]
    plane = node("Blend2DNode", [number(90.0), number(5.0), *poses], m_blendSpace={"m_points": [[0.0, 100.0], [100.0, 0.0], [0.0, 0.0]]})
    assert plays(plane) == ["left"]
    line = node("Blend1DNode", [number(90.0), ("Pose", clip("slow", True)), ("Pose", clip("fast", True))])
    line["m_blendSpace"] = {"m_points": [{"m_flValue": v, "m_pinID": p["m_ID"]} for v, p in zip((0.0, 100.0), line["m_inputPins"][1:])]}
    assert plays(line) == ["fast"]


def test_an_unknown_condition_is_not_met():
    p = player()
    g = p.load("hero")
    assert p._value(g, g.root, node("SomethingNewNode")) is None


def test_which_graph_a_model_names():
    assert animgraph.graph_of('x = "animgraphs/animgraph2/hero/hero.vnmgraph+inferno.vnmgraph"') == "animgraphs/animgraph2/hero/hero.vnmgraph+inferno.vnmgraph"
    assert animgraph.graph_of("nothing") == ""


def test_the_bones_of_a_mask():
    text = """<!-- kv3 encoding:text:version{e21c7f3c-8a33-41c5-9977-a76d3a32aa0d} format:generic:version{7412167c-06e9-4698-aff2-e63eb59037e7} -->
{ m_boneMaskSetDefinitions = [ { m_ID = "upper" m_primaryWeightList = { m_boneIDs = [ "spine", "leg" ] m_weights = [ 1.0, 0.0 ] } } ] }"""
    assert animgraph.masks(text) == {"upper": {"spine"}}


def test_a_file_that_does_not_read_is_no_graph(tmp_path):
    assert animgraph.loader(tmp_path)("missing.vnmgraph") is None
