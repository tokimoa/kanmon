"""Timetable transport facade. Workflow and persistence live in kanmon.core."""

from dataclasses import asdict
from copy import deepcopy
from threading import Lock

from kanmon.advisor import validate_preference
from kanmon.core import Draft, Engine, Invalid
from .chain import interpret_goal, plan_chain
from .agent import plan_move, provider
from .intent import suffix, preflight, extract
from .domain import Timetable, rows, slots
from .batch import search
from .planning import interpret, parse, dump, clock, minutes
from .venue import ROOMS, TALKS, AVAILABILITY


def fixed_yaml(plan, contract):
    import json

    metadata = dict(
        sequence=plan["sequence"],
        request=plan["request"],
        issued=plan.get("issue_id", "legacy"),
        source=plan.get("source", "planner"),
    )
    return suffix(contract) + "provenance: " + json.dumps(metadata, ensure_ascii=False) + "\n"


def present(plan):
    if not plan or "document" not in plan:
        return plan
    result = plan.copy()
    result["yaml"] = result.pop("document")
    details = result.pop("details", {})
    result.pop("grant", None)
    for field in (
        "chain",
        "permissions",
        "trace",
        "batch",
        "manual",
        "changed_from",
        "changed_version",
        "renewed",
    ):
        if field in details:
            result[field] = details[field]
    if "contract" in details:
        result["contract"] = details["contract"]

        result["yaml"] += fixed_yaml(plan, details["contract"])
        result["question_text"] = details.get("question_text", "")
        result["candidates"] = details.get("candidates", {})
    return result


def edit_document(state, previous, text, details_policy):
    if not previous:
        raise Invalid("編集対象がありません。")
    details = previous["details"]
    contract = details.get("contract")
    if not contract:
        return Draft(previous["scope"], text, previous["request"])
    locked = fixed_yaml(previous, contract).rstrip()
    if not text.rstrip().endswith("\n" + locked):
        raise Invalid("依頼と委任条件は固定です。保存した版の moves だけを編集してください。")
    moves = text.rstrip().removesuffix(locked)
    scope = previous["scope"]
    changes = parse(moves, scope)
    doc = dump(changes)
    if rows(changes) == previous["changes"]:
        return Draft(scope, doc, previous["request"], details=details)
    why = []
    info = contract["intent"]
    if previous.get("selection") or details.get("changed_from"):
        details["changed_from"] = (
            previous["changes"] if previous.get("selection") else details["changed_from"]
        )
        if previous.get("selection"):
            details["changed_version"] = previous["sequence"]
        why.append("前回の回答から変更")
    details.pop("permissions", None)
    if "batch" not in details and "chain" not in details:
        delta = abs(changes[scope[0]].start - minutes(info["requested_start"]))
        if contract["delegation"]["search"] == "room" and delta > 30:
            why.append(f"希望から{delta}分離れ、自動探索の前後30分を超えます")
    info.pop("answer", None)
    details.pop("candidates", None)
    details.pop("question_text", None)
    if "trace" in details:
        details["trace"]["options"] = {}
        details["trace"]["contract"] = contract
    if "batch" in details:
        details["batch"]["options"] = []
        details["batch"]["priority"] = "manual"
    details["manual"] = True
    options = {}
    from .rules import gate

    if why and not gate(slots(state), changes, details_policy)[0]:
        options = {"confirm": doc}
        details["question_text"] = "。".join(why) + "。この手修正で試行しますか？"
        details["candidates"] = {"confirm": rows(changes)[scope[0]]}
    return Draft(scope, doc, previous["request"], options, details)


FIELDS = {
    "rerank": {"metric"},
    "retime": {"start"},
    "permit": {"choice"},
    "chain": {"key", "text", "online", "allowed", "limit"},
    "restore": set(),
    "commit": set(),
    "dismiss": set(),
    "edit": {"text"},
    "answer": {"priority"},
    "batch": {"keys", "shift", "priority"},
    "suggest": {"key", "text"},
    "assist": {"key", "text", "online"},
}


class Desk:
    def __init__(self, path, model=None, policy=None):
        self.model = model
        self.planning = Lock()
        self.domain = Timetable(policy)
        self.engine = Engine(path, self.domain, require_context=True)
        self.path = self.engine.path
        self.transaction = self.engine.transaction

    @property
    def policy(self):
        return self.domain.policy

    @policy.setter
    def policy(self, value):
        self.domain.policy = value

    def view(self, result):
        for item in result["log"]:
            item["plan"] = present(item["plan"])
        return dict(
            token=result["token"],
            operation_id=result["operation_id"],
            plan=present(result["plan"]),
            log=result["log"],
            board=result["snapshot"],
            rooms=rows(ROOMS),
            talks=rows(TALKS),
            availability=AVAILABILITY,
            online=self.model is not None,
            provider=provider(self.model),
            policy=asdict(self.policy),
        )

    def agent_view(self, result):
        return dict(
            revision=result["revision"],
            board=result["snapshot"],
            plan=present(result["plan"]),
            rooms=rows(ROOMS),
            talks=rows(TALKS),
            policy=asdict(self.policy),
            operation_id=result["operation_id"],
        )

    def group(self, keys, shift, priority, constraints=None):
        def build(state, previous):
            changes, summary = search(
                slots(state), keys, shift, priority, self.policy, constraints
            )
            request = f"{len(keys)}枠を{abs(shift)}分" + ("遅らせる" if shift > 0 else "早める")
            contract = summary.pop("contract")
            options = {o["mode"]: o["yaml"] for o in summary["options"]}
            return Draft(
                list(changes),
                dump(changes),
                request,
                options,
                dict(
                    batch=summary,
                    contract=contract,
                    intent=rows(parse(summary["requested"], list(changes))),
                ),
                grant=dict(contract=contract, reason="compare_schedules"),
            )

        return build

    def submit(self, revision, **fields):
        if fields.keys() - {"constraints"} == FIELDS["batch"]:
            build = self.group(**fields)
            event = "batch"
        elif fields.keys() == {"keys_yaml", "text"}:
            event = "draft"

            def build(state, previous):
                keys = fields["keys_yaml"]
                if not isinstance(keys, list) or not 1 <= len(keys) <= 4:
                    raise Invalid("対象を確認してください。")
                return Draft(keys, fields["text"], "MCP · YAML")
        else:
            return self.engine.deny("draft", "agent", "入力項目を確認してください。")
        return self.agent_view(self.engine.submit(revision, build, event=event))

    def prepare(self, payload):
        text, key = payload["text"], payload["key"]
        if not text.strip() or not isinstance(key, str) or key not in TALKS:
            raise Invalid("対象と依頼文を確認してください。")
        if type(payload["online"]) is not bool or payload["online"] and not self.model:
            raise Invalid("モデル接続が無効です。")
        view = self.engine.inspect()
        if payload["token"] != view["token"]:
            raise Invalid("再読み込みしてください。")
        previous = view["plan"]
        board = slots(view["snapshot"])
        current = board
        active = previous and previous["state"] != "done"
        if active and previous:
            if not previous.get("issue_id"):
                raise Invalid("旧版の案です。取り下げてから再提案してください。")
            if (
                previous["scope"] != [key]
                or previous["base"] != view["snapshot"]
                or previous["state"] == "question"
            ):
                raise Invalid("この案の対象は変更できません。")
            current = board | parse(previous["document"], [key])
        if payload["action"] == "chain":
            if (
                active
                or type(payload["allowed"]) is not int
                or payload["allowed"] not in (0, 15, 30)
                or type(payload["limit"]) is not int
                or payload["limit"] not in (15, 30, 45, 60)
            ):
                raise Invalid("新しい案と枠別の上限を確認してください。")
            client = self.model if payload["online"] else None
            for field in ("third", "earlier"):
                if type(payload.get(field, 0)) is not int or payload.get(field, 0) not in (
                    0,
                    15,
                    30,
                ):
                    raise Invalid("枠別の上限を確認してください。")
            pref = payload.get("preference", "")
            validate_preference(pref)
            start, requested, unverified, third_request = interpret_goal(board, key, text, client)
            proposal = plan_chain(
                view["snapshot"],
                key,
                text,
                start=start,
                requested=requested,
                allowed=payload["allowed"],
                primary_limit=payload["limit"],
                policy=self.policy,
                unverified=unverified,
                third_request=third_request,
                third=payload.get("third", 0),
                earlier=payload.get("earlier", 0),
                preference=pref,
                model=client,
            )
            if proposal.source == "model":
                from dataclasses import replace

                proposal = replace(proposal, source=provider(client))

            def build_chain(state, old):
                if state != view["snapshot"]:
                    raise Invalid("時間割が更新されました。")
                return proposal

            return self.engine.propose, build_chain
        if active and previous and "chain" in previous["details"]:
            raise Invalid("新しい案で依頼してください。")
        explicit = "limits" in payload
        limits = payload.get("limits", dict(allow_room=False, limit=30, flex=False))
        if (
            not isinstance(limits, dict)
            or set(limits) != {"allow_room", "limit", "flex"}
            or type(limits["allow_room"]) is not bool
            or type(limits["flex"]) is not bool
            or type(limits["limit"]) is not int
            or limits["limit"] not in (0, 15, 30, 45, 60)
        ):
            raise Invalid("許可範囲を確認してください。")
        if not explicit and not payload["online"]:
            # Offline compatibility: derive only permissions in a recognized command.
            intent = extract(preflight(text, key), board[key], current[key])
            if intent:
                limits = dict(
                    allow_room=intent.target.room != current[key].room or intent.policy == "time",
                    limit=max(30, abs(intent.target.start - current[key].start)),
                    flex=intent.policy in ("room", "earliest"),
                )
        if payload.get("renew") and (not explicit or not active):
            raise Invalid("再委任には現在案と新しい条件が必要です。")
        prior = (
            previous.get("grant", previous["details"]).get("contract")
            if previous and active and not payload.get("renew")
            else None
        )
        use_model = payload["online"] and not (
            (payload.get("auto") or getattr(self.model, "hybrid", False) is True)
            and extract(preflight(text, key), board[key], current[key]) is not None
        )
        changes, trace = plan_move(
            board,
            key,
            current,
            text,
            self.model if use_model else None,
            self.policy,
            prior=prior,
            recover=payload.get("auto", False),
            **limits,
        )

        def build(state, old):
            if state != view["snapshot"]:
                raise Invalid("提案中に時間割が更新されました。")
            return Draft(
                [key],
                dump(changes),
                text,
                source=trace["source"],
                grant=dict(
                    contract=deepcopy(trace["contract"]),
                    reason="confirm_move"
                    if "accept" in trace["options"]
                    else "conflict"
                    if trace["issues"]
                    else "movement",
                ),
                options=trace["options"],
                details=dict(
                    permissions=trace.get("permissions", {}),
                    renewed=payload.get("renew", False),
                    trace=trace,
                    intent=rows(parse(trace["requested"], [key])),
                    contract=trace["contract"],
                    question_text=trace["question"],
                    candidates={
                        name: rows(parse(doc, [key]))[key]
                        for name, doc in trace["options"].items()
                    },
                ),
            )

        return self.engine.redelegate if active else self.engine.propose, build

    def assist(self, payload):
        with self.engine.reserve():
            return self._assist(payload)

    def _assist(self, payload):
        if not self.planning.acquire(blocking=False):
            return self.engine.deny("assist", "planner", "すでに提案を作成中です。")
        try:
            try:
                operation, build = self.prepare(payload)
            except Invalid as exc:
                name = provider(self.model if payload.get("online") else None)
                return self.engine.deny("assist", "planner", f"{name} · {exc}")
            return operation(payload["token"], build, event="assist")
        finally:
            self.planning.release()

    def handle(self, payload=None):
        if payload is None:
            return self.view(self.engine.inspect())
        action, actor = payload.get("action"), payload.get("actor")
        if (
            not isinstance(action, str)
            or action not in FIELDS
            or payload.keys()
            != FIELDS[action]
            | {"token", "action", "actor"}
            | (
                payload.keys()
                & (
                    {"limits", "renew", "auto"}
                    if action == "assist"
                    else {"third", "earlier", "preference"}
                    if action == "chain"
                    else {"constraints"}
                    if action == "batch"
                    else set()
                )
            )
            or "auto" in payload
            and type(payload["auto"]) is not bool
            or "renew" in payload
            and type(payload["renew"]) is not bool
        ):
            return self.engine.deny(action, actor, "入力項目を確認してください。")
        if actor != "planner" and not (actor == "lead" and action == "commit"):
            return self.engine.deny(action, actor, "操作権限がありません。")
        token = payload["token"]
        text = payload.get("text")
        if "text" in payload and (
            not isinstance(text, str)
            or not 0 < len(text) <= (16384 if action == "edit" else 1024)
        ):
            return self.engine.deny(action, actor, "依頼は1〜1024文字、編集は1〜16384文字です。")
        if action == "commit":
            result = self.engine.commit(token, actor=actor)
        elif action == "rerank":

            def rerank(state, old):
                from .chain import COSTS

                metric = payload["metric"]
                chain = old["details"].get("chain", {}) if old else {}
                if (
                    not old
                    or old["state"] not in ("review", "ready")
                    or state != old["base"]
                    or not isinstance(metric, str)
                    or metric not in COSTS
                    or chain.get("unverified", True)
                    or not chain.get("comparison", {}).get("metric")
                ):
                    raise Invalid("現在の比較から優先条件を選んでください。")
                contract = old["grant"]["contract"]
                intent, delegation = contract["intent"], contract["delegation"]
                draft = plan_chain(
                    state,
                    intent["target"],
                    old["request"],
                    start=minutes(intent["requested_start"]),
                    requested=intent["next_limit"],
                    allowed=delegation["next_limit"],
                    primary_limit=delegation["primary_limit"],
                    policy=self.policy,
                    third_request=intent["third_limit"],
                    third=delegation["third_limit"],
                    earlier=delegation["earlier"],
                    preference=COSTS[metric],
                )
                if (
                    draft.details["chain"]["comparison"].get("plans")
                    != chain["comparison"]["plans"]
                ):
                    raise Invalid("候補が変わりました。新しい案を作成してください。")
                draft.details["chain"]["previous_preference"] = intent["preference"]
                return draft

            result = self.engine.redelegate(token, rerank, event="rerank")
        elif action == "retime":

            def retry(state, old):
                new_start = payload["start"]
                if (
                    not old
                    or old["state"] != "blocked"
                    or new_start not in old["details"].get("chain", {}).get("alternatives", [])
                ):
                    raise Invalid("表示中の候補から選んでください。")
                target_key = old["scope"][0]
                primary_limit = old["grant"]["contract"]["delegation"]["primary_limit"]
                return plan_chain(
                    state,
                    target_key,
                    f"同室でこの枠のみ {new_start} 開始に変更",
                    start=minutes(new_start),
                    requested=0,
                    allowed=0,
                    primary_limit=primary_limit,
                    policy=self.policy,
                )

            result = self.engine.redelegate(token, retry, event="retime")
        elif action == "permit":
            result = self.engine.permit(token, payload["choice"])
        elif action == "restore":
            result = self.engine.restore(token)
        elif action == "dismiss":
            result = self.engine.dismiss(token)
        elif action == "edit":
            result = self.engine.revise(
                token, lambda base, old: edit_document(base, old, text, self.policy)
            )
        elif action in ("assist", "chain"):
            result = self.assist(payload)
        elif action == "batch":
            result = self.engine.propose(
                token,
                self.group(
                    payload["keys"],
                    payload["shift"],
                    payload["priority"],
                    payload.get("constraints"),
                ),
                event=action,
            )
        elif action == "answer":

            def rebuild(state, previous):
                details = previous["details"]
                name = payload["priority"]
                doc = previous["options"][name]
                if "chain" in details:
                    details["contract"]["intent"]["answer"] = name
                elif "batch" in details:
                    details["batch"]["priority"] = name
                    details["batch"]["options"] = []
                    if "contract" in details:
                        details["contract"]["intent"]["answer"] = name
                else:
                    selected = details["candidates"][name]
                    details["contract"]["intent"]["answer"] = (
                        f"{selected['room']} {clock(selected['start'])}"
                    )
                return Draft(previous["scope"], doc, previous["request"], details=details)

            result = self.engine.answer(token, payload["priority"], rebuild)
        else:

            def suggest(state, previous):
                key = payload["key"]
                if not isinstance(key, str):
                    raise Invalid("対象を選んでください。")
                changes = interpret(text, key, slots(state))
                return Draft(list(changes), dump(changes), text)

            result = self.engine.propose(token, suggest, event="suggest")
        return self.view(result)
