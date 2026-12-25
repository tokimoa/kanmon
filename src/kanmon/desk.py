"""Transaction boundary for a single local desk."""

import json
import secrets
import sqlite3
from threading import Lock
from .agent import plan_move
from .policy import Policy
from .batch import search
from dataclasses import asdict
from contextlib import closing, contextmanager
from pathlib import Path

from .planning import Invalid, interpret, dump, parse, validate_shape
from .rules import gate, alternatives
from .venue import INITIAL, ROOMS, TALKS, Slot, AVAILABILITY


def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def rows(board):
    return {k: asdict(v) for k, v in board.items()}


def snapshot(db):
    return {
        k: Slot(room, start)
        for k, room, start in db.execute("SELECT id,room,start FROM slots ORDER BY id")
    }


def write(db, changes):
    for key, slot in changes.items():
        db.execute("UPDATE slots SET room=?, start=? WHERE id=?", (slot.room, slot.start, key))
    return snapshot(db)


def dryrun_plan(db, board, changes):
    db.execute("SAVEPOINT preview")
    try:
        projected = write(db, changes)
        if projected != board | changes:
            raise Invalid("試行と予定が一致しません。")
        return rows({k: projected[k] for k in changes})
    finally:
        db.execute("ROLLBACK TO preview")
        db.execute("RELEASE preview")


def run_plan(db, plan, board, actor, policy=Policy()):
    if plan["state"] not in ("ready", "review"):
        raise Invalid("この案は反映できません。")
    if plan["base"] != rows(board):
        raise Invalid("時間割が変更されました。")
    changes = parse(plan["yaml"], list(plan["scope"]))
    validate_shape(board, changes)
    issues, review = gate(board, changes, policy)
    if issues or review != plan["review"] or plan["effect"] != rows(changes):
        raise Invalid("条件が変わりました。再調整してください。")
    if review and (actor != "lead" or actor == plan["owner"]):
        raise Invalid("運営責任者の承認が必要です。")
    if not review and actor != "planner":
        raise Invalid("調整担当が反映してください。")
    actual = write(db, changes)
    if actual != board | changes:
        raise Invalid("DBの照合に失敗しました。")
    plan.update(
        state="done",
        actual=rows({k: actual[k] for k in changes}),
        approved_by=actor if review else None,
    )


def propose(db, board, changes, text, sequence, policy=Policy()):
    validate_shape(board, changes)
    issues, review = gate(board, changes, policy)
    effect = {} if issues else dryrun_plan(db, board, changes)
    return dict(
        sequence=sequence,
        request=text,
        owner="planner",
        scope=list(changes),
        base=rows(board),
        changes=rows(changes),
        yaml=dump(changes),
        review=review,
        reasons=policy.reasons(board, changes),
        issues=issues,
        effect=effect,
        choices=alternatives(board, changes, policy) if issues else [],
        state="blocked" if issues else ("review" if review else "ready"),
    )


def record(db, action, actor, outcome, plan, note=""):
    db.execute(
        "INSERT INTO journal(action,actor,outcome,proposal,note) VALUES(?,?,?,?,?)",
        (action, actor, outcome, encode(plan), note),
    )


class Desk:
    def __init__(self, path, model=None, policy=None):
        self.model = model
        self.planning = Lock()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS slots(id TEXT PRIMARY KEY, room TEXT NOT NULL, start INTEGER NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS desk(singleton INTEGER PRIMARY KEY CHECK(singleton=1), token TEXT NOT NULL, proposal TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP, action TEXT, actor TEXT, outcome TEXT, proposal TEXT, note TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), rules TEXT NOT NULL)"
            )
            row = db.execute("SELECT rules FROM settings WHERE id=1").fetchone()
            if row:
                self.policy = Policy.parse(row[0])
                if policy is not None and self.policy != policy:
                    raise Invalid("別のルールには新しい領域が必要です。")
            else:
                if policy is not None and db.execute("SELECT 1 FROM desk").fetchone():
                    raise Invalid("新しい領域を指定してください。")
                self.policy = policy or Policy()
                db.execute("INSERT INTO settings VALUES(1,?)", (encode(asdict(self.policy)),))
            if not db.execute("SELECT 1 FROM desk").fetchone():
                db.executemany(
                    "INSERT INTO slots VALUES(?,?,?)",
                    [(k, x.room, x.start) for k, x in INITIAL.items()],
                )
                db.execute("INSERT INTO desk VALUES(1,?,'null')", (secrets.token_hex(16),))

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def view(self, db):
        token, raw = db.execute("SELECT token,proposal FROM desk").fetchone()
        entries = [
            dict(id=i, stamp=t, action=a, actor=b, outcome=c, plan=json.loads(p), note=n)
            for i, t, a, b, c, p, n in db.execute(
                "SELECT * FROM journal ORDER BY id DESC LIMIT 50"
            )
        ]
        return dict(
            token=token,
            plan=json.loads(raw),
            board=rows(snapshot(db)),
            rooms=rows(ROOMS),
            talks=rows(TALKS),
            log=entries,
            availability=AVAILABILITY,
            online=self.model is not None,
            policy=asdict(self.policy),
        )

    def prepare(self, payload):
        if (
            payload.keys() != {"action", "actor", "key", "token", "text", "online"}
            or payload["actor"] != "planner"
        ):
            raise Invalid("調整担当だけが提案を依頼できます。")
        text, key = payload["text"], payload["key"]
        if (
            not isinstance(text, str)
            or not 0 < len(text.strip()) <= 1024
            or not isinstance(key, str)
            or key not in TALKS
        ):
            raise Invalid("対象と依頼文を確認してください。")
        if type(payload["online"]) is not bool or payload["online"] and not self.model:
            raise Invalid("モデル接続が無効です。")
        with self.transaction() as db:
            token, raw = db.execute("SELECT token,proposal FROM desk").fetchone()
            board = snapshot(db)
        if token != payload["token"]:
            raise Invalid("再読み込みしてください。")
        previous = json.loads(raw)
        current = board
        if previous and previous["state"] != "done":
            if previous["scope"] != [key] or previous["base"] != rows(board):
                raise Invalid("この案の対象は変更できません。")
            current = board | parse(previous["yaml"], [key])
        changes, trace = plan_move(
            board, key, current, text, self.model if payload["online"] else None, self.policy
        )
        return board, changes, trace

    def handle(self, payload=None):
        if not payload or payload.get("action") != "assist":
            return self.apply(payload)
        if not self.planning.acquire(blocking=False):
            raise Invalid("すでに提案を作成中です。")
        try:
            try:
                prepared = self.prepare(payload)
            except Invalid as exc:
                with self.transaction() as db:
                    record(
                        db,
                        "assist",
                        "planner" if payload.get("actor") == "planner" else "unknown",
                        "denied",
                        None,
                        str(exc),
                    )
                raise
            return self.apply(payload, prepared)
        finally:
            self.planning.release()

    def submit(self, revision, **fields):
        """Only proposal operations can enter via this capability."""
        return self.apply(
            dict(
                fields,
                actor="agent",
                action="batch" if "keys" in fields else "draft",
                revision=revision,
            ),
            external=True,
        )

    def apply(self, payload, prepared=None, *, external=False):
        error = None
        with self.transaction() as db:
            if payload is None:
                return self.view(db)
            token, raw = db.execute("SELECT token,proposal FROM desk").fetchone()
            plan = json.loads(raw)
            action = payload.get("action")
            actor = payload.get("actor")
            db.execute("SAVEPOINT operation")
            try:
                if external:
                    if actor != "agent" or action not in ("batch", "draft"):
                        raise Invalid("提案のみ可能です。")
                    revision = db.execute("SELECT COALESCE(MAX(id),0) FROM journal").fetchone()[0]
                    if (
                        type(payload.get("revision")) is not int
                        or revision != payload["revision"]
                    ):
                        raise Invalid("時間割を再取得してください。")
                else:
                    if actor not in ("planner", "lead"):
                        raise Invalid("操作権限がありません。")
                    if (
                        action not in ("suggest", "edit", "commit", "dismiss", "batch", "answer")
                        and not prepared
                    ):
                        raise Invalid("不明な操作です。")
                    if token != payload.get("token"):
                        raise Invalid("別の操作で更新されました。再読み込みしてください。")
                    if action != "commit" and actor != "planner":
                        raise Invalid("調整担当に戻ってください。")
                fields = {
                    "suggest": {"key", "text"},
                    "edit": {"text"},
                    "batch": {"keys", "shift", "priority"},
                    "answer": {"priority"},
                    "draft": {"keys_yaml", "text"},
                }
                allowed = {"actor", "action", "revision" if external else "token"} | fields.get(
                    action, set()
                )
                if not prepared and payload.keys() != allowed:
                    raise Invalid("入力項目を確認してください。")
                board = snapshot(db)
                active = plan and plan["state"] != "done"
                if action in ("suggest", "batch", "draft") and active:
                    raise Invalid("現在の案を先に完了してください。")
                if action in ("commit", "dismiss", "edit", "answer") and not active:
                    raise Invalid("有効な調整案がありません。")
                if active and action != "dismiss" and plan["base"] != rows(board):
                    raise Invalid("時間割が変わりました。")
                if active and plan["state"] == "question" and action not in ("answer", "dismiss"):
                    raise Invalid("先に優先条件を選択してください。")
                seq = db.execute("SELECT COALESCE(MAX(id),0)+1 FROM journal").fetchone()[0]
                if action in ("batch", "answer"):
                    priority = payload["priority"]
                    if action == "answer":
                        if plan["state"] != "question" or priority not in ("time", "room"):
                            raise Invalid("回答を確認してください。")
                        keys = plan["batch"]["keys"]
                        shift = plan["batch"]["shift"]
                    else:
                        keys, shift = payload["keys"], payload["shift"]
                    changes, summary = search(board, keys, shift, priority, self.policy)
                    if action == "answer":
                        option = next(
                            x for x in plan["batch"]["options"] if x["mode"] == priority
                        )
                        if dump(changes) != option["yaml"]:
                            raise Invalid("候補が変更されました。")
                    request = f"{len(keys)}枠を{abs(shift)}分" + (
                        "遅らせる" if shift > 0 else "早める"
                    )
                    previous = plan
                    plan = propose(db, board, changes, request, seq, self.policy)
                    plan["batch"] = summary
                    plan["owner"] = actor
                    if action == "answer":
                        plan["parent"] = previous["sequence"]
                    if summary["options"]:
                        plan["state"] = "question"
                elif action == "draft":
                    keys = payload["keys_yaml"]
                    text = payload["text"]
                    if (
                        not isinstance(keys, list)
                        or not 1 <= len(keys) <= 4
                        or not all(isinstance(k, str) and k in TALKS for k in keys)
                        or len(set(keys)) != len(keys)
                        or not isinstance(text, str)
                        or len(text) > 1024
                    ):
                        raise Invalid("対象と YAML を確認してください。")
                    plan = propose(db, board, parse(text, keys), "MCP · YAML", seq, self.policy)
                    plan["owner"] = "agent"
                elif action == "commit":
                    run_plan(db, plan, board, actor, self.policy)
                elif action == "dismiss":
                    plan = None
                else:
                    text = payload.get("text")
                    if not isinstance(text, str) or not 0 < len(text) <= 1024:
                        raise Invalid("入力は1〜1024文字です。")
                    if prepared:
                        expected, changes, trace = prepared
                        if board != expected:
                            raise Invalid("提案中に時間割が更新されました。")
                    elif action == "suggest":
                        key = payload.get("key")
                        if not isinstance(key, str):
                            raise Invalid("対象を選んでください。")
                        changes = interpret(text, key, board)
                    else:
                        changes = parse(text, plan["scope"])
                        text = plan["request"]
                    prior = plan["sequence"] if active else None
                    plan = propose(db, board, changes, text, seq, self.policy)
                    if prior:
                        plan["parent"] = prior
                    if prepared:
                        plan["trace"] = trace
                db.execute(
                    "UPDATE desk SET token=?,proposal=?", (secrets.token_hex(16), encode(plan))
                )
                record(
                    db,
                    action,
                    actor,
                    plan["state"] if plan else "closed",
                    plan or json.loads(raw),
                )
            except (Invalid, sqlite3.IntegrityError) as exc:
                db.execute("ROLLBACK TO operation")
                error = Invalid(
                    str(exc) if isinstance(exc, Invalid) else "DBが変更を拒否しました。"
                )
                record(
                    db,
                    action if isinstance(action, str) else "invalid",
                    actor if isinstance(actor, str) else "unknown",
                    "denied",
                    json.loads(raw),
                    str(error),
                )
            db.execute("RELEASE operation")
            result = self.view(db)
        if error:
            raise error
        return result
