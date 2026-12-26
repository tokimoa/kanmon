"""Cross-domain delegation and resumption. All databases are disposable."""

from itertools import permutations
from unittest.mock import Mock
from dataclasses import replace

import pytest
from kanmon.core import Engine, Invalid, operation, Principal
from kanmon.inventory import assist as replenish, transfer, Inventory
from kanmon.timetable.desk import Desk
from kanmon.timetable.bridge import public
from test_agent import assist, ANSWER
from test_delegation import act, WIDE


def move(n):
    return transfer("hub", "store", n)


@pytest.mark.parametrize("rebuild", [False, True])
def test_legacy_context(tmp_path, rebuild):
    class Cap(Inventory):
        def validate_context(self, details, changes):
            if 40 - changes["hub"] > details.get("max_units", 100):
                raise Invalid("limit")

    e = Engine(tmp_path / "x", Cap())
    d = replace(move(4), details={"max_units": 5}, options={"four": move(4).document})
    p = e.propose(e.inspect()["token"], d)
    with pytest.raises(Invalid):
        e.answer(p["token"], "four", lambda *_: replace(move(4), grant={"max_units": 7}))
    a = e.answer(p["token"], "four", (lambda *_: move(4)) if rebuild else None)
    e = Engine(e.path, Cap())
    assert a["plan"]["grant"] == {"max_units": 5}
    for edit in [
        move(6).document,
        lambda *_: move(6),
        lambda *_: replace(move(4), options={"six": move(6).document}),
    ]:
        with pytest.raises(Invalid, match="limit"):
            e.revise(a["token"], edit)
    b = e.revise(a["token"], move(4).document)
    renewed = e.redelegate(b["token"], replace(move(6), grant={"max_units": 6}))
    assert renewed["plan"]["effect"]["hub"] == 34 and renewed["snapshot"]["hub"] == 40


def test_required(tmp_path):
    class Missing(Inventory):
        validate_context = None

    with pytest.raises(Invalid):
        Engine(tmp_path / "x", Missing(), require_context=True)
    e = Engine(tmp_path / "x", Inventory())
    v = replenish(
        e, e.inspect()["token"], "倉庫から店舗へ4個", source="hub", target="store", maximum=5
    )
    other = Engine(e.path, Missing())
    with pytest.raises(Invalid):
        other.commit(v["token"], actor="planner")


@pytest.mark.parametrize("partial", [True, False])
@pytest.mark.parametrize("limit", [5, 10, 20])
def test_stock_restart(tmp_path, partial, limit):
    e = Engine(tmp_path / "x", Inventory(), require_context=True)
    mock = Mock(return_value={"from": "hub", "to": "store", "units": 22})
    old = e.inspect()
    v = replenish(
        e,
        old["token"],
        "倉庫から店舗へ22個",
        source="hub",
        target="store",
        maximum=limit,
        minimum=3,
        partial=partial,
        model=mock,
    )
    e = Engine(e.path, Inventory())
    if not partial:
        assert v["plan"]["state"] == "question" and not v["plan"]["effect"]
        with pytest.raises(Invalid):
            e.commit(v["token"], actor="lead")
        v = e.answer(v["token"], "accept")
    assert v["plan"]["effect"]["store"] == 3 + min(limit, 17)
    assert v["plan"]["state"] == ("ready" if limit < 10 else "review")
    for n in [limit + 1, 2]:
        with pytest.raises(Invalid):
            e.revise(v["token"], move(n).document)
    assert e.inspect()["snapshot"] == old["snapshot"]
    edit = e.revise(v["token"], move(4).document)
    assert "selection" not in edit["plan"]
    assert e.commit(edit["token"], actor="planner")["snapshot"] == {"hub": 36, "store": 7}
    mock.assert_called_once()


def test_stock_role(tmp_path):
    e = Engine(tmp_path / "x", Inventory(), principal=Principal("bot", "agent"))
    with pytest.raises(Invalid):
        e.redelegate("bad", move(5))
    with pytest.raises(Invalid):
        e.restore("bad")


@pytest.mark.parametrize(
    "parts",
    list(
        permutations(
            [
                "15分遅らせて",
                "登壇時間も10分短くして",
                "空きがなければ相談して",
                "登壇者にも連絡して",
            ]
        )
    ),
)
def test_all_clauses(tmp_path, parts):
    m = Mock(return_value=ANSWER | dict(start="14:30"))
    d = Desk(tmp_path / "x", m)
    p = assist(d, "、".join(parts), online=True, limits=WIDE)["plan"]
    assert p["state"] == "question" and not p["effect"]
    assert all(w in p["question_text"] for w in ["短く", "連絡"])
    assert act(d, "answer", priority="accept")["plan"]["effect"]["orbit"]["start"] == 870
    m.assert_called_once()


def test_reserved_before_model(tmp_path):
    oid = "1" * 32
    m = Mock(return_value=ANSWER | dict(priority="clarify"))
    d = Desk(tmp_path / "x", m)
    for _ in range(2):
        with operation(oid), pytest.raises(Invalid):
            assist(d, online=True)
    m.assert_called_once()
    assert d.engine.receipt(oid)["outcome"] == "denied"
    with operation("a" * 32), d.engine.reserve():
        assert Desk(d.path).engine.receipt("a" * 32)["outcome"] == "pending"
    with operation("a" * 32), pytest.raises(Invalid):
        assist(Desk(d.path, m), online=True)
    m.assert_called_once()


def test_mcp_matches_web(tmp_path):
    d = Desk(tmp_path / "x")
    p = assist(d, "30分遅らせて、会場は固定", limits=WIDE)["plan"]
    a = public(d.agent_view(d.engine.inspect_agent()))["plan"]
    assert p["choices"] == a["choices"] and {x["room"] for x in a["choices"]} == {"B"}
    assert not {"grant", "details", "token", "request"} & a.keys()
    assert a["summary"]["constraints"]["keep_room"]


def test_no_drift(tmp_path):
    d = Desk(tmp_path / "x")
    old = assist(d, "15分遅らせて、会場は固定", limits=WIDE | dict(limit=15))
    for text in ("A室へ移して", "30分遅らせて"):
        with pytest.raises(Invalid):
            assist(d, text, limits=WIDE)
    assert d.handle()["plan"] == old["plan"]
    assert assist(d, "A室へ移して", renew=True, limits=WIDE)["plan"]["renewed"]


def test_restore(tmp_path):
    d = Desk(tmp_path / "x")
    v = assist(d, "15分早めて", limits=WIDE)
    waiting = assist(d, "45分遅らせて、重なったら聞いて", limits=WIDE)
    restored = act(Desk(d.path), "restore")
    assert restored["plan"]["effect"] == v["plan"]["effect"]
    assert restored["plan"]["sequence"] > waiting["plan"]["sequence"]
    for t in [v["token"], waiting["token"]]:
        with pytest.raises(Invalid):
            d.engine.commit(t, actor="lead")
    assert restored["board"] == v["board"]


@pytest.mark.parametrize("batch", [False, True])
def test_changed_answer(tmp_path, batch):
    d = Desk(tmp_path / "x")
    if batch:
        act(d, "batch", keys=["grid", "orbit"], shift=30, priority="ask")
    else:
        assist(d, "30分遅らせて、重なったら聞いて", limits=WIDE)
    p = act(d, "answer", priority="room" if batch else "1")["plan"]
    txt = (
        p["yaml"]
        .replace("orbit\n    room: B", "orbit\n    room: A", 1)
        .replace("14:30", "14:45", 1)
    )
    q = act(d, "edit", text=txt)["plan"]
    assert "selection" not in q and "answer:" not in q["yaml"] and not q["effect"]
    assert q["state"] == "question"
    r = act(d, "answer", priority="confirm")["plan"]
    assert r["effect"]["orbit"] == dict(room="A", start=885)
    assert r["changed_from"]["orbit"] == dict(room="B", start=870)


def test_outside_window(tmp_path):
    d = Desk(tmp_path / "x")
    p = assist(d, "30分遅らせて、同じ会場で前後30分まで可", limits=WIDE)["plan"]
    q = act(d, "edit", text=p["yaml"].replace("14:30", "14:00", 1))["plan"]
    assert q["state"] == "question" and "45分" in q["question_text"]
    assert act(d, "answer", priority="confirm")["plan"]["effect"]["orbit"]["start"] == 840


def test_order_and_limits(tmp_path):
    def run(keys):
        d = Desk(tmp_path / keys[0])
        p = act(d, "batch", keys=keys, shift=-45, priority="ask")["plan"]
        assert p["state"] == "question"
        return [o["destinations"] for o in p["batch"]["options"]]

    assert run(["map", "edge"]) == run(["edge", "map"])
    d = Desk(tmp_path / "x")
    p = act(
        d,
        "batch",
        keys=["grid", "orbit"],
        shift=30,
        priority="time",
        constraints=dict(fixed_rooms=["orbit"], exact_times=["grid"]),
    )["plan"]
    assert p["effect"]["orbit"]["room"] == "B"
    for text in [
        p["yaml"].replace("orbit\n    room: B", "orbit\n    room: A", 1),
        p["yaml"].replace("14:30", "14:00", 1),
        p["yaml"].replace("13:30", "13:45", 1),
    ]:
        with pytest.raises(Invalid):
            act(d, "edit", text=text)


def test_inventory_correction(tmp_path):
    from kanmon.inventory import replan
    from kanmon.inventory.cli import envelope, edited
    import json

    e = Engine(tmp_path / "stock", Inventory())
    a = replenish(
        e, e.inspect()["token"], "倉庫から店舗へ4個", source="hub", target="store", maximum=5
    )
    waiting = replan(e, a["token"], "倉庫から店舗へ8個")
    assert waiting["plan"]["state"] == "question" and not waiting["plan"]["effect"]
    restored = e.restore(waiting["token"])
    v = replan(e, restored["token"], "倉庫から店舗へ3個")
    assert v["plan"]["effect"]["store"] == 6 and v["plan"]["grant"] == a["plan"]["grant"] | {
        "maximum": 3
    }
    obj = envelope(v["plan"])
    obj["transfer"]["units"] = 2
    assert json.loads(edited(v["plan"], json.dumps(obj)))["units"] == 2
    with pytest.raises(Invalid):
        edited(v["plan"], json.dumps(obj | dict(sequence=1)))
    with pytest.raises(Invalid):
        edited(v["plan"], json.dumps(obj | dict(delegation={})))
    with pytest.raises(Invalid):
        replan(e, v["token"], "店舗から倉庫へ2個")
    assert e.inspect()["plan"] == v["plan"]


def test_cli_delegated_roundtrip(tmp_path):
    import json
    import subprocess
    import sys

    def run(*args):
        return json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "kanmon",
                    "inventory",
                    "--db",
                    str(tmp_path / "stock"),
                    *args,
                ]
            )
        )

    a = run(
        "assist", "倉庫から店舗へ12個", "--source", "hub", "--target", "store", "--maximum", "5"
    )
    b = run("answer", "accept", "--token", a["token"])
    file = run("document")
    assert file["delegation"]["maximum"] == 5
    file["transfer"]["units"] = 4
    path = tmp_path / "edit.json"
    path.write_text(json.dumps(file))
    v = run("edit", str(path), "--token", b["token"])
    assert v["plan"]["effect"]["store"] == 7 and v["plan"]["answer"] is None
    r = run("replan", "倉庫から店舗へ3個", "--token", v["token"])
    assert r["plan"]["effect"]["store"] == 6 and r["balances"] == a["balances"]
    wait = run("replan", "倉庫から店舗へ12個", "--token", r["token"])
    assert run("restore", "--token", wait["token"])["plan"]["effect"] == r["plan"]["effect"]


def test_parallel_admission(tmp_path):
    from threading import Event
    from concurrent.futures import ThreadPoolExecutor

    started, release = Event(), Event()

    def model(ctx):
        started.set()
        assert release.wait(5)
        return ANSWER

    d = Desk(tmp_path / "parallel", model)
    other = Desk(d.path, Mock())
    oid = "3" * 32

    def send(desk):
        with operation(oid):
            return assist(desk, online=True)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(send, d)
        try:
            assert started.wait(5)
            with pytest.raises(Invalid, match="処理中"):
                send(other)
            other.model.assert_not_called()
        finally:
            release.set()
        assert pending.result()["plan"]["state"] == "blocked"
    assert other.engine.receipt(oid)["outcome"] == "blocked"
