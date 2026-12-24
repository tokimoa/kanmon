"""Transaction boundary for a single local desk."""

import json
import secrets
import sqlite3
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


def run_plan(db, plan, board, actor):
    if plan["state"] not in ("ready", "review"):
        raise Invalid("この案は反映できません。")
    if plan["base"] != rows(board):
        raise Invalid("時間割が変更されました。")
    changes = parse(plan["yaml"], list(plan["scope"]))
    validate_shape(board, changes)
    issues, review = gate(board, changes)
    if issues or review != plan["review"] or plan["effect"] != rows(changes):
        raise Invalid("条件が変わりました。再調整してください。")
    if review and (actor != "lead" or actor == plan["owner"]):
        raise Invalid("告知済みの枠は運営責任者の承認が必要です。")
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


def propose(db, board, changes, text, sequence):
    validate_shape(board, changes)
    issues, review = gate(board, changes)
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
        issues=issues,
        effect=effect,
        choices=alternatives(board, changes) if issues else [],
        state="blocked" if issues else ("review" if review else "ready"),
    )


def record(db, action, actor, outcome, plan, note=""):
    db.execute(
        "INSERT INTO journal(action,actor,outcome,proposal,note) VALUES(?,?,?,?,?)",
        (action, actor, outcome, encode(plan), note),
    )


class Desk:
    def __init__(self, path):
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
        )

    def handle(self, payload=None):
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
                if not isinstance(actor, str) or actor not in ("planner", "lead"):
                    raise Invalid("操作権限がありません。")
                if action not in ("suggest", "edit", "commit", "dismiss"):
                    raise Invalid("不明な操作です。")
                allowed = {"token", "actor", "action"}
                if action == "suggest":
                    allowed.add("key")
                if action in ("suggest", "edit"):
                    allowed.add("text")
                if payload.keys() - allowed:
                    raise Invalid("余分な項目があります。")
                if token != payload.get("token"):
                    raise Invalid("別の操作で更新されました。再読み込みしてください。")
                if action != "commit" and actor != "planner":
                    raise Invalid("調整担当に戻ってください。")
                board = snapshot(db)
                active = plan and plan["state"] != "done"
                if action == "suggest" and active:
                    raise Invalid("現在の案を取り下げてください。")
                if action != "suggest" and not active:
                    raise Invalid("有効な調整案がありません。")
                if action in ("commit", "edit") and plan["base"] != rows(board):
                    raise Invalid("時間割が変わりました。再調整してください。")
                if action == "commit":
                    run_plan(db, plan, board, actor)
                elif action == "dismiss":
                    plan = None
                else:
                    text = payload.get("text")
                    if not isinstance(text, str) or not 0 < len(text) <= 1024:
                        raise Invalid("入力は1〜1024文字です。")
                    if action == "suggest":
                        key = payload.get("key")
                        if not isinstance(key, str):
                            raise Invalid("対象を選んでください。")
                        changes = interpret(text, key, board)
                    else:
                        changes = parse(text, plan["scope"])
                        text = plan["request"]
                    seq = db.execute("SELECT COALESCE(MAX(id),0)+1 FROM journal").fetchone()[0]
                    plan = propose(db, board, changes, text, seq)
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
