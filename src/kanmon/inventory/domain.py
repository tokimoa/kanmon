"""Stock conservation across two bins. Documents are JSON, not SQL."""

import json
import re

from kanmon.core import Decision, Draft, Invalid

BINS = {"倉庫": "hub", "店舗": "store"}
CAPACITY = {"hub": 80, "store": 20}
REVIEW = 10


def transfer(source: str, target: str, units: int) -> Draft:
    document = json.dumps({"from": source, "to": target, "units": units})
    return Draft([source, target], document, "在庫移動")


def request(text: str) -> Draft:
    match = re.fullmatch(
        r"(倉庫|店舗)から(倉庫|店舗)へ([1-9][0-9]{0,3})個(?:移動して)?。?", text.strip()
    )
    if not match:
        raise Invalid("例「倉庫から店舗へ12個」")
    draft = transfer(BINS[match[1]], BINS[match[2]], int(match[3]))
    return Draft(draft.scope, draft.document, text)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Invalid("重複したキーがあります。")
    return obj


class Inventory:
    identity = "inventory-v1"

    def initialize(self, db, new):
        if new:
            db.execute(
                "CREATE TABLE balances(bin TEXT PRIMARY KEY, units INTEGER NOT NULL CHECK(units>=0))"
            )
            db.executemany("INSERT INTO balances VALUES (?,?)", [("hub", 40), ("store", 3)])
        if set(self.snapshot(db)) != set(CAPACITY):
            raise Invalid("在庫データを確認してください。")

    def snapshot(self, db):
        return dict(db.execute("SELECT bin,units FROM balances ORDER BY bin"))

    def evaluate(self, state, scope, document):
        if len(scope) != 2 or len(document) > 1024:
            raise Invalid("出庫元・入庫先の2件と1024文字以内の文書を指定してください。")
        try:
            data = json.loads(document, object_pairs_hook=unique)
        except (json.JSONDecodeError, RecursionError):
            raise Invalid("JSON の形式を確認してください。") from None
        if (
            not isinstance(data, dict)
            or set(data) != {"from", "to", "units"}
            or [data["from"], data["to"]] != scope
            or not set(scope) <= CAPACITY.keys()
            or type(data["units"]) is not int
            or not 1 <= data["units"] <= 9999
        ):
            raise Invalid("出庫元・入庫先・数量を確認してください。")
        source, target = scope
        count = data["units"]
        projected = {source: state[source] - count, target: state[target] + count}
        issues = []
        if projected[source] < 0:
            issues.append(dict(code="shortage", message="出庫元の在庫が不足しています。"))
        if projected[target] > CAPACITY[target]:
            issues.append(dict(code="capacity", message="入庫先の上限を超えます。"))
        reasons = [f"{REVIEW}個以上の移動"] if count >= REVIEW else []
        return Decision(projected, issues, reasons)

    def restore_draft(self, draft, current):
        from dataclasses import replace

        old = draft.grant
        new = current["grant"]
        if (
            not old
            or old.get("goal") != new.get("goal")
            or any(
                old[k] != new[k] for k in ("source", "target", "balance", "minimum", "partial")
            )
        ):
            raise Invalid("委任条件が異なります。")
        return replace(
            draft,
            grant=old
            | dict(
                maximum=min(old["maximum"], new["maximum"]),
                reserve=max(old.get("reserve", 0), new.get("reserve", 0)),
            ),
        )

    def public_plan(self, plan):
        # This demo's operation documents and post-images contain public data only.
        return {
            key: plan[key]
            for key in ("scope", "document", "effect", "issues", "choices", "summary", "reasons")
            if key in plan
        }

    def public_snapshot(self, state):
        return {k: state[k] for k in CAPACITY}

    def prepare_edit(self, base, previous, draft):
        from dataclasses import replace

        grant = previous["grant"]
        if "goal" not in grant:
            return draft
        decision = self.evaluate(base, draft.scope, draft.document)
        remaining = grant["goal"] - decision.changes["store"]
        qty = decision.changes["store"] - base["store"]
        details = previous["details"] | dict(
            target=grant["goal"],
            remaining=remaining,
            proposed=qty,
            manual=True,
            comparison={},
            attempts=[],
        )
        confirm = (
            remaining > 0 and not grant["partial"] and decision.changes != previous["changes"]
        )
        return replace(
            draft,
            details=details,
            options={"accept": draft.document} if confirm else draft.options,
        )

    def validate_transition(self, base, scope, grant, changes):
        if "source" not in grant:
            return
        src, dst = scope
        n = base[src] - changes[src]
        if (
            scope != [grant["source"], grant["target"]]
            or grant["balance"] != base[src]
            or grant.get("destination_balance", base[dst]) != base[dst]
            or changes[dst] - base[dst] != n
            or changes[src] < grant.get("reserve", 0)
            or "goal" in grant
            and changes["store"] > grant["goal"]
        ):
            raise Invalid("委任された数量・経路または基準残高が異なります。")

    def validate_context(self, grant, changes):
        if not grant:
            return
        if "source" not in grant:
            raise Invalid("在庫の委任条件を確認してください。")
        count = grant["balance"] - changes[grant["source"]]
        if not grant["minimum"] <= count <= grant["maximum"]:
            raise Invalid("委任された数量の範囲外です。")

    def publish(self, grant, decision):
        return [], {
            k: grant[k]
            for k in ("source", "target", "minimum", "maximum", "reserve", "partial", "goal")
            if k in grant
        }

    def write(self, db, changes):
        for key, value in changes.items():
            db.execute("UPDATE balances SET units=? WHERE bin=?", (value, key))
