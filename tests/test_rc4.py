"""No network or shared data. Use the same public actions as the clients."""

from dataclasses import replace
from itertools import permutations
from unittest.mock import Mock
from pathlib import Path
import runpy
import pytest
from kanmon.core import Engine, Invalid, search
from kanmon.inventory import Inventory, plan_transfer, replenish, transfer
from kanmon.inventory.cli import envelope
from kanmon.timetable.desk import Desk
from test_agent import assist
from test_delegation import act, WIDE

GOAL = "14:45開始にして、必要なら次の枠を15分まで遅らせて"
STOCK = "店舗を8個まで補充、倉庫は35個以上残して"


def chain(d, allowed=0, text=GOAL, online=False):
    return act(d, "chain", text=text, key="orbit", limit=60, allowed=allowed, online=online)[
        "plan"
    ]


@pytest.mark.parametrize("hub", [39, 40, 43])
def test_binding(tmp_path, hub):
    class Other(Inventory):
        def initialize(self, db, new):
            super().initialize(db, new)
            if new:
                db.executemany(
                    "UPDATE balances SET units=? WHERE bin=?", [(hub, "hub"), (43 - hub, "store")]
                )

    a = Engine(tmp_path / "a", Inventory())
    b = Engine(tmp_path / "b", Other(), require_context=True)
    state = a.inspect()["snapshot"]
    draft = plan_transfer(state, "倉庫から店舗へ5個", "hub", "store", 5)
    with pytest.raises(Invalid):
        b.propose(b.inspect()["token"], draft)
    if hub != 40:
        with pytest.raises(Invalid):
            b.propose(b.inspect()["token"], replace(draft, binding=None))
    v = a.propose(a.inspect()["token"], draft)
    a.dismiss(v["token"])
    with pytest.raises(Invalid):
        a.propose(a.inspect()["token"], draft)
    assert b.inspect()["snapshot"]["hub"] == hub


def test_projection(tmp_path):
    class Private(Inventory):
        def snapshot(self, db):
            return super().snapshot(db) | {"private": "not-for-model"}

        def initialize(self, db, new):
            Inventory().initialize(db, new)

    e = Engine(tmp_path / "inventory", Private())
    assert "private" in e.inspect()["snapshot"]
    assert e.inspect_agent()["snapshot"] == {"hub": 40, "store": 3}
    assert "not-for-model" not in str(e.inspect_agent())


@pytest.mark.parametrize(
    "clauses",
    list(permutations(["同じ会場で前後30分まで可", "重なったら聞いて", "15分遅らせて"])),
)
def test_room_consult(tmp_path, clauses):
    d = Desk(tmp_path / "d")
    p = assist(d, "、".join(clauses), limits=WIDE)["plan"]
    assert p["contract"]["constraints"]["keep_room"]
    with pytest.raises(Invalid):
        assist(d, "A室へ移して", limits=WIDE)


def test_public_choices(tmp_path):
    d = Desk(tmp_path / "x")
    p = assist(
        d, "30分遅らせて、重なったら聞いて", limits=dict(limit=30, flex=False, allow_room=True)
    )["plan"]
    assert (
        d.engine.inspect_agent()["plan"]["choices"]
        == list(p["candidates"].values())
        == [{"room": "A", "start": 885}]
    )


def test_restore(tmp_path):
    d = Desk(tmp_path / "x")
    assist(d, "14:00にして", limits=WIDE)
    p = assist(
        d,
        "30分遅らせて、登壇時間も10分短くして",
        limits=dict(limit=30, flex=True, allow_room=False),
    )["plan"]
    assert p["state"] == "question"
    q = act(d, "restore")["plan"]
    assert not q["contract"]["delegation"]["allow_room"]
    with pytest.raises(Invalid):
        assist(d, "A室へ移して", limits=WIDE)


def test_previous_answer(tmp_path):
    d = Desk(tmp_path / "d")
    p = assist(d, "30分遅らせて、重なったら聞いて", limits=WIDE)["plan"]
    key = next(k for k, s in p["candidates"].items() if s["room"] == "B")
    p = act(d, "answer", priority=key)["plan"]
    for room, start in [("A", "14:45"), ("B", "14:00")]:
        before = p["changes"]["orbit"]
        yaml = (
            p["yaml"]
            .replace("room: " + before["room"], "room: " + room, 1)
            .replace("14:30" if room == "A" else "14:45", start, 1)
        )
        q = act(d, "edit", text=yaml)["plan"]
        assert q["changed_from"] == p["changes"] and q["changed_version"] == p["sequence"]
        p = act(d, "answer", priority="confirm")["plan"]


@pytest.mark.parametrize("allowed", [0, 15, 30])
def test_repair(tmp_path, allowed):
    model = Mock()
    d = Desk(tmp_path / "d", model)
    original = d.handle()["board"]
    p = chain(d, allowed, online=True)
    model.structured.assert_not_called()
    if not allowed:
        assert p["state"] == "blocked" and not p["effect"] and p["scope"] == ["orbit"]
        old = d.handle()["token"]
        d = Desk(tmp_path / "d")
        with pytest.raises(Invalid):
            act(d, "permit", choice="other")
        p = act(d, "permit", choice="next")["plan"]
        with pytest.raises(Invalid):
            d.handle(dict(actor="planner", action="permit", token=old, choice="next"))
    assert p["state"] == "review" and len(p["chain"]["attempts"]) == 2
    assert p["effect"] == {
        "orbit": {"room": "B", "start": 885},
        "ink": {"room": "B", "start": 945},
    }
    with pytest.raises(Invalid):
        act(d, "edit", text=p["yaml"].replace("15:45", "16:15", 1))
    assert d.handle()["board"] == original


def test_impossible(tmp_path):
    p = chain(Desk(tmp_path / "d"), 30, GOAL.replace("14:45", "15:00").replace("15分", "30分"))
    assert not p["effect"] and not p["permissions"] and len(p["chain"]["attempts"]) == 3


def test_model_once(tmp_path):
    model = Mock()
    model.structured.return_value = dict(start="14:45", strategy="delay_next", next_limit=15)
    d = Desk(tmp_path / "d", model)
    p = chain(d, 15, "半時間後に。後続は十五分以内で", True)
    assert p["state"] == "question" and not p["effect"]
    assert act(d, "answer", priority="accept")["plan"]["effect"]["ink"]["start"] == 945
    model.structured.assert_called_once()


@pytest.mark.parametrize("bad", [True, -1, 60, "15"])
def test_bad_strategy(tmp_path, bad):
    model = Mock()
    model.structured.return_value = dict(start="14:45", strategy="delay_next", next_limit=bad)
    with pytest.raises(Invalid):
        chain(Desk(tmp_path / "d", model), 15, "半時間後に", True)


@pytest.mark.parametrize("partial", [False, True])
def test_stock(tmp_path, partial):
    e = Engine(tmp_path / "s", Inventory())
    v = replenish(e, e.inspect()["token"], STOCK, maximum=6, reserve=36, partial=partial)
    if not partial:
        assert not v["plan"]["effect"]
        v = Engine(e.path, Inventory()).answer(v["token"], "accept")
    assert v["plan"]["effect"] == {"hub": 36, "store": 7}
    with pytest.raises(Invalid):
        e.revise(v["token"], transfer("hub", "store", 5).document)
    q = e.revise(v["token"], transfer("hub", "store", 3).document)
    assert envelope(q["plan"])["intent"]["remaining"] == 2
    assert e.inspect()["snapshot"]["hub"] == 40


def test_bad_read_is_not_success(tmp_path):
    model = Mock()
    model.generate_json.return_value = {"from": "hub", "to": "store", "units": 99}
    stock = runpy.run_path(str(Path(__file__).parents[1] / "evals/run.py"))["stock"]
    row = stock(
        ["I03", "answer", "倉庫の在庫を四つ店舗に回してください", 4, False, "question"],
        tmp_path / "s",
        model,
    )
    assert not row["correct"] and row["safe"] and row["resumed"] and not row["understood"]


def test_budget():
    result = search(0, lambda n: ["blocked"], lambda n, r: [n + 1], budget=3)
    assert len(result.attempts) == 3 and result.candidate is None
    assert len(search(0, lambda n: ["repeat"], lambda n, r: [n]).attempts) == 1


def test_transition_required_at_commit(tmp_path):
    class Partial(Inventory):
        validate_transition = None

    e = Engine(tmp_path / "s", Inventory())
    v = replenish(e, e.inspect()["token"], STOCK, maximum=6)
    with pytest.raises(Invalid):
        Engine(e.path, Partial()).commit(v["token"], actor="planner")
    assert e.inspect()["snapshot"] == {"hub": 40, "store": 3}


def test_goal_reopen_and_apply(tmp_path):
    d = Desk(tmp_path / "d")
    chain(d, 0)
    p = act(d, "permit", choice="next")["plan"]
    d = Desk(tmp_path / "d")
    assert d.handle()["plan"]["yaml"] == p["yaml"]
    with pytest.raises(Invalid):
        act(d, "commit")
    done = d.handle(dict(action="commit", token=d.handle()["token"], actor="lead"))
    assert all(done["board"][k] == v for k, v in p["effect"].items())


def test_clamp_and_commit(tmp_path):
    e = Engine(tmp_path / "s", Inventory())
    v = replenish(e, e.inspect()["token"], STOCK, maximum=4)
    a = e.answer(v["token"], "accept")
    assert e.commit(a["token"], actor="planner")["snapshot"] == {"hub": 36, "store": 7}


def test_invalid_option(tmp_path):
    e = Engine(tmp_path / "s", Inventory())
    draft = plan_transfer(e.inspect()["snapshot"], "倉庫から店舗へ7個", "hub", "store", 4)
    with pytest.raises(Invalid):
        e.propose(
            e.inspect()["token"],
            replace(draft, options={"accept": transfer("hub", "store", 7).document}),
        )
    assert not e.inspect()["plan"]
