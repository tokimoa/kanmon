"""Shared behavior across independent applications, including legacy handoff."""

import json
import sqlite3
import subprocess
import sys

import pytest

from kanmon.core import Decision, Draft, Engine, Invalid
from kanmon.inventory import Inventory, transfer
from kanmon.timetable.domain import Timetable
from kanmon.timetable.desk import Desk

STOCK = transfer("hub", "store", 12)
MOVE = Draft(["orbit"], "moves:\n  - talk: orbit\n    room: A\n    start: '14:45'\n")
BOTH = [(Inventory, STOCK), (Timetable, MOVE)]


@pytest.mark.parametrize("domain,draft", BOTH)
def test_review_and_reopen(tmp_path, domain, draft):
    db = tmp_path / "work.sqlite"
    engine = Engine(db, domain())
    before = engine.inspect()
    exposed = engine.submit(before["revision"], draft)
    assert not {"token", "log"} & exposed.keys()
    proposed = engine.inspect()
    assert proposed["plan"]["state"] == "review"
    assert proposed["snapshot"] == before["snapshot"]
    assert proposed["plan"]["owner"] == "agent"
    for actor in ["planner", "agent"]:
        with pytest.raises(Invalid):
            engine.commit(proposed["token"], actor=actor)
    reopened = Engine(db, domain())
    final = reopened.commit(proposed["token"], actor="lead")
    assert final["plan"]["actual"] == proposed["plan"]["effect"]
    assert final["snapshot"] == before["snapshot"] | final["plan"]["actual"]
    with pytest.raises(Invalid):
        reopened.commit(proposed["token"], actor="lead")
    assert [e["outcome"] for e in reopened.inspect()["log"]] == [
        "denied",
        "done",
        "denied",
        "denied",
        "review",
    ]


@pytest.mark.parametrize("domain,draft", BOTH)
def test_revised_version(tmp_path, domain, draft):
    engine = Engine(tmp_path / "work", domain())
    old = engine.propose(engine.inspect()["token"], draft)
    new = engine.revise(old["token"], draft.document)
    assert new["plan"]["parent"] == old["plan"]["sequence"]
    with pytest.raises(Invalid):
        engine.commit(old["token"], actor="lead")
    with pytest.raises(Invalid):
        engine.revise(new["token"], lambda *_: Draft(["outside"], draft.document))
    assert engine.inspect()["plan"] == new["plan"]


@pytest.mark.parametrize("domain,draft", BOTH)
def test_domain_mismatch(tmp_path, domain, draft):
    engine = Engine(tmp_path / "work", domain())
    engine.submit(0, draft)
    pending = engine.inspect()
    with pytest.raises(Invalid):
        Engine(engine.path, Inventory() if domain is Timetable else Timetable())
    assert engine.inspect() == pending


def test_foreign_file(tmp_path):
    db = tmp_path / "other"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE other(id INTEGER)")
        with pytest.raises(Invalid):
            Engine(db, Inventory())
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [
            ("other",)
        ]
    conn.close()


def test_question_without_timetable(tmp_path):
    engine = Engine(tmp_path / "test", Inventory())
    small = transfer("hub", "store", 5)
    options = {"small": small.document, "large": STOCK.document}
    engine.submit(0, Draft(small.scope, small.document, options=options))
    view = engine.inspect()
    assert view["plan"]["state"] == "question" and view["plan"]["effect"] == {}
    with pytest.raises(Invalid):
        engine.answer(view["token"], "small", lambda *_: STOCK)
    with pytest.raises(Invalid):
        engine.commit(view["token"], actor="lead")
    engine = Engine(engine.path, Inventory())
    resumed = engine.answer(view["token"], "small")
    assert resumed["plan"]["state"] == "ready"
    assert resumed["snapshot"] == view["snapshot"]


def test_faulty_projection_is_rejected(tmp_path):
    class Bad(Inventory):
        def evaluate(self, *args):
            return Decision({"hub": 28, "store": 15, "extra": 0})

    engine = Engine(tmp_path / "test", Bad())
    with pytest.raises(Invalid):
        engine.submit(0, STOCK)
    assert not engine.inspect()["plan"]


def test_side_effect_outside_scope(tmp_path):
    class Faulty(Inventory):
        def snapshot(self, db):
            return super().snapshot(db) | {
                "other": db.execute("SELECT value FROM other").fetchone()[0]
            }

        def initialize(self, db, new):
            db.execute("CREATE TABLE other(value INTEGER)")
            db.execute("INSERT INTO other VALUES (0)")
            db.execute("CREATE TABLE balances(bin TEXT,units INTEGER)")
            db.executemany("INSERT INTO balances VALUES(?,?)", [("hub", 40), ("store", 3)])

        def write(self, db, changes):
            super().write(db, changes)
            db.execute("UPDATE other SET value=1")

    engine = Engine(tmp_path / "test", Faulty())
    before = engine.inspect()
    with pytest.raises(Invalid):
        engine.submit(0, STOCK)
    assert engine.inspect()["snapshot"] == before["snapshot"]


def test_upgrade_existing_question(tmp_path):
    d = Desk(tmp_path / "test")
    d.submit(0, keys=["grid", "orbit"], shift=30, priority="ask")
    waiting = d.handle()
    with d.transaction() as db:
        db.execute("DROP TABLE kanmon_domain")
        old = waiting["plan"].copy()
        old.pop("options")
        db.execute("UPDATE desk SET proposal=?", (json.dumps(old),))
        db.execute("UPDATE journal SET proposal=?", (json.dumps(old),))
    reopened = Desk(d.path)
    assert reopened.handle()["log"][0]["plan"] == old
    result = reopened.handle(
        dict(token=waiting["token"], action="answer", actor="planner", priority="room")
    )
    assert result["plan"]["state"] == "review"


def test_import_boundaries():
    for name, forbidden in [
        ("core", ["inventory", "timetable"]),
        ("inventory.cli", ["timetable"]),
        ("timetable.cli", ["inventory"]),
    ]:
        code = f"import sys,kanmon.{name}; assert not any('kanmon.'+n in sys.modules for n in {forbidden!r})"
        subprocess.run([sys.executable, "-I", "-c", code], check=True)
