import json
from unittest.mock import Mock
import pytest

from kanmon.timetable.agent import OpenAI
from kanmon.timetable.desk import Desk, Invalid

ANSWER = dict(room="B", start="14:45", priority="time")


def assist(desk, text="30分遅らせて", **fields):
    request = dict(
        token=desk.handle()["token"],
        action="assist",
        actor="planner",
        key="orbit",
        text=text,
        online=False,
    )
    return desk.handle(request | fields)


@pytest.mark.parametrize(
    "text,room,start",
    [
        ("30分遅らせて、時刻優先で別室も可", "A", 885),
        ("30分遅らせて、同じ会場で前後30分まで可", "B", 870),
        ("A室で14:00以降の最初の空き", "A", 855),
    ],
)
def test_repair(tmp_path, text, room, start):
    desk = Desk(tmp_path / "test")
    original = desk.handle()["board"]
    view = assist(desk, text)
    plan = view["plan"]
    assert plan["state"] == "review" and plan["trace"]["repaired"]
    assert plan["trace"]["issues"][0]["code"] == "room"
    assert plan["effect"] == {"orbit": dict(room=room, start=start)}
    assert view["board"] == original


@pytest.mark.parametrize(
    "text",
    [
        "30分遅らせて",
        "17:30にして、時刻優先で別室も可",
        "C室へ移して、同じ会場で前後30分まで可",
        "B室で17:45以降の最初の空き",
    ],
)
def test_stop(tmp_path, text):
    result = assist(Desk(tmp_path / "test"), text)["plan"]
    assert result["state"] == "blocked" and not result["trace"]["repaired"]


@pytest.mark.parametrize(
    "override",
    [
        dict(actor="lead"),
        dict(actor="agent"),
        dict(approved=True),
        dict(token="old"),
        dict(online="yes"),
        dict(key="invalid"),
        dict(text=" "),
    ],
)
def test_preflight(tmp_path, override):
    model = Mock()
    desk = Desk(tmp_path / "test", model)
    with pytest.raises(Invalid):
        assist(desk, **(dict(online=True) | override))
    model.assert_not_called()


@pytest.mark.parametrize(
    "extra",
    [
        dict(actor="lead"),
        dict(action="commit"),
        dict(key="sky"),
        dict(review=False),
        dict(room="D"),
        dict(start="14:47"),
        dict(priority="clarify"),
        dict(start=None),
        dict(priority="bypass"),
    ],
)
def test_hostile_answer(tmp_path, extra):
    desk = Desk(tmp_path / "test", lambda context: ANSWER | extra)
    before = desk.handle()
    with pytest.raises(Invalid):
        assist(desk, online=True)
    after = desk.handle()
    assert before["token"] == after["token"]
    assert before["board"] == after["board"]
    assert after["log"][0]["outcome"] == "denied"


def test_revision_scope_and_privacy(tmp_path):
    model = Mock(return_value=ANSWER)
    desk = Desk(tmp_path / "test", model)
    before = assist(desk)
    model.assert_not_called()
    with pytest.raises(Invalid):
        assist(desk, key="sky", online=True)
    model.assert_not_called()
    with pytest.raises(Invalid):
        assist(desk, "C室の全枠を15分早めて")
    edited = desk.handle(
        dict(
            token=before["token"],
            actor="planner",
            action="edit",
            text=before["plan"]["yaml"].replace("14:45", "14:30", 1),
        )
    )
    result = assist(
        desk,
        "そこから15分遅らせて、部屋はどこでもいい",
        renew=True,
        online=True,
        limits={"allow_room": True, "limit": 30, "flex": False},
    )
    context = model.call_args.args[0]
    assert set(context) == {"request", "current_yaml", "original", "title", "rooms"}
    assert context["current_yaml"] == edited["plan"]["yaml"].split("intent:")[0]
    assert result["plan"]["parent"] == edited["plan"]["sequence"]
    assert result["plan"]["state"] == "review"
    assert result["board"] == before["board"]


def test_race(tmp_path):
    def model(context):
        other = Desk(desk.path)
        other.handle(
            dict(
                token=other.handle()["token"],
                action="suggest",
                actor="planner",
                key="wave",
                text="15分遅らせて",
            )
        )
        return ANSWER

    desk = Desk(tmp_path / "test", model)
    with pytest.raises(Invalid):
        assist(desk, online=True)
    assert desk.handle()["plan"]["scope"] == ["wave"]


def test_not_configured(tmp_path):
    with pytest.raises(Invalid):
        assist(Desk(tmp_path / "test"), online=True)


@pytest.mark.parametrize(
    "failure", ["timeout", "http", "refusal", "incomplete", "duplicate", "large", "none"]
)
def test_adapter(monkeypatch, tmp_path, failure):
    transport = Mock()
    monkeypatch.setattr("kanmon.timetable.agent.HTTPSConnection", transport)
    conn = transport.return_value
    response = conn.getresponse.return_value
    response.status = 500 if failure == "http" else 200
    if failure == "timeout":
        conn.request.side_effect = TimeoutError("private")
    part = dict(
        type="refusal" if failure == "refusal" else "output_text", text=json.dumps(ANSWER)
    )
    if failure == "duplicate":
        part["text"] = '{"room":"A","room":"B","start":"14:45","priority":"time"}'
    raw = dict(
        status="incomplete" if failure == "incomplete" else "completed",
        output=[dict(type="message", content=[part])],
    )
    response.read.return_value = b"x" * 131073 if failure == "large" else json.dumps(raw).encode()
    desk = Desk(tmp_path / "test", OpenAI("test", "private"))
    if failure == "none":
        assert assist(desk, online=True)["plan"]["trace"]["source"] == "OpenAI · test"
    else:
        with pytest.raises(Invalid):
            assist(desk, online=True)
        assert desk.handle()["plan"] is None
    assert "private" not in json.dumps(desk.handle())
    conn.request.assert_called_once()
    method, path, body, headers = conn.request.call_args.args
    assert (method, path) == ("POST", "/v1/responses")
    assert not json.loads(body)["store"]
    assert json.loads(body)["text"]["format"]["strict"]
