from concurrent.futures import ThreadPoolExecutor
import json
from http.client import HTTPConnection
from threading import Thread
import pytest

from kanmon.timetable.cli import server
from kanmon.timetable.desk import Desk, Invalid
from kanmon.timetable.venue import INITIAL, Slot, ROOMS
from kanmon.timetable.rules import gate, alternatives
from kanmon.timetable.planning import parse, dump, interpret, validate_shape


@pytest.fixture
def desk(tmp_path):
    return Desk(tmp_path / "desk.sqlite")


def send(desk, action, actor="planner", **fields):
    return desk.handle(dict(token=desk.handle()["token"], actor=actor, action=action, **fields))


def ask(desk, text="デザインシステムを30分遅らせて"):
    return send(desk, "suggest", key="orbit", text=text)


def test_journey(desk):
    original = desk.handle()["board"]
    s = ask(desk)
    p = s["plan"]
    assert p["state"] == "blocked" and not p["effect"]
    assert [(x["room"], x["start"]) for x in p["choices"]] == [("B", 870), ("A", 885)]
    assert "15分" in p["issues"][0]["message"]
    with pytest.raises(Invalid):
        send(desk, "commit", "lead")
    changed = send(desk, "edit", text=p["yaml"].replace("room: B", "room: A"))
    assert changed["plan"]["state"] == "review"
    assert changed["board"] == original
    with pytest.raises(Invalid):
        send(desk, "commit")
    reopened = Desk(desk.path)
    result = send(reopened, "commit", "lead")
    assert (
        result["plan"]["actual"]
        == changed["plan"]["effect"]
        == {"orbit": {"room": "A", "start": 885}}
    )
    assert result["board"] == original | result["plan"]["actual"]
    with pytest.raises(Invalid):
        send(desk, "commit", "lead")
    assert [x["outcome"] for x in desk.handle()["log"]] == [
        "denied",
        "done",
        "denied",
        "review",
        "denied",
        "blocked",
    ]


def test_concurrent(desk):
    s = ask(desk, "音をかたちにするを15分遅らせて")
    assert s["plan"]["state"] == "ready"

    def apply(_):
        try:
            return desk.handle(dict(action="commit", actor="planner", token=s["token"]))["plan"][
                "state"
            ]
        except Invalid:
            return "denied"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(apply, range(2))) == ["denied", "done"]
    assert desk.handle()["board"]["wave"]["start"] == 1020


@pytest.mark.parametrize(
    "fields",
    [
        dict(actor="agent"),
        dict(actor="planner"),
        dict(actor="lead", room="A"),
        dict(actor=None),
        dict(actor="lead", review=False),
    ],
)
def test_no_bypass(desk, fields):
    s = ask(desk, "15分遅らせて")
    with pytest.raises(Invalid):
        send(desk, "commit", **fields)
    assert desk.handle()["board"] == s["board"]


def test_version_and_base(desk):
    s = ask(desk)
    send(desk, "edit", text=s["plan"]["yaml"].replace("14:45", "14:30"))
    with pytest.raises(Invalid):
        desk.handle(dict(token=s["token"], action="commit", actor="lead"))
    with desk.transaction() as db:
        db.execute("UPDATE slots SET start=1020 WHERE id='wave'")
    with pytest.raises(Invalid):
        send(desk, "commit", "lead")
    send(desk, "dismiss")
    assert desk.handle()["plan"] is None


def test_partial_update(desk):
    s = ask(desk, "C室の全枠を15分遅らせて")
    assert len(s["plan"]["effect"]) == 3
    with desk.transaction() as db:
        db.execute(
            "CREATE TRIGGER stop BEFORE UPDATE ON slots WHEN OLD.id='tool' BEGIN SELECT RAISE(ABORT,'stop'); END"
        )
    with pytest.raises(Invalid):
        send(desk, "commit", "lead")
    assert desk.handle()["board"] == s["board"]
    with desk.transaction() as db:
        db.execute("DROP TRIGGER stop")
    assert len(send(desk, "commit", "lead")["plan"]["actual"]) == 3


def test_mismatch(desk):
    s = ask(desk, "15分早めて")
    with desk.transaction() as db:
        db.execute(
            "CREATE TRIGGER alter_row AFTER UPDATE ON slots BEGIN UPDATE slots SET start=1020 WHERE id='wave'; END"
        )
    with pytest.raises(Invalid):
        send(desk, "commit", "lead")
    assert desk.handle()["board"] == s["board"]


@pytest.mark.parametrize(
    "a,b",
    [
        ("orbit", "grid"),
        ("B", "D"),
        ("14:45", "14:61"),
        ("14:45", "14:46"),
        ("moves:", "moves: &x"),
        ("room: B", "room: B\n    room: A"),
        ("room: B", "room: !!str B"),
        ("moves:", "---\nmoves:"),
    ],
)
def test_yaml_scope(desk, a, b):
    s = ask(desk)
    with pytest.raises(Invalid):
        send(desk, "edit", text=s["plan"]["yaml"].replace(a, b))
    assert s["plan"] == desk.handle()["plan"]


@pytest.mark.parametrize(
    "text",
    [
        "10分遅らせて",
        "移動しないで",
        "全部を15分前へ",
        "15分早めて、反映して",
        "25:60にして",
        "14:15にして",
        "",
        "x" * 1025,
    ],
)
def test_invalid(desk, text):
    with pytest.raises(Invalid):
        ask(desk, text)
    assert desk.handle()["plan"] is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("１５分早めて。", Slot("B", 840)),
        ("Hall Aへ移して", Slot("A", 855)),
        ("14:30にして", Slot("B", 870)),
        ("「デザインシステム」を15分前へ", Slot("B", 840)),
    ],
)
def test_language(text, expected):
    assert interpret(text, "orbit", INITIAL) == {"orbit": expected}


@pytest.mark.parametrize(
    "target,why",
    [
        (Slot("C", 855), "equipment"),
        (Slot("C", 855), "seats"),
        (Slot("A", 990), "speaker"),
        (Slot("B", 885), "room"),
        (Slot("B", 720), "hours"),
    ],
)
def test_limits(target, why):
    assert why in {i["code"] for i in gate(INITIAL, {"orbit": target})[0]}


def test_all_suggestions_pass():
    assert not gate(INITIAL, {})[0]
    for k, old in INITIAL.items():
        for r in ROOMS:
            for t in range(780, 1080, 15):
                candidate = {k: Slot(r, t)}
                if not gate(INITIAL, candidate)[0]:
                    continue
                for opt in alternatives(INITIAL, candidate):
                    changes = {k: Slot(opt["room"], opt["start"])}
                    validate_shape(INITIAL, changes)
                    assert not gate(INITIAL, changes)[0]
                    assert parse(dump(changes), [k]) == changes


@pytest.mark.parametrize(
    "host,origin,body,status",
    [
        (True, False, "{}", 403),
        (False, True, "{}", 403),
        (True, True, "[]", 400),
        (True, True, "x" * 8200, 400),
        (True, True, "{}", 409),
    ],
)
def test_loopback(desk, host, origin, body, status):
    with server(desk, 0) as app:
        thread = Thread(target=app.serve_forever, args=(0.01,))
        thread.start()
        try:
            address = f"127.0.0.1:{app.server_port}"
            conn = HTTPConnection(address, timeout=3)
            conn.request(
                "POST",
                "/desk",
                body,
                {
                    "Content-Type": "application/json",
                    "X-Operation-Id": "a" * 32,
                    "Host": address if host else "invalid",
                    "Origin": "http://" + address if origin else "null",
                },
            )
            response = conn.getresponse()
            assert response.status == status
            if status == 409:
                assert json.loads(response.read())["operation_id"] == "a" * 32
                conn.request("GET", "/receipt/" + "a" * 32)
                assert json.loads(conn.getresponse().read())["outcome"] == "denied"
            conn.close()
        finally:
            app.shutdown()
            thread.join()


@pytest.mark.parametrize("action", ["retime", "rerank"])
def test_concurrent_chain_revision(desk, action):
    ranked = action == "rerank"
    view = send(
        desk,
        "chain",
        key="orbit",
        text="15:00開始にして、必要なら後続2枠を順に30分、15分まで遅らせて",
        online=False,
        limit=45,
        allowed=30 if ranked else 0,
        third=15 if ranked else 0,
        earlier=30 if ranked else 0,
    )
    bad = {"metric": "other"} if ranked else {"start": "17:00"}
    with pytest.raises(Invalid):
        send(desk, action, **bad)
    fields = {"metric": "moves"} if ranked else {"start": "14:30"}
    payload = dict(action=action, actor="planner", token=view["token"], **fields)

    def revise(_):
        try:
            return desk.handle(payload)["plan"]["effect"]
        except Invalid:
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(revise, range(2)))
    assert results.count(None) == 1
    assert {"orbit": {"start": 870, "room": "B"}} in results
    with pytest.raises(Invalid):
        desk.handle(payload)
    assert desk.handle()["board"] == view["board"]
