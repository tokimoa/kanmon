"""Implement this boundary in application code. Only JSON data crosses a restart."""

from dataclasses import dataclass, field
from sqlite3 import Connection
from typing import Protocol, Any, TypedDict, Literal, NotRequired, TYPE_CHECKING

if TYPE_CHECKING:
    from .storage import Session

State = dict[str, Any]


class Snapshot(dict[str, Any]):
    """Host-only provenance, never part of the JSON business state."""

    def __init__(self, state: State, binding: str):
        super().__init__(state)
        self.binding = binding


class Invalid(ValueError):
    """A rejected request. Messages should be safe to put in the journal."""


@dataclass(frozen=True)
class Draft:
    scope: list[str]
    document: str
    request: str = ""
    options: dict[str, str] = field(default_factory=dict)
    details: State = field(default_factory=dict)
    source: str = ""
    grant: State | None = None
    binding: str | None = None


@dataclass(frozen=True)
class Decision:
    """Absolute post-images by resource ID. An issue always overrides review."""

    changes: State
    issues: list[dict[str, Any]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    choices: list[dict[str, Any]] = field(default_factory=list)


class Domain(Protocol):
    identity: str

    def initialize(self, db: Connection, new: bool) -> None:
        """Create/verify application tables, seeding only a new workspace."""
        ...

    def snapshot(self, db: "Session") -> State:
        """Return the full protected state keyed by resource ID."""
        ...

    def evaluate(self, state: State, scope: list[str], document: str) -> Decision:
        """Pure parse, validation, policy and projection. No writes."""
        ...

    def write(self, db: "Session", changes: State) -> None:
        """Apply only the supplied post-images in the caller's transaction."""
        ...


class DelegatedDomain(Domain, Protocol):
    def validate_context(self, grant: State, changes: State) -> None: ...


Status = Literal["blocked", "question", "ready", "review", "done"]
Role = Literal["planner", "lead", "agent"]


@dataclass(frozen=True)
class Principal:
    subject: str
    role: Role

    def __post_init__(self) -> None:
        if (
            not isinstance(self.subject, str)
            or not self.subject.strip()
            or self.role not in ("planner", "agent", "lead")
        ):
            raise Invalid("操作主体が不正です。")


class Plan(TypedDict):
    sequence: int
    scope: list[str]
    state: Status
    base: State
    document: str
    changes: State
    effect: State
    request: str
    owner: str
    reasons: list[str]
    issues: list[State]
    review: bool
    choices: list[State]
    options: dict[str, str]
    details: State
    grant: NotRequired[State]
    issue_id: NotRequired[str]
    guarded: NotRequired[bool]
    transition_guarded: NotRequired[bool]
    summary: NotRequired[State]
    parent: NotRequired[int]
    actual: NotRequired[State]
    approved_by: NotRequired[str | None]
    author: NotRequired[str]
    authors: NotRequired[list[str]]
    reviewer: NotRequired[str | None]
    previous: NotRequired[str]
    origin: NotRequired[str]
    event: NotRequired[str]
    original: NotRequired[str]
    selection: NotRequired[str]
    selection_by: NotRequired[str]
    intent: NotRequired[State]
    source: NotRequired[str]
    initial_request: NotRequired[str]


class Entry(TypedDict):
    id: int
    stamp: str
    action: str
    actor: str
    outcome: str
    plan: Plan | None
    note: str
    subject: str | None
    operation_id: str | None


class AgentPlan(TypedDict):
    summary: NotRequired[State]
    sequence: int
    state: Status
    scope: list[str]
    document: str
    issues: list[State]
    effect: State
    reasons: list[str]
    choices: list[State]


class View(TypedDict):
    token: str
    plan: Plan | None
    snapshot: State
    log: list[Entry]
    revision: int
    operation_id: str | None


class AgentView(TypedDict):
    revision: int
    plan: AgentPlan | None
    snapshot: State
    operation_id: str | None
