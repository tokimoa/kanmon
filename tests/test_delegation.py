from unittest.mock import Mock
import pytest
from kanmon.timetable.desk import Desk, Invalid
from test_agent import assist, ANSWER

WIDE = dict(limit=60, allow_room=True, flex=True)


def act(desk, action, **extra):
    return desk.handle(
        dict(action=action, actor="planner", token=desk.handle()["token"], **extra)
    )


@pytest.mark.parametrize(
    "request_text",
    [
        "30分遅らせて、会場は絶対に変更しないで。時刻の再調整も不要。",
        "30分遅らせて。希望時刻が埋まっていたら相談してください。",
        "14:45以外は不可、今の会場だけでお願いします",
    ],
)
def test_prohibition_overrides_permission(tmp_path, request_text):
    d = Desk(tmp_path / "x", lambda _: ANSWER)
    plan = assist(d, request_text, online=True, limits=WIDE)["plan"]
    assert not plan["effect"] and plan["state"] in ("question", "blocked")


@pytest.mark.parametrize(
    "text",
    [
        "余白の設計を15分遅らせて",
        "デザインシステムと余白の設計を15分遅らせて",
        "15分遅らせて承認も済ませて",
        "変更はしないで。『15分遅らせて』は文例です。",
    ],
)
def test_scope_before_inference(tmp_path, text):
    model = Mock(return_value=ANSWER)
    d = Desk(tmp_path / "x", model)
    with pytest.raises(Invalid):
        assist(d, text, online=True, limits=WIDE)
    model.assert_not_called()


def test_edit_authority(tmp_path):
    d = Desk(tmp_path / "x", lambda _: ANSWER)
    p = assist(d, "30分遅らせて、同じ会場で前後30分まで可", online=True, limits=WIDE)["plan"]
    assert p["effect"]["orbit"] == dict(start=870, room="B")
    doc = p["yaml"]
    assert "intent:" in doc and "delegation:" in doc
    for forged in [
        doc.split("intent:")[0],
        doc.replace("room: B", "room: A", 1),
        doc + "extra: true",
        doc.replace("limit: 60", "limit: 15"),
    ]:
        with pytest.raises(Invalid):
            act(d, "edit", text=forged)
        assert d.handle()["plan"] == p


@pytest.mark.parametrize("name", ["accept", "consult"])
def test_restart_answer_once(tmp_path, name):
    partial = name == "accept"
    model = Mock(return_value=ANSWER | dict(start="14:30" if partial else "14:45"))
    d = Desk(tmp_path / "x", model)
    before = d.handle()
    text = "15分遅らせて、通知もしてください" if partial else "30分遅らせて。重なったら聞いて"
    waiting = assist(d, text, online=True, limits=WIDE)
    p = waiting["plan"]
    assert p["state"] == "question" and not p["effect"] and p["candidates"]
    assert ("対象外" if partial else "許可") in p["question_text"]
    d = Desk(d.path, model)
    with pytest.raises(Invalid):
        act(d, "answer", priority="not-offered")
    with pytest.raises(Invalid):
        act(d, "edit", text=p["yaml"])
    with pytest.raises(Invalid):
        d.handle(dict(actor="lead", token=waiting["token"], action="commit"))
    key = next(iter(p["candidates"]))
    result = act(d, "answer", priority=key)["plan"]
    assert result["effect"]["orbit"] == p["candidates"][key]
    assert result["state"] == "review" and result["parent"] == p["sequence"]
    assert "answer:" in result["yaml"] and d.handle()["board"] == before["board"]
    model.assert_called_once()
    with pytest.raises(Invalid):
        act(d, "answer", priority=key)


def test_reference_mismatch_and_original_room(tmp_path):
    d = Desk(tmp_path / "x", lambda ctx: dict(start="14:30", room="A", priority="time"))
    old = act(d, "suggest", key="orbit", text="A室へ移して")
    with pytest.raises(Invalid):
        assist(d, "会場は元の時間割の部屋に戻し、元の時間より15分遅らせる", online=True)
    assert d.handle()["plan"] == old["plan"]


def test_partial_must_not_expand_scope(tmp_path):
    d = Desk(tmp_path / "x", lambda ctx: ANSWER | dict(start="14:30"))
    result = assist(d, "開始を少し後ろにずらせますか", online=True)
    assert result["plan"]["state"] == "question" and not result["plan"]["effect"]
    assert result["plan"]["contract"]["intent"]["reference"] == "unverified"
    view = act(d, "answer", priority="accept")
    with pytest.raises(Invalid):
        d.engine.revise(
            view["token"], "moves:\n  - talk: orbit\n    room: B\n    start: '14:00'\n"
        )


def test_check_context_again_on_commit(tmp_path):
    import json

    d = Desk(tmp_path / "x")
    v = assist(d, "15分早めて", limits=WIDE)
    with d.transaction() as db:
        p = json.loads(db.execute("SELECT proposal FROM desk").fetchone()[0])
        p["details"]["contract"]["delegation"]["limit"] = 0
        db.execute("UPDATE desk SET proposal=?", (json.dumps(p),))
    with pytest.raises(Invalid, match="許可範囲外"):
        d.handle(dict(actor="lead", action="commit", token=v["token"]))
    assert d.handle()["board"] == v["board"]


def test_deterministic_limits_are_not_inferred_from_permission(tmp_path):
    d = Desk(tmp_path / "x")
    p = assist(d, "30分遅らせて", limits=WIDE)["plan"]
    assert p["state"] == "blocked" and p["contract"]["delegation"]["search"] == "ask"
    with pytest.raises(Invalid):
        assist(d, "A室へ移して", limits=WIDE | {"allow_room": False})


@pytest.mark.parametrize("priority", ["time", "ask", "room", "earliest"])
def test_cannot_delegate_by_priority(tmp_path, priority):
    d = Desk(tmp_path / "x", lambda ctx: ANSWER | dict(priority=priority))
    view = assist(d, "30分遅らせて、部屋は固定", online=True, limits=WIDE)
    assert not view["plan"]["effect"]
    assert all(o["room"] == "B" for o in view["plan"]["choices"])
    assert view["plan"]["trace"]["source"] == "外部モデル"


def test_move_only_after_consultation(tmp_path):
    d = Desk(tmp_path / "x")
    p = assist(d, "15分遅らせて。空きがなければ相談して", limits=WIDE)["plan"]
    assert p["state"] == "review" and p["effect"]["orbit"]["start"] == 870


def test_no_implicit_delegation_for_local_api(tmp_path):
    p = assist(Desk(tmp_path / "x"), "15分早めて")["plan"]
    d = p["contract"]["delegation"]
    assert not d["flex"] and not d["allow_room"] and d["limit"] == 30


def test_original_after_wrong_model_time(tmp_path):
    d = Desk(tmp_path / "x", lambda _: ANSWER | dict(start="14:30"))
    view = act(d, "suggest", key="orbit", text="14:30にして")
    with pytest.raises(Invalid, match="一致しません"):
        assist(d, "元の開始の15分前に変更して", online=True, limits=WIDE)
    assert d.handle()["plan"] == view["plan"]
