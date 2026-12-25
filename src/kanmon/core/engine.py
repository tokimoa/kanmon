"""Transactional workflow for trusted adapters. Actors must be bound by the host."""

from contextlib import closing, contextmanager
from copy import deepcopy
import json
from pathlib import Path
import secrets
import sqlite3
from typing import Callable

from .contracts import Domain, Draft, Invalid, State

Builder = Callable[[State, dict | None], Draft]


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def check(domain, base, scope, document):
    if (
        not isinstance(scope, list)
        or not scope
        or not all(isinstance(k, str) and k for k in scope)
        or len(set(scope)) != len(scope)
        or not isinstance(document, str)
        or not document.strip()
    ):
        raise Invalid("対象と操作文書を確認してください。")
    result = domain.evaluate(deepcopy(base), scope.copy(), document)
    if not isinstance(result.changes, dict) or set(result.changes) != set(scope):
        raise Invalid("対象範囲が一致しません。")
    return result


def verified_write(domain, db, base, changes):
    expected = encode(base | changes)
    domain.write(db, deepcopy(changes))
    actual = domain.snapshot(db)
    if encode(actual) != expected:
        raise Invalid("書き込み結果が予定と一致しません。")
    return {k: actual[k] for k in changes}


def dryrun_plan(domain, db, base, changes):
    db.execute("SAVEPOINT preview")
    try:
        return verified_write(domain, db, base, changes)
    finally:
        db.execute("ROLLBACK TO preview")
        db.execute("RELEASE preview")


def propose(domain, db, base, draft, sequence, actor):
    decision = check(domain, base, draft.scope, draft.document)
    if not isinstance(draft.options, dict) or not all(
        isinstance(k, str) and k for k in draft.options
    ):
        raise Invalid("回答候補を確認してください。")
    if draft.options:
        for option in draft.options.values():
            if check(domain, base, draft.scope, option).issues:
                raise Invalid("回答候補に問題があります。")
        state = "question"
    elif decision.issues:
        state = "blocked"
    else:
        state = "review" if decision.reasons else "ready"
    effect = {}
    if state in ("review", "ready"):
        effect = dryrun_plan(domain, db, base, decision.changes)
    return dict(
        sequence=sequence,
        request=draft.request,
        owner=actor,
        scope=draft.scope,
        base=base,
        changes=decision.changes,
        document=draft.document,
        review=bool(decision.reasons),
        reasons=decision.reasons,
        issues=decision.issues,
        effect=effect,
        choices=decision.choices,
        options=draft.options,
        details=draft.details,
        state=state,
    )


def run_plan(domain, db, base, plan, actor):
    if plan["state"] not in ("ready", "review"):
        raise Invalid("この案は反映できません。")
    result = check(domain, base, plan["scope"], plan["document"])
    if (
        result.issues
        or encode(plan["changes"]) != encode(plan["effect"])
        or plan["state"] != ("review" if result.reasons else "ready")
        or encode(result.changes) != encode(plan["effect"])
        or result.reasons != plan["reasons"]
        or bool(result.reasons) != plan["review"]
    ):
        raise Invalid("条件が変わりました。再検証してください。")
    if result.reasons:
        if actor != "lead" or actor == plan["owner"]:
            raise Invalid("責任者の承認が必要です。")
    elif actor != "planner":
        raise Invalid("担当者が反映してください。")
    actual = verified_write(domain, db, base, result.changes)
    return dict(plan, state="done", actual=actual, approved_by=actor if result.reasons else None)


def record(db, action, actor, outcome, plan, note=""):
    db.execute(
        "INSERT INTO journal(action,actor,outcome,proposal,note) VALUES(?,?,?,?,?)",
        (action, actor, outcome, encode(plan), note),
    )


class Engine:
    """One active proposal per database. Model calls belong outside this class."""

    def __init__(self, path: str | Path, domain: Domain):
        if not isinstance(domain.identity, str) or not domain.identity.strip():
            raise Invalid("業務の識別子を指定してください。")
        self.domain = domain
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            tables = {
                row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if tables and not {"desk", "journal"} <= tables:
                raise Invalid("既存の別用途のDBは使用できません。")
            db.execute(
                "CREATE TABLE IF NOT EXISTS kanmon_domain(id INTEGER PRIMARY KEY CHECK(id=1), identity TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS desk(singleton INTEGER PRIMARY KEY CHECK(singleton=1), token TEXT NOT NULL, proposal TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP, action TEXT, actor TEXT, outcome TEXT, proposal TEXT, note TEXT)"
            )
            saved = db.execute("SELECT identity FROM kanmon_domain").fetchone()
            existing = db.execute("SELECT 1 FROM desk").fetchone()
            if saved and (saved[0] != domain.identity or not existing):
                raise Invalid("業務またはデータの版が異なります。")
            if not saved:
                if "kanmon_domain" in tables or (tables and not existing):
                    raise Invalid("管理情報が不完全です。")
                if existing:
                    migrate = getattr(domain, "adopt_legacy", None)
                    if not migrate:
                        raise Invalid("未識別の既存領域です。")
                    migrate(db)
                db.execute("INSERT INTO kanmon_domain VALUES(1,?)", (domain.identity,))
            domain.initialize(db, not existing)
            if not existing:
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

    def _view(self, db):
        token, raw = db.execute("SELECT token,proposal FROM desk").fetchone()
        log = [
            dict(id=i, stamp=t, action=a, actor=b, outcome=c, plan=json.loads(p), note=n)
            for i, t, a, b, c, p, n in db.execute(
                "SELECT * FROM journal ORDER BY id DESC LIMIT 50"
            )
        ]
        return dict(
            token=token,
            plan=json.loads(raw),
            snapshot=self.domain.snapshot(db),
            log=log,
            revision=log[0]["id"] if log else 0,
        )

    def inspect(self):
        with self.transaction() as db:
            return self._view(db)

    def last_change(self):
        with self.transaction() as db:
            return db.execute(
                "SELECT COALESCE(MAX(id),0) FROM journal WHERE outcome!='denied'"
            ).fetchone()[0]

    def deny(self, action, actor, message):
        with self.transaction() as db:
            record(
                db,
                action if isinstance(action, str) else "unknown",
                actor if isinstance(actor, str) else "unknown",
                "denied",
                None,
                message,
            )
        raise Invalid(message)

    def propose(self, token: str, draft: Draft | Builder, *, event="propose"):
        return self._operate("new", "planner", token, draft, event=event)

    def submit(self, revision: int, draft: Draft | Builder, *, event="draft"):
        """Agent capability: create a proposal only. Never update an active one."""
        return self._operate("new", "agent", revision, draft, event=event)

    def revise(self, token: str, document: str | Builder, *, event="edit"):
        def build(base, previous):
            if callable(document):
                return document(base, previous)
            return Draft(previous["scope"], document, previous["request"])

        return self._operate("edit", "planner", token, build, event=event)

    def answer(self, token: str, choice: str, rebuild: Builder | None = None):
        return self._operate("answer", "planner", token, rebuild, choice=choice)

    def dismiss(self, token: str):
        return self._operate("dismiss", "planner", token)

    def commit(self, token: str, *, actor: str):
        return self._operate("commit", actor, token)

    def _transition(self, db, action, actor, plan, draft, choice, seq):
        active = plan and plan["state"] != "done"
        if action == "new" and active:
            raise Invalid("現在の案を先に完了してください。")
        if action != "new" and not active:
            raise Invalid("有効な案がありません。")
        if action == "dismiss":
            return None
        base = self.domain.snapshot(db)
        if active and encode(base) != encode(plan["base"]):
            raise Invalid("元データが変更されました。")
        if action == "commit":
            return run_plan(self.domain, db, base, plan, actor)
        if action == "answer":
            if (
                plan["state"] != "question"
                or not isinstance(choice, str)
                or choice not in plan["options"]
            ):
                raise Invalid("回答を確認してください。")
            selected = plan["options"][choice]
            if draft is None:
                draft = Draft(plan["scope"], selected, plan["request"])
        elif active and plan["state"] == "question":
            raise Invalid("先に質問に回答してください。")
        if callable(draft):
            draft = draft(deepcopy(base), deepcopy(plan) if active else None)
        if not isinstance(draft, Draft):
            raise Invalid("提案の形式を確認してください。")
        if active and draft.scope != plan["scope"]:
            raise Invalid("対象は変更できません。")
        if action == "answer" and draft.document != selected:
            raise Invalid("候補が変更されました。")
        result = propose(self.domain, db, base, draft, seq, actor)
        if active:
            result["parent"] = plan["sequence"]
        return result

    def _operate(self, action, actor, version, draft=None, *, choice=None, event=None):
        error = None
        with self.transaction() as db:
            token, raw = db.execute("SELECT token,proposal FROM desk").fetchone()
            previous = json.loads(raw)
            rev = db.execute("SELECT COALESCE(MAX(id),0) FROM journal").fetchone()[0]
            db.execute("SAVEPOINT operation")
            try:
                if actor == "agent" and action == "new":
                    if type(version) is not int or version != rev:
                        raise Invalid("最新の状態を取得してください。")
                elif actor not in ("planner", "lead") or version != token:
                    raise Invalid("担当者と操作の版を確認してください。")
                plan = self._transition(db, action, actor, previous, draft, choice, rev + 1)
                db.execute(
                    "UPDATE desk SET token=?,proposal=?", (secrets.token_hex(16), encode(plan))
                )
                record(
                    db,
                    event or action,
                    actor,
                    plan["state"] if plan else "closed",
                    plan or previous,
                )
            except (Invalid, sqlite3.IntegrityError) as exc:
                db.execute("ROLLBACK TO operation")
                error = Invalid(
                    str(exc) if isinstance(exc, Invalid) else "DBが変更を拒否しました。"
                )
                record(
                    db,
                    event or action,
                    actor if isinstance(actor, str) else "unknown",
                    "denied",
                    previous,
                    str(error),
                )
            db.execute("RELEASE operation")
            result = self._view(db)
        if error:
            raise error
        return result
