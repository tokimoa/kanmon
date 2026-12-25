"""Implement this boundary in application code. Only JSON data crosses a restart."""

from dataclasses import dataclass, field
from sqlite3 import Connection
from typing import Protocol, Any

State = dict[str, Any]


class Invalid(ValueError):
    """A rejected request. Messages should be safe to put in the journal."""


@dataclass(frozen=True)
class Draft:
    scope: list[str]
    document: str
    request: str = ""
    options: dict[str, str] = field(default_factory=dict)
    details: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    """Absolute post-images by resource ID. An issue always overrides review."""

    changes: State
    issues: list[dict] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    choices: list[dict] = field(default_factory=list)


class Domain(Protocol):
    identity: str

    def initialize(self, db: Connection, new: bool) -> None:
        """Create/verify application tables, seeding only a new workspace."""
        ...

    def snapshot(self, db: Connection) -> State:
        """Return the full protected state keyed by resource ID."""
        ...

    def evaluate(self, state: State, scope: list[str], document: str) -> Decision:
        """Pure parse, validation, policy and projection. No writes."""
        ...

    def write(self, db: Connection, changes: State) -> None:
        """Apply only the supplied post-images in the caller's transaction."""
        ...
