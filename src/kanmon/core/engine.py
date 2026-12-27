"""Transactional workflow for trusted adapters. Actors must be bound by the host."""

from contextlib import closing, contextmanager
from dataclasses import replace
from copy import deepcopy
import json
from pathlib import Path
import secrets
from hashlib import sha256
import sqlite3
from typing import Callable, Any, NoReturn
from collections.abc import Iterator
from contextvars import ContextVar
import re
from .storage import connect, restricted, rehearsal
from .contracts import (
    Domain,
    Snapshot,
    Draft,
    Invalid,
    State,
    AgentPlan,
    Entry,
    AgentView,
    View,
    Plan,
    Principal,
    Status,
    Decision,
)

DB = sqlite3.Connection
_claim: ContextVar[str | None] = ContextVar("claim", default=None)
_request: ContextVar[str | None] = ContextVar("operation", default=None)


@contextmanager
def operation(identifier: str) -> Iterator[None]:
    if not re.fullmatch("[0-9a-f]{32}", identifier):
        raise Invalid("操作IDが不正です。")
    marker = _request.set(identifier)
    try:
        yield
    finally:
        _request.reset(marker)


def agent_view(view: View, domain: Domain) -> AgentView:
    plan = view["plan"]
    expose = getattr(domain, "public_plan", None)
    fields = expose(deepcopy(plan)) if plan and expose else {}
    safe = (
        AgentPlan(
            sequence=plan["sequence"],
            state=plan["state"],
            scope=fields.get("scope", []),
            document=fields.get("document", ""),
            issues=fields.get("issues", []),
            effect=fields.get("effect", {}),
            reasons=fields.get("reasons", []),
            choices=fields.get("choices", []),
            summary=fields.get("summary", {}),
        )
        if plan
        else None
    )
    return AgentView(
        revision=view["revision"],
        snapshot=getattr(domain, "public_snapshot", lambda state: {})(
            deepcopy(dict(view["snapshot"]))
        ),
        plan=safe,
        operation_id=view["operation_id"],
    )


Builder = Callable[[State, Plan | None], Draft]


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def check(domain: Domain, base: State, scope: list[str], document: str) -> Decision:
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


def read(domain: Domain, db: DB) -> State:
    with restricted(db) as session:
        return domain.snapshot(session)


def verified_write(domain: Domain, db: DB, base: State, changes: State) -> State:
    expected = encode(base | changes)
    with restricted(db, write=True) as session:
        domain.write(session, deepcopy(changes))
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise Invalid("外部キー制約を満たしていません。")
    actual = read(domain, db)
    if encode(actual) != expected:
        raise Invalid("書き込み結果が予定と一致しません。")
    return {k: actual[k] for k in changes}


def dryrun_plan(domain: Domain, path: Path, base: State, changes: State) -> State:
    with rehearsal(str(path)) as copy:
        if encode(read(domain, copy)) != encode(base):
            raise Invalid("試行元が一致しません。")
        return verified_write(domain, copy, base, changes)


def validate_context(
    domain: Domain, details: State, decision: Decision, base: State, scope: list[str]
) -> None:
    """Optional adapter invariant, checked before both rehearsal and execution."""
    validate_transition = getattr(domain, "validate_transition", None)
    if validate_transition:
        validate_transition(
            deepcopy(base), scope.copy(), deepcopy(details), deepcopy(decision.changes)
        )
    validate = getattr(domain, "validate_context", None)
    if validate is not None:
        validate(deepcopy(details), deepcopy(decision.changes))


def propose(
    domain: Domain, path: Path, base: State, draft: Draft, sequence: int, actor: str
) -> Plan:
    state: Status
    decision = check(domain, base, draft.scope, draft.document)
    grant = draft.details if draft.grant is None else draft.grant
    guarded = callable(getattr(domain, "validate_context", None))
    if draft.grant is not None and not guarded:
        raise Invalid("委任条件の検証が未設定です。")
    validate_context(domain, grant, decision, base, draft.scope)
    verify = getattr(domain, "verify_display", None)
    if verify:
        verify(deepcopy(grant), deepcopy(draft.details))
    publish = getattr(domain, "publish", None)
    choices, summary = (
        publish(deepcopy(grant), deepcopy(decision)) if publish else (decision.choices, {})
    )
    if not isinstance(draft.options, dict) or not all(
        isinstance(k, str) and k for k in draft.options
    ):
        raise Invalid("回答候補を確認してください。")
    if draft.options:
        summary = summary | {"waiting": "human", "option_count": len(draft.options)}
        offered = []
        for option in draft.options.values():
            candidate = check(domain, base, draft.scope, option)
            validate_context(domain, grant, candidate, base, draft.scope)
            if candidate.issues:
                raise Invalid("回答候補に問題があります。")
            offered.append(candidate.changes)
        project = getattr(domain, "public_options", None)
        choices = project(deepcopy(offered)) if project else []
        state = "question"
    elif decision.issues:
        state = "blocked"
    else:
        state = "review" if decision.reasons else "ready"
    effect = {}
    if state in ("review", "ready"):
        effect = dryrun_plan(domain, path, base, decision.changes)
    return Plan(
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
        choices=choices,
        summary=summary,
        grant=grant,
        guarded=guarded,
        transition_guarded=callable(getattr(domain, "validate_transition", None)),
        options=draft.options,
        details=draft.details,
        state=state,
    )


def run_plan(domain: Domain, db: DB, base: State, plan: Plan, actor: str, subject: str) -> Plan:
    if plan["state"] not in ("ready", "review"):
        raise Invalid("この案は反映できません。")
    result = check(domain, base, plan["scope"], plan["document"])

    if plan.get("guarded") and not callable(getattr(domain, "validate_context", None)):
        raise Invalid("委任条件の検証が未設定です。")
    validate_context(domain, plan.get("grant", plan["details"]), result, base, plan["scope"])
    if "grant" in plan:
        verify = getattr(domain, "verify_display", None)
        if verify:
            verify(deepcopy(plan["grant"]), deepcopy(plan["details"]))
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
        if (
            actor != "lead"
            or actor == plan["owner"]
            or subject in plan.get("authors", [])
            or not plan.get("authors")
        ):
            raise Invalid("責任者の承認が必要です。")
    elif actor != "planner":
        raise Invalid("担当者が反映してください。")
    actual = verified_write(domain, db, base, result.changes)
    plan["state"] = "done"
    plan["actual"] = actual
    plan["approved_by"] = actor if result.reasons else None
    plan["reviewer"] = subject
    return plan


def record(
    db: DB,
    action: str,
    actor: str,
    outcome: str,
    plan: Plan | None,
    note: str = "",
    *,
    subject: str = "",
    operation_id: str | None = None,
) -> None:
    db.execute(
        "INSERT INTO journal(action,actor,outcome,proposal,note,subject,operation_id) VALUES(?,?,?,?,?,?,?)",
        (
            action,
            actor,
            outcome,
            encode(plan),
            note,
            subject,
            operation_id or _request.get() or secrets.token_hex(16),
        ),
    )


class Engine:
    """One active proposal per database. Model calls belong outside this class."""

    def __init__(
        self,
        path: str | Path,
        domain: Domain,
        *,
        principal: Principal | None = None,
        require_context: bool = False,
    ) -> None:
        if require_context and not callable(getattr(domain, "validate_context", None)):
            raise Invalid("委任条件の検証が未設定です。")
        self._principal = principal
        if not isinstance(domain.identity, str) or not domain.identity.strip():
            raise Invalid("業務の識別子を指定してください。")
        self.domain = domain
        self.path = Path(path).absolute()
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
            columns = {row[1] for row in db.execute("PRAGMA table_info(journal)")}
            for column in ("subject", "operation_id"):
                if column not in columns:
                    db.execute(f"ALTER TABLE journal ADD COLUMN {column} TEXT")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS kanmon_op ON journal(operation_id)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS kanmon_pending(operation_id TEXT PRIMARY KEY, claim TEXT NOT NULL)"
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
            mode = "host" if principal else "demo"
            if "kanmon_access" not in tables:
                if existing and principal:
                    raise Invalid("本人確認を使う場合は専用の新規DBを指定してください。")
                db.execute("CREATE TABLE kanmon_access(mode TEXT NOT NULL)")
                db.execute("INSERT INTO kanmon_access VALUES(?)", (mode,))
            if db.execute("SELECT mode FROM kanmon_access").fetchall() != [(mode,)]:
                raise Invalid("DBの認証モードが異なります。")
            domain.initialize(db, not existing)
            if not existing:
                db.execute("INSERT INTO desk VALUES(1,?,'null')", (secrets.token_hex(16),))

    @property
    def principal(self) -> Principal | None:
        return self._principal

    @contextmanager
    def transaction(self, *, readonly: bool = False) -> Iterator[DB]:
        with closing(connect(str(self.path))) as db:
            db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _binding(self, token: str) -> str:
        return sha256(encode([str(self.path.resolve()), token]).encode()).hexdigest()

    def _view(self, db: DB, op: str | None = None) -> View:
        token, raw = db.execute("SELECT token,proposal FROM desk").fetchone()
        log = [
            Entry(
                id=i,
                stamp=t,
                action=a,
                actor=b,
                outcome=c,
                plan=json.loads(p),
                note=n,
                subject=who,
                operation_id=oid,
            )
            for i, t, a, b, c, p, n, who, oid in db.execute(
                "SELECT id,stamp,action,actor,outcome,proposal,note,subject,operation_id FROM journal ORDER BY id DESC LIMIT 50"
            )
        ]
        plan: Plan | None = json.loads(raw)
        if plan and "grant" not in plan:
            # Older records may have stored unfiltered choices. Do not publish them.
            plan["choices"] = []
        return View(
            operation_id=op,
            token=token,
            plan=plan,
            snapshot=Snapshot(read(self.domain, db), self._binding(token)),
            log=log,
            revision=log[0]["id"] if log else 0,
        )

    def inspect_agent(self) -> AgentView:
        with self.transaction(readonly=True) as db:
            return agent_view(self._view(db), self.domain)

    def inspect(self) -> View:
        if self.principal and self.principal.role == "agent":
            raise Invalid("エージェントは inspect_agent を使用してください。")
        with self.transaction(readonly=True) as db:
            return self._view(db)

    def receipt(self, identifier: str) -> State:
        with self.transaction(readonly=True) as db:
            row = db.execute(
                "SELECT id,action,outcome FROM journal WHERE operation_id=?", (identifier,)
            ).fetchone()
            if (
                not row
                and db.execute(
                    "SELECT 1 FROM kanmon_pending WHERE operation_id=?", (identifier,)
                ).fetchone()
            ):
                return {"operation_id": identifier, "outcome": "pending"}
        if not row:
            return {"operation_id": identifier, "outcome": "unknown"}
        return dict(operation_id=identifier, sequence=row[0], action=row[1], outcome=row[2])

    def last_change(self) -> int:
        with self.transaction(readonly=True) as db:
            return int(
                db.execute(
                    "SELECT COALESCE(MAX(id),0) FROM journal WHERE outcome NOT IN ('denied','failed')"
                ).fetchone()[0]
            )

    @staticmethod
    def _admit(db: DB, oid: str) -> None:
        if db.execute("SELECT 1 FROM journal WHERE operation_id=?", (oid,)).fetchone():
            raise Invalid(f"処理済みの操作IDです。{oid}")
        pending = db.execute(
            "SELECT claim FROM kanmon_pending WHERE operation_id=?", (oid,)
        ).fetchone()
        if pending:
            if pending[0] != _claim.get():
                raise Invalid(f"処理中または結果不明です。再送しないでください。{oid}")
            db.execute("DELETE FROM kanmon_pending WHERE operation_id=?", (oid,))

    @contextmanager
    def reserve(self) -> Iterator[str]:
        """Persist admission before external work. An interrupted call stays pending."""
        oid = _request.get() or secrets.token_hex(16)
        if _claim.get() is not None:
            raise Invalid("処理中の操作です。")
        claim = secrets.token_hex(16)
        with self.transaction() as db:
            self._admit(db, oid)
            db.execute("INSERT INTO kanmon_pending VALUES(?,?)", (oid, claim))
        marker = _claim.set(claim)
        try:
            with operation(oid):
                yield oid
        finally:
            _claim.reset(marker)

    def deny(self, action: object, actor: object, message: str) -> NoReturn:
        oid = _request.get() or secrets.token_hex(16)
        with self.transaction() as db:
            self._admit(db, oid)
            record(
                db,
                action if isinstance(action, str) else "unknown",
                actor if isinstance(actor, str) else "unknown",
                "denied",
                None,
                message,
                subject=self.principal.subject if self.principal else "",
                operation_id=oid,
            )
        raise Invalid(f"{message} 操作ID {oid}")

    def propose(self, token: str, draft: Draft | Builder, *, event: str = "propose") -> View:
        return self._operate("new", "planner", token, draft, event=event)

    def submit(self, revision: int, draft: Draft | Builder, *, event: str = "draft") -> AgentView:
        """Agent capability: create a proposal only. Never update an active one."""
        stored = self._operate("new", "agent", revision, draft, event=event)
        try:
            output = agent_view(stored, self.domain)
            encode(output)
            return output
        except Exception:
            raise Invalid(
                f"提案保存済み・公開表示に失敗。再送せず照合してください。操作ID {stored['operation_id']}"
            ) from None

    def revise(self, token: str, document: str | Builder, *, event: str = "edit") -> View:
        def build(base: State, previous: Plan | None) -> Draft:
            if previous is None:
                raise Invalid("有効な案がありません。")
            if callable(document):
                return document(base, previous)
            return Draft(
                previous["scope"], document, previous["request"], details=previous["details"]
            )

        return self._operate("edit", "planner", token, build, event=event)

    def answer(self, token: str, choice: str, rebuild: Builder | None = None) -> View:
        return self._operate("answer", "planner", token, rebuild, choice=choice)

    def redelegate(
        self, token: str, draft: Draft | Builder, *, event: str = "redelegate"
    ) -> View:
        """Host planner explicitly replaces the grant. Normal revisions never do."""
        return self._operate("redelegate", "planner", token, draft, event=event)

    def permit(self, token: str, choice: str) -> View:
        """Only a host planner can grant one saved exception, never arbitrary fields."""
        return self._operate("permit", "planner", token, choice=choice)

    def restore(self, token: str) -> View:
        return self._operate("restore", "planner", token)

    def dismiss(self, token: str) -> View:
        return self._operate("dismiss", "planner", token)

    def commit(self, token: str, *, actor: str) -> View:
        return self._operate("commit", actor, token)

    def _transition(
        self,
        db: DB,
        action: str,
        actor: str,
        plan: Plan | None,
        draft: Draft | Builder | None,
        choice: str | None,
        seq: int,
        subject: str,
        event: str,
    ) -> Plan | None:
        active = plan and plan["state"] != "done"
        if action == "new" and active:
            raise Invalid("現在の案を先に完了してください。")
        if action != "new" and not active:
            raise Invalid("有効な案がありません。")
        if action == "dismiss":
            return None
        if active and plan and not plan.get("issue_id"):
            raise Invalid("旧版の案です。取り下げてから再提案してください。")
        base = read(self.domain, db)
        if action != "new" and plan is None:
            raise Invalid("案がありません。")
        if plan and active and encode(base) != encode(plan["base"]):
            raise Invalid("元データが変更されました。")
        if plan and active and plan.get("guarded") and "grant" not in plan:
            raise Invalid("委任条件がありません。再提案してください。")
        if (
            active
            and plan
            and plan.get("transition_guarded")
            and not callable(getattr(self.domain, "validate_transition", None))
        ):
            raise Invalid("変更前後の検証が未設定です。")
        if action == "commit":
            assert plan is not None
            if not plan.get("authors"):
                raise Invalid("旧版の案です。再検証または再提案してください。")
            return run_plan(self.domain, db, base, plan, actor, subject)
        restored: Plan | None = None
        if action == "restore":
            assert plan is not None
            row = db.execute(
                "SELECT proposal FROM journal WHERE id=? AND outcome IN ('ready','review','blocked')",
                (plan.get("parent"),),
            ).fetchone()
            if not row or plan["state"] != "question":
                raise Invalid("復帰できる前案がありません。")
            restored = json.loads(row[0])
            assert restored is not None
            if not restored.get("issue_id"):
                raise Invalid("旧版の案には復帰できません。")
            if encode(restored["base"]) != encode(base):
                raise Invalid("元データが変更されました。")
            draft = Draft(
                restored["scope"],
                restored["document"],
                restored["request"],
                details=restored["details"],
                grant=restored.get("grant") if restored.get("guarded") else None,
            )
            if plan.get("grant") != restored.get("grant"):
                combine = getattr(self.domain, "restore_draft", None)
                if not combine:
                    raise Invalid("委任条件が異なるため復帰できません。")
                draft = combine(draft, deepcopy(plan))
        elif action == "permit":
            assert plan is not None
            permit = getattr(self.domain, "permit", None)
            if (
                not permit
                or plan["state"] != "blocked"
                or not isinstance(choice, str)
                or choice not in plan["details"].get("permissions", {})
            ):
                raise Invalid("追加許可の対象を確認してください。")
            draft = permit(deepcopy(base), deepcopy(plan), choice)
        elif action == "answer":
            assert plan is not None
            if (
                plan["state"] != "question"
                or not isinstance(choice, str)
                or choice not in plan["options"]
            ):
                raise Invalid("回答を確認してください。")
            selected = plan["options"][choice]
            if draft is None:
                draft = Draft(plan["scope"], selected, plan["request"], details=plan["details"])
        elif plan and active and plan["state"] == "question":
            raise Invalid("先に質問に回答してください。")
        if callable(draft):
            draft = draft(deepcopy(base), deepcopy(plan) if active else None)
        if not isinstance(draft, Draft):
            raise Invalid("提案の形式を確認してください。")
        if draft.binding is not None:
            token = db.execute("SELECT token FROM desk").fetchone()[0]
            if draft.binding != self._binding(token):
                raise Invalid("計画元の領域または版が異なります。")
        if plan and active and action != "permit" and draft.scope != plan["scope"]:
            allowed = getattr(self.domain, "allow_reselection", None)
            if (
                action != "redelegate"
                or not allowed
                or allowed(deepcopy(plan), deepcopy(draft)) is not True
            ):
                raise Invalid("対象は変更できません。")
        if action == "answer" and draft.document != selected:
            raise Invalid("候補が変更されました。")
        if plan and active:
            if plan.get("guarded") and not callable(
                getattr(self.domain, "validate_context", None)
            ):
                raise Invalid("委任条件の検証が未設定です。")
            if action in ("redelegate", "permit"):
                if draft.grant is None:
                    raise Invalid("新しい委任条件が必要です。")
            elif action != "restore" and callable(getattr(self.domain, "validate_context", None)):
                inherited = plan.get("grant", plan["details"])
                if draft.grant is not None and encode(inherited) != encode(draft.grant):
                    raise Invalid("委任条件の変更には再委任が必要です。")
                draft = replace(draft, grant=inherited)
        prepare_edit = getattr(self.domain, "prepare_edit", None)
        if action == "edit" and plan and prepare_edit:
            prepared = prepare_edit(deepcopy(base), deepcopy(plan), deepcopy(draft))
            if (
                prepared.scope != draft.scope
                or prepared.document != draft.document
                or prepared.grant != draft.grant
            ):
                raise Invalid("編集の対象または条件が一致しません。")
            draft = prepared
        result = propose(self.domain, self.path, base, draft, seq, actor)
        result["issue_id"] = secrets.token_hex(12)
        result["author"] = subject
        result["authors"] = [subject]
        result["event"] = event
        result["origin"] = actor
        result["original"] = draft.document
        result["initial_request"] = draft.request
        result["source"] = draft.source or actor
        result["intent"] = draft.details.get("intent", result["changes"])
        if plan and active:
            result["initial_request"] = plan.get("initial_request", plan["request"])
            if action != "redelegate":
                result["source"] = plan.get("source", plan["owner"])
            if event != "assist" and action not in ("redelegate", "permit"):
                result["intent"] = plan.get("intent", plan["changes"])
            result["parent"] = plan["sequence"]
            result["previous"] = plan["document"]
            result["original"] = plan.get("original", plan["document"])
            result["origin"] = plan.get("origin", plan["owner"])
            result["authors"] = sorted(set(plan.get("authors", []) + [subject]))
            if (
                "selection" in plan
                and event != "assist"
                and action == "edit"
                and result["changes"] == plan["changes"]
            ):
                result["selection"] = plan["selection"]
                if "selection_by" in plan:
                    result["selection_by"] = plan["selection_by"]
        if restored:
            result["source"] = restored.get("source", restored["owner"])
            result["intent"] = restored.get("intent", restored["changes"])
            if "selection" in restored:
                result["selection"] = restored["selection"]
                if "selection_by" in restored:
                    result["selection_by"] = restored["selection_by"]
        if choice:
            result["selection"] = choice
            result["selection_by"] = subject
        return result

    def _operate(
        self,
        action: str,
        actor: str,
        version: str | int,
        draft: Draft | Builder | None = None,
        *,
        choice: str | None = None,
        event: str | None = None,
    ) -> View:
        oid = _request.get() or secrets.token_hex(16)
        label = event or action
        subject = self.principal.subject if self.principal else "demo/" + str(actor)
        try:
            return self._execute(action, actor, version, draft, choice, label, oid, subject)
        except sqlite3.Error as exc:
            raise Invalid(
                f"結果不明 · 操作ID {oid} を照合してください。再送しないでください。"
            ) from exc

    def _execute(
        self,
        action: str,
        actor: str,
        version: str | int,
        draft: Draft | Builder | None,
        choice: str | None,
        event: str,
        oid: str,
        subject: str,
    ) -> View:
        error = None
        with self.transaction() as db:
            self._admit(db, oid)
            token, raw = db.execute("SELECT token,proposal FROM desk").fetchone()
            previous = json.loads(raw)
            rev = db.execute("SELECT COALESCE(MAX(id),0) FROM journal").fetchone()[0]
            db.execute("SAVEPOINT operation")
            try:
                if self.principal and self.principal.role != actor:
                    raise Invalid("この操作は許可されていません。")
                if actor == "agent" and action == "new":
                    if type(version) is not int or version != rev:
                        raise Invalid("最新の状態を取得してください。")
                elif actor not in ("planner", "lead") or version != token:
                    raise Invalid("担当者と操作の版を確認してください。")
                plan = self._transition(
                    db, action, actor, previous, draft, choice, rev + 1, subject, event
                )
                db.execute(
                    "UPDATE desk SET token=?,proposal=?", (secrets.token_hex(16), encode(plan))
                )
                record(
                    db,
                    event,
                    actor,
                    plan["state"] if plan else "closed",
                    plan or previous,
                    subject=subject,
                    operation_id=oid,
                )
            except Exception as exc:
                db.execute("ROLLBACK TO operation")
                denied = isinstance(exc, (Invalid, sqlite3.IntegrityError))
                reason = (
                    str(exc)
                    if isinstance(exc, Invalid)
                    else (
                        "DBが変更を拒否しました。"
                        if denied
                        else "操作に失敗しました。変更は取り消されました。"
                    )
                )
                error = Invalid(f"{reason} 操作ID {oid}")
                record(
                    db,
                    event,
                    actor if isinstance(actor, str) else "unknown",
                    "denied" if denied else "failed",
                    previous,
                    reason,
                    subject=subject,
                    operation_id=oid,
                )
            db.execute("RELEASE operation")
            if not error:
                result = self._view(db, oid)
        if error:
            raise error
        return result
