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
            if "contract" in plan:
                from .intent import suffix

                contract = plan.pop("contract")
                locked = suffix(contract)
                if "issue_id" in plan:
                    from .desk import fixed_yaml

                    locked = fixed_yaml(plan, contract)
                if not plan["document"].endswith(locked):
                    raise Invalid("旧版の委任条件が一致しません。")
                plan["document"] = plan["document"].removesuffix(locked)
                plan["details"]["contract"] = contract
                plan["grant"] = {"contract": contract}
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

    def public_plan(self, plan):
        # This demo's operation documents and post-images contain public data only.
        return {
            key: plan[key]
            for key in ("scope", "document", "effect", "issues", "choices", "summary", "reasons")
            if key in plan
        }

    def public_snapshot(self, state):
        return {k: dict(room=state[k]["room"], start=state[k]["start"]) for k in INITIAL}

    def allow_reselection(self, previous, draft):
        from .planning import parse

        chain = previous["details"].get("chain", {})
        comparison = chain.get("comparison", {})
        before = previous.get("grant", {}).get("contract", {})
        after = (draft.grant or {}).get("contract", {})
        if (
            chain.get("unverified", True)
            or not comparison.get("metric")
            or previous["state"] not in ("ready", "review")
            or before.get("delegation") != after.get("delegation")
            or not draft.scope
            or draft.scope[0] != previous["scope"][0]
            or not after
            or not before
        ):
            return False
        proposed = rows(parse(draft.document, draft.scope))
        return proposed in comparison["plans"] and proposed == after["constraints"]["targets"]

    def permit(self, state, previous, choice):
        from .chain import permit_chain
        from .planning import dump, clock
        from kanmon.core import Draft

        details = previous["details"]
        if "chain" in details:
            return permit_chain(state, previous, choice, self.policy)
        contract = details["contract"]
        k = previous["scope"][0]
        dest = details.pop("permissions")[choice]
        contract["delegation"]["allow_room"] = dest["room"] != state[k]["room"]
        contract["delegation"]["required_room"] = dest["room"]
        contract["delegation"]["minimum"] = contract["delegation"]["maximum"] = dest["start"]
        contract["intent"]["answer"] = dest["room"] + " " + clock(dest["start"])
        details["trace"].pop("permissions", None)
        details["trace"]["contract"] = contract
        details["candidates"] = {choice: dest}
        return Draft(
            [k],
            dump({k: Slot(**dest)}),
            previous["request"],
            details=details,
            grant=dict(contract=contract, reason="human_choice"),
        )

    def public_options(self, offered):
        return [next(iter(o.values())) if len(o) == 1 else {"destinations": o} for o in offered]

    def restore_draft(self, draft, current):
        from dataclasses import replace
        from copy import deepcopy
        from .intent import inherit

        contract = current["grant"].get("contract")
        if not contract or "targets" in contract["constraints"]:
            raise Invalid("固定条件が変わりました。")
        details = draft.details
        old = details.get("contract")
        if not old:
            old = deepcopy(contract)
            details["contract"] = old
        else:
            inherit(old, contract)
        if "trace" in details:
            details["trace"]["contract"] = old
        return replace(draft, grant={"contract": deepcopy(old)})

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

    def verify_display(self, grant, details):
        def fixed(data):
            return {
                k: v
                for k, v in data.get("contract", {}).get("intent", {}).items()
                if k != "answer"
            }

        if fixed(grant) != fixed(details):
            raise Invalid("依頼の表示が一致しません。")
        for section in ("constraints", "delegation"):
            if grant.get("contract", {}).get(section) != details.get("contract", {}).get(section):
                raise Invalid("許可範囲外です。表示と委任条件が異なります。")

    def publish(self, grant, decision):
        from .intent import check_position

        contract = grant.get("contract")
        if not contract:
            return decision.choices, {}
        safe = []
        for opt in [] if "targets" in contract["constraints"] else decision.choices:
            try:
                check_position(contract, Slot(opt["room"], opt["start"]))
                safe.append(opt)
            except Invalid:
                pass
        return safe, dict(
            reason=grant.get("reason", "constraints"),
            constraints=contract["constraints"],
            delegation=contract["delegation"],
            requested={
                k: v
                for k, v in contract["intent"].items()
                if k in ("requested_room", "requested_start", "priority", "target")
            },
        )

    def validate_context(self, details, changes):
        from .intent import check_position

        contract = details.get("contract")
        if contract is None:
            return
        if "targets" in contract["constraints"]:
            from .batch import check_group

            return check_group(contract, slots(changes))
        key = contract["intent"]["target"]
        if set(changes) != {key}:
            raise Invalid("委任された対象が異なります。")
        check_position(contract, Slot(**changes[key]))

    def write(self, db, changes):
        db.executemany(
            "UPDATE slots SET room=?,start=? WHERE id=?",
            [(v["room"], v["start"], k) for k, v in changes.items()],
        )
