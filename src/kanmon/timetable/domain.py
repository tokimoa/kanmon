"""Translate a timetable into the public Kanmon contract."""

from dataclasses import asdict
import json

from kanmon.core import Decision, Invalid
from .planning import parse, validate_shape
from .policy import Policy
from .rules import gate, alternatives
from .venue import Slot, INITIAL


def rows(items):
    return {k: asdict(v) for k, v in items.items()}


def slots(state):
    return {k: Slot(**v) for k, v in state.items()}


class Timetable:
    identity = "kite-v1"

    def __init__(self, policy=None):
        self.policy = policy

    def adopt_legacy(self, db):
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='slots'"
        ).fetchone():
            raise Invalid("時間割の領域ではありません。")
        if set(self.snapshot(db)) != set(INITIAL):
            raise Invalid("時間割の構成が異なります。")
        plan = json.loads(db.execute("SELECT proposal FROM desk").fetchone()[0])
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
        ).fetchone():
            db.execute(
                "CREATE TABLE settings(id INTEGER PRIMARY KEY CHECK(id=1),rules TEXT NOT NULL)"
            )
            db.execute("INSERT INTO settings VALUES(1,?)", (json.dumps(asdict(Policy())),))
        if plan:
            plan["document"] = plan.pop("yaml")
            plan["options"] = {
                o["mode"]: o["yaml"] for o in plan.get("batch", {}).get("options", [])
            }
            plan["details"] = {k: plan.pop(k) for k in ("batch", "trace") if k in plan}
            plan.setdefault("reasons", ["告知済み"] if plan["review"] else [])
            db.execute("UPDATE desk SET proposal=?", (json.dumps(plan),))

    def initialize(self, db, new):
        db.execute(
            "CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1), rules TEXT NOT NULL)"
        )
        row = db.execute("SELECT rules FROM settings WHERE id=1").fetchone()
        if row:
            saved = Policy.parse(row[0])
            if self.policy is not None and saved != self.policy:
                raise Invalid("別のルールには新しい領域が必要です。")
            self.policy = saved
        else:
            if not new:
                raise Invalid("ルールの保存情報がありません。")
            self.policy = self.policy or Policy()
            db.execute("INSERT INTO settings VALUES(1,?)", (json.dumps(asdict(self.policy)),))
        if new:
            db.execute(
                "CREATE TABLE slots(id TEXT PRIMARY KEY, room TEXT NOT NULL, start INTEGER NOT NULL)"
            )
            db.executemany(
                "INSERT INTO slots VALUES(?,?,?)",
                [(k, x.room, x.start) for k, x in INITIAL.items()],
            )

    def snapshot(self, db):
        return {
            k: dict(room=r, start=t)
            for k, r, t in db.execute("SELECT id,room,start FROM slots ORDER BY id")
        }

    def evaluate(self, state, scope, document):
        if not all(k in INITIAL for k in scope) or len(document) > 1024:
            raise Invalid("対象と YAML を確認してください。")
        board = slots(state)
        changes = parse(document, scope)
        validate_shape(board, changes)
        issues, _ = gate(board, changes, self.policy)
        return Decision(
            rows(changes),
            issues,
            self.policy.reasons(board, changes),
            alternatives(board, changes, self.policy) if issues else [],
        )

    def validate_context(self, details, changes):
        from .intent import check_position

        contract = details.get("contract")
        if contract is None:
            return
        key = contract["intent"]["target"]
        if set(changes) != {key}:
            raise Invalid("委任された対象が異なります。")
        check_position(contract, Slot(**changes[key]))

    def write(self, db, changes):
        db.executemany(
            "UPDATE slots SET room=?,start=? WHERE id=?",
            [(v["room"], v["start"], k) for k, v in changes.items()],
        )
