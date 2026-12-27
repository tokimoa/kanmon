"""A private note stays inside the adapter, including after a trial."""

from sqlite3 import Connection
from kanmon.core import Decision, Invalid, Session, State


class Support:
    identity = "sample-helpdesk"

    def initialize(self, db: Connection, new: bool) -> None:
        if new:
            db.execute("CREATE TABLE queue(label TEXT, internal TEXT)")
            db.execute("INSERT INTO queue VALUES('normal','fictional-note')")

    def snapshot(self, db: Session) -> State:
        row = db.execute("SELECT * FROM queue").fetchone()
        if row is None:
            raise Invalid("queue empty")
        label, internal = row
        return {"one": {"label": label, "internal": internal}}

    def public_snapshot(self, state: State) -> State:
        return {"one": {"label": state["one"]["label"]}}

    def public_plan(self, plan: State) -> State:
        return {"effect": self.public_snapshot(plan["effect"]) if plan["effect"] else {}}

    def evaluate(self, state: State, scope: list[str], document: str) -> Decision:
        if scope != ["one"] or document != "urgent":
            raise Invalid("unsupported")
        return Decision({"one": state["one"] | {"label": document}})

    def write(self, db: Session, changes: State) -> None:
        db.execute("UPDATE queue SET label=?", (changes["one"]["label"],))
