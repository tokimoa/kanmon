"""Run from outside the package: python examples/priority.py"""

from sqlite3 import Connection
from pathlib import Path
from tempfile import TemporaryDirectory

from kanmon.core import Decision, Draft, Engine, Invalid, Session, State


class Tickets:
    identity = "tickets-v1"

    def initialize(self, db: Connection, new: bool) -> None:
        if new:
            db.execute("CREATE TABLE tickets(id TEXT PRIMARY KEY, priority TEXT NOT NULL)")
            db.execute("INSERT INTO tickets VALUES ('bug-7', 'normal')")

    def snapshot(self, db: Session) -> State:
        return dict(db.execute("SELECT id, priority FROM tickets"))

    def public_plan(self, plan: State) -> State:
        return {
            "effect": {"bug-7": plan["effect"]["bug-7"]} if plan["effect"] else {},
            "reasons": plan["reasons"],
        }

    def public_snapshot(self, state: State) -> State:
        return {"bug-7": state["bug-7"]}

    def evaluate(self, state: State, scope: list[str], document: str) -> Decision:
        if len(scope) != 1 or scope[0] not in state:
            raise Invalid("チケットを1件選んでください。")
        if document not in ("normal", "urgent") or state[scope[0]] == document:
            raise Invalid("変更先の優先度を確認してください。")
        reasons = ["緊急対応"] if document == "urgent" else []
        return Decision({scope[0]: document}, reasons=reasons)

    def write(self, db: Session, changes: State) -> None:
        for ticket, priority in changes.items():
            db.execute("UPDATE tickets SET priority=? WHERE id=?", (priority, ticket))


def main() -> None:
    with TemporaryDirectory() as directory:
        engine = Engine(Path(directory) / "example.sqlite", Tickets())
        draft = Draft(["bug-7"], "urgent", "緊急対応に変更")
        view = engine.submit(engine.inspect_agent()["revision"], draft)
        assert view["plan"] is not None
        print("現在", view["snapshot"])
        print("試行", view["plan"]["effect"])
        print("判定", view["plan"]["state"], view["plan"]["reasons"])


if __name__ == "__main__":
    main()
