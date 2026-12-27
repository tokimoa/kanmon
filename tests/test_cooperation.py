import asyncio
import json
import sys
from dataclasses import asdict
import pytest

from kanmon.timetable.desk import Desk, Invalid
from kanmon.timetable.policy import Policy
from kanmon.timetable.bridge import public
from kanmon.timetable.venue import INITIAL
from kanmon.timetable.rules import gate
from kanmon.timetable.planning import parse


def request(desk, action, **extra):
    return desk.handle(
        {"token": desk.handle()["token"], "actor": "planner", "action": action} | extra
    )


def batch(desk, priority="ask"):
    return request(desk, "batch", keys=["grid", "orbit"], shift=30, priority=priority)


@pytest.mark.parametrize("priority,room,start", [("time", "A", 885), ("room", "B", 870)])
def test_resume(tmp_path, priority, room, start):
    d = Desk(tmp_path / "desk")
    original = d.handle()["board"]
    waiting = batch(d)
    assert waiting["plan"]["state"] == "question"
    assert waiting["board"] == original and not waiting["plan"]["effect"]
    assert waiting["plan"]["batch"]["checked"] == 81
    for o in waiting["plan"]["batch"]["options"]:
        assert not gate(INITIAL, parse(o["yaml"], ["grid", "orbit"]))[0]
    for action in ["edit", "commit", "batch"]:
        with pytest.raises(Invalid):
            request(d, action)
    reopened = Desk(d.path)
    resumed = request(reopened, "answer", priority=priority)
    assert resumed["plan"]["parent"] == waiting["plan"]["sequence"]
    assert resumed["plan"]["effect"]["orbit"] == dict(room=room, start=start)
    assert resumed["board"] == original
    with pytest.raises(Invalid):
        request(d, "answer", token=waiting["token"], priority=priority)
    with pytest.raises(Invalid):
        request(d, "commit")
    done = request(d, "commit", actor="lead")
    assert done["board"] == original | resumed["plan"]["effect"]
    assert done["plan"]["actual"] == resumed["plan"]["effect"]


def test_direct(tmp_path):
    d = Desk(tmp_path / "desk")
    assert batch(d, "room")["plan"]["state"] == "review"
    request(d, "dismiss")
    assert (
        request(d, "batch", keys=["grid", "lens"], shift=15, priority="ask")["plan"]["state"]
        == "review"
    )


@pytest.mark.parametrize(
    "extra",
    [
        dict(keys=["grid", "grid"]),
        dict(keys=["grid"]),
        dict(keys=list(INITIAL)),
        dict(keys=["sky", []]),
        dict(shift=10),
        dict(priority="execute"),
        dict(actor="agent"),
    ],
)
def test_scope(tmp_path, extra):
    d = Desk(tmp_path / "desk")
    with pytest.raises(Invalid):
        request(d, "batch", **(dict(keys=["grid", "orbit"], shift=30, priority="ask") | extra))
    assert not d.handle()["plan"]


@pytest.mark.parametrize(
    "override",
    [
        dict(review_at_count=True),
        dict(freeze=["missing"]),
        dict(forbid_destinations=["D"]),
        dict(review_room_change=1),
        dict(max_shift=0),
        dict(allow=True),
    ],
)
def test_policy_errors(override):
    with pytest.raises(Invalid):
        Policy.parse(json.dumps(asdict(Policy()) | override))


def test_policy_store(tmp_path):
    d = Desk(tmp_path / "desk", policy=Policy(freeze=("orbit",), review_at_count=2))
    with pytest.raises(Invalid):
        Desk(d.path, policy=Policy())
    d = Desk(d.path)
    assert batch(d)["plan"]["batch"]["valid"] == 0
    request(d, "dismiss")
    result = request(
        d, "assist", key="orbit", text="30分遅らせて、時刻優先で別室も可", online=False
    )
    assert result["plan"]["state"] == "blocked" and not result["plan"]["choices"]
    request(d, "dismiss")
    p = request(d, "batch", keys=["lens", "wave"], shift=15, priority="time")["plan"]
    assert p["state"] == "review" and p["reasons"] == ["2枠以上"]
    with pytest.raises(Invalid):
        request(d, "commit")


def test_policy_at_commit(tmp_path):
    d = Desk(tmp_path / "desk")
    first = request(d, "suggest", key="wave", text="15分遅らせて")
    d.policy = Policy(max_shift=10)
    with pytest.raises(Invalid):
        request(d, "commit")
    assert d.handle()["board"] == first["board"]


def test_agent_isolation(tmp_path):
    d = Desk(tmp_path / "desk")
    s = public(d.handle())
    assert not {"token", "log", "online"} & s.keys()
    result = d.submit(s["revision"], keys=["grid", "orbit"], shift=30, priority="ask")
    assert not {"token", "log"} & result.keys()
    result = d.handle()
    assert result["plan"]["owner"] == "agent"
    assert result["log"][0]["actor"] == "agent"
    with pytest.raises(Invalid):
        d.submit(0, keys=["grid", "orbit"], shift=15, priority="time")
    with pytest.raises(Invalid):
        request(d, "answer", actor="agent", priority="time")
    with pytest.raises(Invalid):
        request(d, "draft", keys_yaml=["sky"], text="invalid")
    with pytest.raises(Invalid):
        d.submit(
            public(d.handle())["revision"], keys=["grid", "orbit"], shift=15, priority="room"
        )
    assert d.handle()["plan"] == result["plan"]


def test_stdio(tmp_path):
    sdk = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    desk_id = "abcdef012345"
    d = Desk(
        tmp_path / ".kanmon-demo" / "kite" / desk_id / "desk.sqlite",
        policy=Policy(freeze=("sky",)),
    )
    params = sdk.StdioServerParameters(
        command=sys.executable,
        args=["-m", "kanmon", "mcp", "--root", str(tmp_path), "--desk", desk_id],
    )

    async def run():
        async with stdio_client(params) as streams:
            async with sdk.ClientSession(*streams) as client:
                await client.initialize()
                assert {t.name for t in (await client.list_tools()).tools} == {
                    "inspect_schedule",
                    "plan_group",
                    "propose_yaml",
                }

                async def call(name, **kw):
                    result = await client.call_tool(name, kw)
                    assert not result.isError, result.content
                    return json.loads(result.content[0].text)

                original = await call("inspect_schedule")
                assert original["policy"]["freeze"] == ["sky"] and "token" not in original
                draft = await call(
                    "propose_yaml",
                    revision=0,
                    keys=["sky"],
                    yaml="moves:\n  - talk: sky\n    room: A\n    start: '13:15'",
                )
                assert draft["plan"]["state"] == "blocked"
                request(d, "dismiss")
                now = await call("inspect_schedule")
                group = await call(
                    "plan_group",
                    revision=now["revision"],
                    keys=["grid", "orbit"],
                    shift=30,
                    per_target={"grid": 15},
                )
                assert group["plan"]["summary"]["constraints"]["per_target"] == {"grid": 15}
                assert group["plan"]["state"] == "question"
                assert (await client.call_tool("commit", {})).isError
                request(d, "answer", priority="time")
                result = await call("inspect_schedule")
                assert (
                    result["plan"]["state"] == "review" and result["board"] == original["board"]
                )

                request(d, "dismiss")
                for caps in [{"unknown": 0}, {"orbit": -1}, {"orbit": "bad"}]:
                    snapshot = await call("inspect_schedule")
                    bad = await client.call_tool(
                        "plan_group",
                        dict(
                            revision=snapshot["revision"],
                            keys=["grid", "orbit"],
                            shift=30,
                            per_target=caps,
                        ),
                    )
                    assert bad.isError
                snapshot = await call("inspect_schedule")
                exact = await call(
                    "plan_group",
                    revision=snapshot["revision"],
                    keys=["grid", "orbit"],
                    shift=30,
                    per_target={"orbit": 0},
                )
                assert exact["plan"]["summary"]["constraints"]["per_target"] == {"orbit": 0}
                assert all(
                    o.get("destinations", {}).get("orbit", {}).get("start") == 885
                    for o in exact["plan"]["choices"]
                )

    asyncio.run(run())
