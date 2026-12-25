"""Regression coverage of the public adapter contract on disposable databases."""

import sqlite3
from contextlib import closing
import pytest
from kanmon.core import Decision, Draft, Engine, Invalid, Principal, operation
from kanmon.inventory import Inventory, transfer
from kanmon.timetable.desk import Desk
from test_agent import assist, ANSWER


@pytest.mark.parametrize(
    "failure",
    [
        lambda db: db.executescript("COMMIT;"),
        lambda db: db.execute("COMMIT"),
        lambda db: db.execute("SAVEPOINT nested"),
        lambda db: db.execute("UPDATE desk SET token='changed'"),
        lambda db: db.execute("SELECT 1").connection.commit(),
        lambda db: db.commit(),
        lambda db: db.execute("PRAGMA foreign_keys=OFF"),
    ],
)
@pytest.mark.parametrize("during_commit", [False, True])
def test_transaction_boundary(tmp_path, failure, during_commit):
    class Stock(Inventory):
        fail = not during_commit

        def write(self, db, changes):
            super().write(db, changes)
            if self.fail:
                failure(db)

    path = tmp_path / "stock"
    domain = Stock()
    e = Engine(path, domain)
    before = e.inspect()["snapshot"]
    draft = transfer("hub", "store", 12)
    if during_commit:
        e.submit(0, draft)
        assert Engine(path, Inventory()).inspect()["snapshot"] == before
        domain.fail = True
        with pytest.raises(Invalid):
            e.commit(e.inspect()["token"], actor="lead")
    else:
        with pytest.raises(Invalid):
            e.submit(0, draft)
    view = Engine(path, Inventory()).inspect()
    assert view["snapshot"] == before
    assert bool(view["plan"]) == during_commit
    assert view["log"][0]["outcome"] in {"denied", "failed"}


@pytest.mark.parametrize("suffix", ["", "DEFERRABLE INITIALLY DEFERRED"])
def test_fk(tmp_path, suffix):
    class Orders:
        identity = "orders"

        def initialize(self, db, new):
            assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
            db.execute("CREATE TABLE customer(id INTEGER PRIMARY KEY)")
            db.execute("CREATE TABLE orders(x INTEGER REFERENCES customer(id) " + suffix + ")")
            db.execute("INSERT INTO customer VALUES(1)")
            db.execute("INSERT INTO orders VALUES(1)")

        def snapshot(self, db):
            return {"order": db.execute("SELECT x FROM orders").fetchone()[0]}

        def evaluate(self, state, scope, doc):
            return Decision({"order": 2})

        def write(self, db, changes):
            db.execute("UPDATE orders SET x=2")

    e = Engine(tmp_path / "orders", Orders())
    with pytest.raises(Invalid):
        e.submit(0, Draft(["order"], "2"))
    with closing(sqlite3.connect(e.path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT x FROM orders").fetchone() == (1,)
    assert e.inspect()["log"][0]["outcome"] == "denied"


def test_authors_and_receipts(tmp_path):
    path = tmp_path / "stock"

    def client(name, role):
        return Engine(path, Inventory(), principal=Principal(name, role))

    bot = client("service", "agent")
    with pytest.raises(Invalid):
        bot.inspect()
    info = bot.submit(0, transfer("hub", "store", 12))
    assert info == bot.inspect_agent() | {"operation_id": info["operation_id"]}
    assert not {"token", "log"} & info.keys()
    assert not {"request", "base", "details", "authors"} & info["plan"].keys()
    with pytest.raises(Invalid):
        Engine(path, Inventory())
    author = client("editor", "planner")
    first = author.inspect()["token"]
    token = author.revise(first, transfer("hub", "store", 13).document)["token"]
    for user in [bot, author, client("service", "lead"), client("editor", "lead")]:
        with pytest.raises(Invalid):
            user.commit(token, actor="lead")
    lead = client("other", "lead")
    with pytest.raises(Invalid):
        lead.commit(first, actor="lead")
    oid = "a" * 32
    with operation(oid):
        result = lead.commit(token, actor="lead")
        with pytest.raises(Invalid):
            lead.commit(token, actor="lead")
    assert result["plan"]["reviewer"] == "other"
    assert lead.receipt(oid)["outcome"] == "done"
    assert lead.inspect()["snapshot"] == {"hub": 27, "store": 16}


def test_failure_and_unknown(tmp_path, monkeypatch):
    class Fault(Inventory):
        def write(self, db, changes):
            super().write(db, changes)
            raise sqlite3.OperationalError("private-data")

    e = Engine(tmp_path / "stock", Fault())
    with operation("b" * 32), pytest.raises(Invalid, match="b" * 32):
        e.submit(0, transfer("hub", "store", 12))
    assert e.receipt("b" * 32)["outcome"] == "failed"
    assert "private-data" not in str(e.inspect())

    def offline(*args, **kwargs):
        raise sqlite3.OperationalError("offline")

    with monkeypatch.context() as m:
        m.setattr(sqlite3, "connect", offline)
        with operation("c" * 32), pytest.raises(Invalid, match="結果不明.*" + "c" * 32):
            e.submit(1, transfer("hub", "store", 12))
    assert e.receipt("c" * 32)["outcome"] == "unknown"


def test_permission_is_not_generated(tmp_path):
    desk = Desk(tmp_path / "desk", lambda context: ANSWER)
    plan = assist(desk, "30分遅らせて、会場は絶対に変更しないで", online=True)["plan"]
    assert plan["state"] == "blocked" and not plan["effect"]
    assert plan["trace"]["priority"] == "ask"
    assert plan["changes"]["orbit"]["room"] == "B"


@pytest.mark.parametrize("answer", [dict(room="A"), dict(start="15:00")])
def test_direct_outside_limits(tmp_path, answer):
    desk = Desk(tmp_path / "desk", lambda context: ANSWER | answer)
    with pytest.raises(Invalid, match="許可範囲外"):
        assist(desk, online=True)
    assert not desk.handle()["plan"]
