"""Черга задач генерації на SQLite. Методи синхронні; з async-коду викликати через asyncio.to_thread."""

import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from .generate import GenerationResult
from .schemas import GenerateRequest

JobStatus = Literal["queued", "running", "done", "failed"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    request TEXT NOT NULL,
    result TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs (status, created_at);
"""


class JobView(BaseModel):
    id: str
    status: JobStatus
    created_at: str
    updated_at: str
    result: GenerationResult | None
    error: str | None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def create(self, req: GenerateRequest) -> str:
        job_id, now = str(uuid.uuid4()), _now()
        with self._connect() as db:
            db.execute(
                "INSERT INTO jobs (id, status, request, created_at, updated_at) VALUES (?, 'queued', ?, ?, ?)",
                (job_id, req.model_dump_json(), now, now),
            )
        return job_id

    def claim_next(self) -> tuple[str, GenerateRequest] | None:
        """Атомарно взяти найстарішу задачу. Рядок, що не розбирається як запит, позначається failed і пропускається."""
        db = self._connect()
        try:
            while True:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT id, request FROM jobs WHERE status = 'queued' ORDER BY created_at, rowid LIMIT 1"
                ).fetchone()
                if row is None:
                    db.execute("COMMIT")
                    return None
                try:
                    req = GenerateRequest.model_validate_json(row["request"])
                except ValueError as e:
                    db.execute(
                        "UPDATE jobs SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                        (f"invalid_request: {e}"[:500], _now(), row["id"]),
                    )
                    db.execute("COMMIT")
                    continue
                db.execute("UPDATE jobs SET status = 'running', updated_at = ? WHERE id = ?", (_now(), row["id"]))
                db.execute("COMMIT")
                return row["id"], req
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def _set(self, job_id: str, status: JobStatus, result: GenerationResult | None, error: str | None) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE jobs SET status = ?, result = ?, error = ?, updated_at = ? WHERE id = ?",
                (status, result.model_dump_json() if result else None, error, _now(), job_id),
            )

    def finish(self, job_id: str, result: GenerationResult) -> None:
        self._set(job_id, "done", result, None)

    def fail(self, job_id: str, error: str, result: GenerationResult | None = None) -> None:
        self._set(job_id, "failed", result, error)

    def get(self, job_id: str) -> JobView | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return JobView(
            id=row["id"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            result=GenerationResult.model_validate_json(row["result"]) if row["result"] else None,
            error=row["error"],
        )

    def requeue_running(self) -> int:
        with self._connect() as db:
            return db.execute(
                "UPDATE jobs SET status = 'queued', updated_at = ? WHERE status = 'running'", (_now(),)
            ).rowcount
