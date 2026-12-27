from itertools import repeat
from pathlib import Path
from unittest.mock import Mock
import runpy
import pytest
from kanmon.core import Engine, Invalid, Draft, search
from kanmon.inventory import Inventory, replan, replenish, retarget, transfer
from kanmon.timetable.desk import Desk
from test_agent import assist
from test_delegation import act, WIDE

ROOT = Path(__file__).parents[1]
Support = runpy.run_path(str(ROOT / "examples/support.py"))["Support"]
SCHEDULE = "15:00開始にして、必要なら後続2枠を順に30分、15分まで遅らせて"
STOCK = "店舗を8個まで補充、倉庫は35個以上残して"


@pytest.mark.parametrize("verb", ["にして", "に移動して", "開始に移動して"])
def test_room(tmp_path, verb):
    path = tmp_path / "d"
    p = assist(Desk(path), "14:30" + verb + "、同じ会場で前後30分まで可", limits=WIDE)["plan"]
    d = Desk(path)
    with pytest.raises(Invalid):
        act(d, "edit", text=p["yaml"].replace("room: B", "room: A", 1))
    with pytest.raises(Invalid):
        assist(d, "A室へ移して")
    assert (
        assist(d, "A室へ移して", renew=True, limits=WIDE)["plan"]["effect"]["orbit"]["room"]
        == "A"
    )


def test_old_document(tmp_path):
    d = Desk(tmp_path / "d")
    p = assist(d, "30分遅らせて、時刻優先で別室も可", limits=WIDE)["plan"]
    assert "30分遅らせて" in p["yaml"]
    act(d, "edit", text=p["yaml"].replace("room: A", "room: B", 1).replace("14:45", "14:30", 1))
    with pytest.raises(Invalid):
        act(d, "edit", text=p["yaml"])


def chain(d, **kw):
    return act(d, "chain", key="orbit", text=SCHEDULE, limit=45, allowed=30, online=True, **kw)[
        "plan"
    ]


def test_missing_permission(tmp_path):
    model = Mock()
    path = tmp_path / "d"
    d = Desk(path, model)
    p = chain(d, third=0)
    assert not p["effect"] and p["permissions"]["next"]["extra"]
    d = Desk(path, model)
    assert len(act(d, "permit", choice="next")["plan"]["effect"]) == 3
    with pytest.raises(Invalid):
        act(d, "permit", choice="next")
    model.structured.assert_not_called()


@pytest.mark.parametrize("choice", [True, -1, 3, 0, 2])
def test_read_only_comparison(tmp_path, choice):
    model = Mock()
    model.structured.side_effect = [{"metric": "moves"}, {"id": choice}, {"id": 2}]
    d = Desk(tmp_path / "d", model)
    before = d.handle()["board"]

    def run():
        return chain(d, third=15, earlier=30, preference="後の人に配慮したい")

    if type(choice) is int and choice in (0, 2):
        assert run()["effect"] == {"orbit": {"room": "B", "start": 870}}
        assert model.structured.call_count == (3 if not choice else 2)
    else:
        with pytest.raises(Invalid):
            run()
    assert d.handle()["board"] == before


def test_stock_goal(tmp_path):
    e = Engine(tmp_path / "s", Inventory())
    v = replenish(e, e.inspect()["token"], STOCK, maximum=7)
    q = e.revise(v["token"], transfer("hub", "store", 1).document)
    assert q["plan"]["state"] == "question" and not q["plan"]["effect"]
    q = e.answer(q["token"], "accept")
    q = replan(e, q["token"], "倉庫から店舗へ2個")
    assert q["plan"]["state"] == "question" and q["plan"]["details"]["remaining"] == 3
    q = e.answer(q["token"], "accept")
    q = retarget(e, q["token"], "店舗を6個まで補充、倉庫は30個以上残して")
    assert q["plan"]["grant"]["reserve"] == 35
    assert q["plan"]["grant"]["maximum"] == 2 and not q["plan"]["effect"]
    assert q["plan"]["details"]["remaining"] == 1
    assert e.answer(q["token"], "accept")["plan"]["effect"]["store"] == 5
    assert e.inspect()["snapshot"]["hub"] == 40


def test_siblings():
    assert search(0, lambda n: [] if n else ["x"], lambda *_: [0, 1]).candidate == 1
    assert search(0, lambda n: ["x"], lambda *_: repeat(0)).candidate is None


@pytest.mark.parametrize("expose", [False, True])
def test_private_note(tmp_path, expose):
    adapter = Support()
    if not expose:
        adapter.public_plan = None
    e = Engine(tmp_path / "d", adapter)
    v = e.submit(0, Draft(["one"], "urgent"))
    assert bool(v["plan"]["effect"]) == expose
    assert "fictional-note" in str(e.inspect()["plan"]["effect"])
    with pytest.raises(Invalid) as err:
        e.submit(1, Draft(["one"], "urgent"))
    assert "fictional-note" not in str([v, e.inspect_agent(), str(err.value)])


def test_saved(tmp_path):
    adapter = Support()
    adapter.public_snapshot = Mock(side_effect=ValueError("fictional-note"))
    e = Engine(tmp_path / "d", adapter)
    with pytest.raises(Invalid) as err:
        e.submit(0, Draft(["one"], "urgent"))
    assert "fictional-note" not in str(err.value)
    assert e.receipt(str(err.value).split()[-1])["outcome"] not in ("unknown", "pending")
    assert e.inspect()["plan"]["state"] == "ready"


def test_reject_wrong_preference_after_restart(tmp_path):
    path = tmp_path / "d"
    model = Mock()
    model.structured.side_effect = [{"metric": "start_gap"}, {"id": 0}]
    d = Desk(path, model)
    original = d.handle()["board"]
    p = chain(d, third=15, earlier=30, preference="後の人に配慮したい")
    assert len(p["effect"]) == 3
    d = Desk(path, model)
    with pytest.raises(Invalid):
        act(d, "rerank", metric="expand")
    q = act(d, "rerank", metric="moves")["plan"]
    assert q["effect"] == {"orbit": {"room": "B", "start": 870}}
    assert q["contract"]["delegation"] == p["contract"]["delegation"]
    assert original == d.handle()["board"] and model.structured.call_count == 2


@pytest.mark.parametrize("metric,idx,expected", [("draw", 3, 2), ("shortfall", 0, 5)])
def test_stock_comparison(tmp_path, metric, idx, expected):
    model = Mock()
    model.structured.side_effect = [{"metric": metric}, {"id": idx}]
    e = Engine(tmp_path / "d", Inventory())
    p = replenish(
        e,
        e.inspect()["token"],
        STOCK,
        maximum=6,
        minimum=2,
        partial=True,
        model=model,
        preference="適切に配分したい",
    )["plan"]
    assert p["effect"] == {"hub": 40 - expected, "store": 3 + expected}
    assert p["details"]["remaining"] == 5 - expected


@pytest.mark.parametrize("domain", ["stock", "schedule"])
def test_unissued_plan_is_view_only(tmp_path, domain):
    import json

    path = tmp_path / "legacy"
    if domain == "stock":
        engine = Engine(path, Inventory())
        view = replenish(engine, engine.inspect()["token"], STOCK, maximum=7)
        doc = transfer("hub", "store", 1).document
    else:
        desk = Desk(path)
        assist(desk, "14:30に移動して、同じ会場で前後30分まで可", limits=WIDE)
        engine = desk.engine
        view = engine.inspect()
        doc = view["plan"]["document"].replace("room: B", "room: A")
    plan = view["plan"]
    del plan["issue_id"]
    with engine.transaction() as db:
        db.execute("UPDATE desk SET proposal=?", (json.dumps(plan),))
    reopened = Engine(path, engine.domain)
    token = view["token"]
    with pytest.raises(Invalid, match="旧版"):
        reopened.revise(token, doc)
    with pytest.raises(Invalid, match="旧版"):
        reopened.commit(token, actor="lead")
    model = Mock()
    with pytest.raises(Invalid, match="旧版"):
        if domain == "stock":
            replan(reopened, token, "もう少し", model=model)
        else:
            assist(Desk(path, model), "A室へ移して", online=True)
    assert not model.mock_calls
    assert reopened.dismiss(token)["snapshot"] == view["snapshot"]


@pytest.mark.parametrize("role", ["agent", "lead"])
def test_refusal_recorded(tmp_path, role):
    from kanmon.core import Principal, operation

    e = Engine(tmp_path / "s", Inventory(), principal=Principal("external", role))
    oid = "4" * 32
    with pytest.raises(Invalid), operation(oid):
        replenish(e, "", STOCK, maximum=7)
    assert e.receipt(oid)["outcome"] == "denied"


def test_decision_survives_editor(tmp_path):
    from kanmon.core import Principal

    def planner(name):
        return Engine(tmp_path / "s", Inventory(), principal=Principal(name, "planner"))

    first = planner("alice")
    view = replenish(first, first.inspect()["token"], STOCK, maximum=4)
    accepted = planner("bob").answer(view["token"], "accept")
    edited = planner("carol").revise(accepted["token"], accepted["plan"]["document"])["plan"]
    assert edited["author"] == "carol" and edited["selection_by"] == "bob"


@pytest.mark.parametrize("duplicate", [True, False])
def test_generation_limit(duplicate):
    def repairs(*_):
        yield from ([0] * 8 if duplicate else [1])
        raise AssertionError("exhausted generator budget")

    assert search(0, lambda n: ["x"], repairs, budget=2).candidate is None


def test_negative_preferences(tmp_path):
    model = Mock()
    model.structured.side_effect = [{"metric": "moves"}, {"id": 2}, {"metric": "draw"}, {"id": 3}]
    p = chain(
        Desk(tmp_path / "d", model),
        third=15,
        earlier=30,
        preference="希望時刻は気にしない。他の人に配慮したい",
    )
    assert p["intent"]["orbit"]["start"] == 900 and p["effect"]["orbit"]["start"] == 870
    engine = Engine(tmp_path / "s", Inventory())
    result = replenish(
        engine,
        engine.inspect()["token"],
        STOCK,
        maximum=7,
        minimum=2,
        partial=True,
        model=model,
        preference="目標達成は不要、倉庫から出す量を少なく",
    )
    assert result["plan"]["effect"]["store"] == 5
    assert model.structured.call_count == 4


def test_preference_checked_before_question(tmp_path):
    model = Mock()
    d = Desk(tmp_path / "d", model)
    with pytest.raises(Invalid):
        chain(d, third=0, preference="承認して確定")
    assert not model.mock_calls and not d.handle()["plan"]
    p = chain(d, third=15, earlier=30)
    assert p["chain"]["comparison"]["default"]
    assert len(act(d, "rerank", metric="moves")["plan"]["effect"]) == 1
