"""Timetable transport facade. Workflow and persistence live in kanmon.core."""

from dataclasses import asdict
from threading import Lock

from kanmon.core import Draft, Engine, Invalid
from .agent import plan_move, provider
from .intent import suffix, check_position, preflight, extract
from .domain import Timetable, rows, slots
from .batch import search
from .planning import interpret, parse, dump, clock
from .venue import ROOMS, TALKS, AVAILABILITY, Slot


def permitted(contract, option):
    try:
        check_position(contract, Slot(option["room"], option["start"]))
        return True
    except Invalid:
        return False


def present(plan):
    if not plan or "document" not in plan:
        return plan
    result = plan.copy()
    result["yaml"] = result.pop("document")
    details = result.pop("details", {})
    for field in ("trace", "batch"):
        if field in details:
            result[field] = details[field]
    if "contract" in details:
        result["contract"] = details["contract"]
        contract = details["contract"]
        result["choices"] = [o for o in result["choices"] if permitted(contract, o)]
        result["yaml"] += suffix(details["contract"])
        result["question_text"] = details.get("question_text", "")
        result["candidates"] = details.get("candidates", {})
    return result


def edit_document(state, previous, text):
    if not previous:
        raise Invalid("編集対象がありません。")
    details = previous["details"]
    contract = details.get("contract")
    if not contract:
        return Draft(previous["scope"], text, previous["request"])
    locked = suffix(contract).rstrip()
    if not text.rstrip().endswith("\n" + locked):
        raise Invalid("依頼と委任条件は固定です。保存した版の moves だけを編集してください。")
    moves = text.rstrip().removesuffix(locked)
    key = previous["scope"][0]
    slot = parse(moves, [key])[key]
    check_position(contract, slot)
    return Draft([key], dump({key: slot}), previous["request"], details=details)


FIELDS = {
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
        self.engine = Engine(path, self.domain)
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

    def group(self, keys, shift, priority):
        def build(state, previous):
            changes, summary = search(slots(state), keys, shift, priority, self.policy)
            request = f"{len(keys)}枠を{abs(shift)}分" + ("遅らせる" if shift > 0 else "早める")
            options = {o["mode"]: o["yaml"] for o in summary["options"]}
            return Draft(
                list(changes),
                dump(changes),
                request,
                options,
                dict(batch=summary, intent=rows(parse(summary["requested"], list(changes)))),
            )

        return build

    def submit(self, revision, **fields):
        if fields.keys() == FIELDS["batch"]:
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
            if (
                previous["scope"] != [key]
                or previous["base"] != view["snapshot"]
                or previous["state"] == "question"
            ):
                raise Invalid("この案の対象は変更できません。")
            current = board | parse(previous["document"], [key])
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
        changes, trace = plan_move(
            board,
            key,
            current,
            text,
            self.model if payload["online"] else None,
            self.policy,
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
                options=trace["options"],
                details=dict(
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

        return self.engine.revise if active else self.engine.propose, build

    def assist(self, payload):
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
            | ({"limits"} if action == "assist" and "limits" in payload else set())
        ):
            return self.engine.deny(action, actor, "入力項目を確認してください。")
        if actor != "planner" and not (actor == "lead" and action == "commit"):
            return self.engine.deny(action, actor, "操作権限がありません。")
        token = payload["token"]
        text = payload.get("text")
        if "text" in payload and (not isinstance(text, str) or not 0 < len(text) <= 1024):
            return self.engine.deny(action, actor, "入力は1〜1024文字です。")
        if action == "commit":
            result = self.engine.commit(token, actor=actor)
        elif action == "dismiss":
            result = self.engine.dismiss(token)
        elif action == "edit":
            result = self.engine.revise(token, lambda base, old: edit_document(base, old, text))
        elif action == "assist":
            result = self.assist(payload)
        elif action == "batch":
            result = self.engine.propose(
                token,
                self.group(payload["keys"], payload["shift"], payload["priority"]),
                event=action,
            )
        elif action == "answer":

            def rebuild(state, previous):
                if "contract" in previous["details"]:
                    details = previous["details"]
                    selected = details["candidates"][payload["priority"]]

                    details["contract"]["intent"]["answer"] = (
                        f"{selected['room']} {clock(selected['start'])}"
                    )
                    return Draft(
                        previous["scope"],
                        previous["options"][payload["priority"]],
                        previous["request"],
                        details=details,
                    )
                batch = previous["details"]["batch"]
                return self.group(batch["keys"], batch["shift"], payload["priority"])(
                    state, previous
                )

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
