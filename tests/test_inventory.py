import asyncio
import json
import subprocess
import sys

import pytest

from kanmon.core import Engine, Invalid
from kanmon.inventory import Inventory, transfer, request


@pytest.fixture
def stock(tmp_path):
    return Engine(tmp_path / "stock.sqlite", Inventory())


@pytest.mark.parametrize(
    "text,expected",
    [
        ("倉庫から店舗へ9個", "ready"),
        ("倉庫から店舗へ10個移動して", "review"),
        ("倉庫から店舗へ17個", "review"),
        ("倉庫から店舗へ18個", "blocked"),
        ("店舗から倉庫へ4個", "blocked"),
    ],
)
def test_limits(stock, text, expected):
    proposal = stock.submit(0, request(text))
    assert proposal["plan"]["state"] == expected
    assert proposal["snapshot"] == {"hub": 40, "store": 3}
    if expected == "blocked":
        with pytest.raises(Invalid):
            stock.commit(stock.inspect()["token"], actor="lead")
        assert not proposal["plan"]["effect"]


@pytest.mark.parametrize(
    "doc",
    [
        '{"from":"hub","to":"store","units":true}',
        '{"from":"hub","to":"store","units":0}',
        '{"from":"hub","to":"store","units":12,"units":2}',
        '{"from":"hub","to":"store","units":1,"actor":"lead"}',
        '{"from":"store","to":"hub","units":1}',
        "[]",
        "invalid",
    ],
)
def test_edit_rejected(stock, doc):
    stock.submit(0, transfer("hub", "store", 12))
    pending = stock.inspect()
    with pytest.raises(Invalid):
        stock.revise(pending["token"], doc)
    assert stock.inspect()["plan"] == pending["plan"]


def test_partial_failure(stock):
    stock.submit(0, transfer("hub", "store", 12))
    pending = stock.inspect()
    with stock.transaction() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE UPDATE ON balances WHEN OLD.bin='store' BEGIN SELECT RAISE(ABORT,'stop'); END"
        )
    with pytest.raises(Invalid):
        stock.commit(pending["token"], actor="lead")
    after = stock.inspect()
    assert after["snapshot"] == pending["snapshot"]
    assert after["plan"] == pending["plan"]
    assert after["log"][0]["outcome"] == "denied"


def test_drift(stock):
    stock.submit(0, transfer("hub", "store", 12))
    pending = stock.inspect()
    with stock.transaction() as db:
        db.execute("UPDATE balances SET units=39 WHERE bin='hub'")
    with pytest.raises(Invalid):
        stock.commit(pending["token"], actor="lead")
    assert stock.inspect()["snapshot"] == {"hub": 39, "store": 3}


def test_cli(tmp_path):
    def cli(*args):
        return json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-m",
                    "kanmon",
                    "inventory",
                    "--db",
                    str(tmp_path / "test"),
                    *args,
                ]
            )
        )

    first = cli("propose", "倉庫から店舗へ12個")
    assert first["plan"]["state"] == "review"
    f = tmp_path / "change.json"
    f.write_text(transfer("hub", "store", 7).document)
    second = cli("edit", str(f), "--token", first["token"])
    assert second["plan"]["state"] == "ready"
    final = cli("commit", "--actor", "planner", "--token", second["token"])
    assert final["balances"] == cli("show")["balances"] == {"hub": 33, "store": 10}
    assert len(cli("history")) == 3


def test_inventory_stdio(stock):
    sdk = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    params = sdk.StdioServerParameters(
        command=sys.executable, args=["-m", "kanmon", "inventory", "--db", str(stock.path), "mcp"]
    )

    async def run():
        async with stdio_client(params) as pipes:
            async with sdk.ClientSession(*pipes) as client:
                await client.initialize()
                assert {t.name for t in (await client.list_tools()).tools} == {
                    "inspect_inventory",
                    "propose_transfer",
                }
                view = await client.call_tool(
                    "propose_transfer", dict(revision=0, source="hub", target="store", units=12)
                )
                assert not view.isError
                data = json.loads(view.content[0].text)
                assert "token" not in data and "log" not in data
                assert data["plan"]["state"] == "review"
                assert (await client.call_tool("commit", {})).isError
                stock.commit(stock.inspect()["token"], actor="lead")
                after = await client.call_tool("inspect_inventory", {})
                assert json.loads(after.content[0].text)["balances"] == {"hub": 28, "store": 15}

    asyncio.run(run())
