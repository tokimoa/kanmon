"""Run from outside the package: python examples/priority.py"""

from pathlib import Path
from tempfile import TemporaryDirectory

from kanmon.core import Decision, Draft, Engine, Invalid


class Tickets:
    identity = "tickets-v1"

    def initialize(self, db, new):
        if new:
            db.execute("CREATE TABLE tickets(id TEXT PRIMARY KEY, priority TEXT NOT NULL)")
            db.execute("INSERT INTO tickets VALUES ('bug-7', 'normal')")

    def snapshot(self, db):
        return dict(db.execute("SELECT id, priority FROM tickets"))

    def evaluate(self, state, scope, document):
        if len(scope) != 1 or scope[0] not in state:
            raise Invalid("チケットを1件選んでください。")
        if document not in ("normal", "urgent") or state[scope[0]] == document:
            raise Invalid("変更先の優先度を確認してください。")
        reasons = ["緊急対応"] if document == "urgent" else []
        return Decision({scope[0]: document}, reasons=reasons)

    def write(self, db, changes):
        for ticket, priority in changes.items():
            db.execute("UPDATE tickets SET priority=? WHERE id=?", (priority, ticket))


def main():
    with TemporaryDirectory() as directory:
        engine = Engine(Path(directory) / "example.sqlite", Tickets())
        draft = Draft(["bug-7"], "urgent", "緊急対応に変更")
        view = engine.submit(engine.inspect()["revision"], draft)
        print("現在", view["snapshot"])
        print("試行", view["plan"]["effect"])
        print("判定", view["plan"]["state"], view["plan"]["reasons"])


if __name__ == "__main__":
    main()
