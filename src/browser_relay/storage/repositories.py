"""Data access for sessions and request logs."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..sessions.models import SessionRecord, SessionSettings
from ..sessions.states import SessionState
from .database import Database


def utcnow() -> datetime:
    return datetime.now(UTC)


def _ts(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


class SessionRepository:
    _UPDATABLE = {"status", "last_authenticated_at", "last_health_check_at", "last_error"}

    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _from_row(row: sqlite3.Row) -> SessionRecord:
        return SessionRecord(
            id=row["id"],
            origin=row["origin"],
            status=SessionState(row["status"]),
            profile_path=Path(row["profile_path"]),
            settings=SessionSettings.model_validate_json(row["settings"]),
            created_at=_dt(row["created_at"]),
            updated_at=_dt(row["updated_at"]),
            last_authenticated_at=_dt(row["last_authenticated_at"]),
            last_health_check_at=_dt(row["last_health_check_at"]),
            last_error=row["last_error"],
        )

    def insert(self, record: SessionRecord) -> bool:
        """Insert a session; return False if the id already exists."""
        try:
            self._db.execute(
                "INSERT INTO sessions (id, origin, status, profile_path, settings,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    record.id,
                    record.origin,
                    record.status.value,
                    str(record.profile_path),
                    record.settings.model_dump_json(),
                    _ts(record.created_at),
                    _ts(record.updated_at),
                ),
            )
        except sqlite3.IntegrityError:
            return False
        return True

    def get(self, session_id: str) -> SessionRecord | None:
        row = self._db.fetchone("SELECT * FROM sessions WHERE id = ?", (session_id,))
        return self._from_row(row) if row else None

    def list(self) -> list[SessionRecord]:
        return [self._from_row(r) for r in self._db.fetchall("SELECT * FROM sessions ORDER BY id")]

    def update(self, session_id: str, **fields: Any) -> None:
        unknown = set(fields) - self._UPDATABLE
        if unknown:
            raise ValueError(f"cannot update fields: {unknown}")
        values = {k: (_ts(v) if isinstance(v, datetime) else v) for k, v in fields.items()}
        if isinstance(values.get("status"), SessionState):
            values["status"] = values["status"].value
        values["updated_at"] = _ts(utcnow())
        assignments = ", ".join(f"{k} = ?" for k in values)
        self._db.execute(
            f"UPDATE sessions SET {assignments} WHERE id = ?", (*values.values(), session_id)
        )

    def delete(self, session_id: str) -> None:
        self._db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


@dataclass(frozen=True)
class RequestLog:
    execution_id: str
    session_id: str
    method: str
    url: str
    status_code: int | None
    error_code: str | None
    duration_ms: int
    created_at: datetime


class RequestLogRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, entry: RequestLog) -> None:
        self._db.execute(
            "INSERT INTO request_logs (execution_id, session_id, method, url, status_code,"
            " error_code, duration_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry.execution_id,
                entry.session_id,
                entry.method,
                entry.url,
                entry.status_code,
                entry.error_code,
                entry.duration_ms,
                _ts(entry.created_at),
            ),
        )

    def list_for_session(self, session_id: str, limit: int = 100) -> list[RequestLog]:
        rows = self._db.fetchall(
            "SELECT * FROM request_logs WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        )
        return [
            RequestLog(
                execution_id=r["execution_id"],
                session_id=r["session_id"],
                method=r["method"],
                url=r["url"],
                status_code=r["status_code"],
                error_code=r["error_code"],
                duration_ms=r["duration_ms"],
                created_at=_dt(r["created_at"]),
            )
            for r in rows
        ]
