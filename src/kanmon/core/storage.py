"""SQLite boundaries for trusted business adapters."""

from __future__ import annotations
import sqlite3 as sql
from contextlib import contextmanager, closing
from collections.abc import Iterator, Iterable, Sequence
from typing import Any
from .contracts import Invalid

Row = tuple[Any, ...]
PROTECTED = {
    "kanmon_access",
    "kanmon_pending",
    "journal",
    "desk",
    "kanmon_domain",
    "settings",
    "sqlite_master",
    "sqlite_schema",
}


def connect(path: str) -> sql.Connection:
    db = sql.connect(path, isolation_level=None, cached_statements=0)
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("PRAGMA foreign_keys").fetchone() != (1,):
        db.close()
        raise Invalid("外部キー制約を有効化できません。")
    return db


class Rows:
    """Materialize results so a cursor cannot outlive a permission scope."""

    def __init__(self, cursor: sql.Cursor):
        self._rows = iter(cursor.fetchall())
        self.rowcount = cursor.rowcount

    def __iter__(self) -> Iterator[Row]:
        return self._rows

    def fetchall(self) -> list[Row]:
        return list(self)

    def fetchone(self) -> Row | None:
        return next(self._rows, None)


class Session:
    __slots__ = ("__db",)

    def __init__(self, db: sql.Connection):
        self.__db: sql.Connection | None = db

    def _close(self) -> None:
        self.__db = None

    def execute(self, statement: str, parameters: Sequence[Any] = ()) -> Rows:
        if self.__db is None:
            raise Invalid("操作の有効期間が終了しました。")
        return Rows(self.__db.execute(statement, parameters))

    def executemany(self, statement: str, parameters: Iterable[Sequence[Any]]) -> Rows:
        if self.__db is None:
            raise Invalid("操作の有効期間が終了しました。")
        return Rows(self.__db.executemany(statement, parameters))

    def __getattr__(self, name: str) -> Any:
        raise Invalid("業務処理には execute / executemany のみ使用できます。")


@contextmanager
def restricted(db: sql.Connection, *, write: bool = False) -> Iterator[Session]:
    def authorize(
        op: int, arg: str | None, second: str | None, schema: str | None, trigger: str | None
    ) -> int:
        if op in (sql.SQLITE_SELECT, sql.SQLITE_FUNCTION, sql.SQLITE_RECURSIVE):
            return sql.SQLITE_OK
        if schema == "main" and (arg or "").lower() not in PROTECTED:
            if (
                op == sql.SQLITE_READ
                or write
                and op in (sql.SQLITE_INSERT, sql.SQLITE_UPDATE, sql.SQLITE_DELETE)
            ):
                return sql.SQLITE_OK
        return sql.SQLITE_DENY

    db.set_authorizer(authorize)
    try:
        session = Session(db)
        yield session
    except sql.DatabaseError as exc:
        if getattr(exc, "sqlite_errorcode", None) == sql.SQLITE_AUTH:
            raise Invalid("トランザクション操作・管理領域へのアクセスは禁止です。") from None
        raise
    finally:
        session._close()
        db.set_authorizer(None)


@contextmanager
def rehearsal(path: str) -> Iterator[sql.Connection]:
    # The caller holds BEGIN IMMEDIATE on the source, so no competing writer
    # can change the committed snapshot while the independent reader copies it.
    with closing(connect(":memory:")) as target:
        with closing(connect(path)) as reader:
            reader.backup(target)
        target.execute("BEGIN")
        yield target
        target.commit()  # Check deferred constraints on the disposable copy.
