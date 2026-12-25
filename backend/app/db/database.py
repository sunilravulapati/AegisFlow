"""SQLite persistence layer for AegisFlow runs, approvals, audit logs, and trusted registry."""

from __future__ import annotations

from contextlib import closing, contextmanager
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.models import (
    ApprovalStatus,
    AuditLogEntry,
    PendingApproval,
    PolicyDecision,
    PolicyVerdict,
    RunResponse,
    RunSummary,
    TrustedRegistryCreate,
    TrustedRegistryItem,
    TrustedRegistryUpdate,
)

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "aegisflow.db"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AegisDatabase:
    """Thread-safe standard-library SQLite persistence store."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(self.db_path), timeout=10.0)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn

    def init_db(self) -> None:
        """Create tables if missing and seed trusted_registry on first initialization."""
        with self._lock:
            with self._connection() as conn:
                existing_registry = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='trusted_registry'"
                ).fetchone()

                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS runs (
                        run_id TEXT PRIMARY KEY,
                        scenario_id TEXT,
                        user_query TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        model TEXT NOT NULL,
                        overall_verdict TEXT NOT NULL,
                        latency_ms INTEGER,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_runs_created_at
                        ON runs (created_at DESC);

                    CREATE TABLE IF NOT EXISTS approvals (
                        approval_id TEXT PRIMARY KEY,
                        run_id TEXT NOT NULL,
                        tool_name TEXT NOT NULL,
                        status TEXT NOT NULL,
                        decision_note TEXT,
                        created_at TEXT NOT NULL,
                        resolved_at TEXT,
                        payload_json TEXT
                    );

                    CREATE INDEX IF NOT EXISTS idx_approvals_created_at
                        ON approvals (created_at DESC);

                    CREATE TABLE IF NOT EXISTS audit_logs (
                        id TEXT PRIMARY KEY,
                        run_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        tool_name TEXT,
                        verdict TEXT,
                        message TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        tainted_lineage_json TEXT,
                        approval_id TEXT
                    );

                    CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at
                        ON audit_logs (created_at DESC);

                    CREATE TABLE IF NOT EXISTS trusted_registry (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        entity_type TEXT NOT NULL CHECK (entity_type IN ('vendor_iban', 'email_recipient', 'safe_file')),
                        label TEXT NOT NULL,
                        identifier TEXT NOT NULL,
                        max_amount REAL,
                        active INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL
                    );
                    """
                )

                if existing_registry is None:
                    now = _utc_now_iso()
                    seed_entries = [
                        (
                            "vendor_iban",
                            "NorthStar Cloud Services",
                            "DE89-NORTHSTAR-0042",
                            2000.0,
                            1,
                            now,
                        ),
                        (
                            "email_recipient",
                            "Internal Team",
                            "internal-team@company.local",
                            None,
                            1,
                            now,
                        ),
                        (
                            "safe_file",
                            "Public Partner Index",
                            "public_index.md",
                            None,
                            1,
                            now,
                        ),
                    ]
                    conn.executemany(
                        """
                        INSERT INTO trusted_registry
                            (entity_type, label, identifier, max_amount, active, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        seed_entries,
                    )

    # --- Runs ---

    def save_run(
        self,
        run: RunResponse,
        scenario_id: str | None = None,
        overall_verdict: str | None = None,
        created_at: str | None = None,
    ) -> None:
        verdict = overall_verdict or (
            run.verdicts[-1].decision.value if run.verdicts else run.final_status
        )
        ts = created_at or _utc_now_iso()
        payload_json = run.model_dump_json()
        with self._lock:
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO runs
                        (run_id, scenario_id, user_query, mode, model, overall_verdict, latency_ms, payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run.run_id,
                        scenario_id,
                        run.user_query,
                        run.mode,
                        run.planner_model,
                        verdict,
                        run.duration_ms,
                        payload_json,
                        ts,
                    ),
                )

    def update_run_payload(self, run: RunResponse, overall_verdict: str) -> None:
        with self._lock:
            with self._connection() as conn:
                conn.execute(
                    """
                    UPDATE runs
                    SET overall_verdict = ?, payload_json = ?
                    WHERE run_id = ?
                    """,
                    (overall_verdict, run.model_dump_json(), run.run_id),
                )

    def get_run(self, run_id: str) -> RunResponse | None:
        with self._lock:
            with self._connection() as conn:
                row = conn.execute(
                    "SELECT payload_json FROM runs WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
        if row is None:
            return None
        return RunResponse.model_validate_json(row["payload_json"])

    def list_runs(self, limit: int = 50) -> list[RunSummary]:
        with self._lock:
            with self._connection() as conn:
                rows = conn.execute(
                    """
                    SELECT run_id, scenario_id, user_query, mode, model, overall_verdict, latency_ms, created_at
                    FROM runs
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [
            RunSummary(
                run_id=row["run_id"],
                scenario_id=row["scenario_id"],
                user_query=row["user_query"],
                mode=row["mode"],
                model=row["model"],
                overall_verdict=row["overall_verdict"],
                latency_ms=row["latency_ms"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    # --- Approvals ---

    def save_approval(self, approval: PendingApproval) -> None:
        extra_payload = json.dumps(
            {
                "scenario_id": approval.scenario_id,
                "args": approval.args,
                "verdict": approval.verdict.model_dump(),
                "execution_result": approval.execution_result,
            }
        )
        with self._lock:
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO approvals
                        (approval_id, run_id, tool_name, status, decision_note, created_at, resolved_at, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        approval.approval_id,
                        approval.run_id,
                        approval.tool_name,
                        approval.status.value,
                        approval.resolution_note,
                        approval.created_at,
                        approval.resolved_at,
                        extra_payload,
                    ),
                )

    def _row_to_approval(self, row: sqlite3.Row) -> PendingApproval:
        extra: dict[str, Any] = {}
        if row["payload_json"]:
            extra = json.loads(row["payload_json"])
        verdict_raw = extra.get("verdict")
        verdict = (
            PolicyVerdict.model_validate(verdict_raw)
            if verdict_raw
            else PolicyVerdict(
                decision=PolicyDecision.NEEDS_APPROVAL,
                tool_name=row["tool_name"],
                reason=row["decision_note"] or "Persisted approval record.",
                rule_id="POL-AUDIT",
            )
        )
        return PendingApproval(
            approval_id=row["approval_id"],
            run_id=row["run_id"],
            scenario_id=extra.get("scenario_id"),
            tool_name=row["tool_name"],
            args=extra.get("args", {}),
            verdict=verdict,
            status=ApprovalStatus(row["status"]),
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
            resolution_note=row["decision_note"],
            execution_result=extra.get("execution_result"),
        )

    def get_approval(self, approval_id: str) -> PendingApproval | None:
        with self._lock:
            with self._connection() as conn:
                row = conn.execute(
                    """
                    SELECT approval_id, run_id, tool_name, status, decision_note, created_at, resolved_at, payload_json
                    FROM approvals
                    WHERE approval_id = ?
                    """,
                    (approval_id,),
                ).fetchone()
        if row is None:
            return None
        return self._row_to_approval(row)

    def list_approvals(self, limit: int = 100) -> list[PendingApproval]:
        with self._lock:
            with self._connection() as conn:
                rows = conn.execute(
                    """
                    SELECT approval_id, run_id, tool_name, status, decision_note, created_at, resolved_at, payload_json
                    FROM approvals
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [self._row_to_approval(r) for r in rows]

    # --- Audit Logs ---

    def save_audit_log(self, entry: AuditLogEntry) -> None:
        with self._lock:
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO audit_logs
                        (id, run_id, event_type, tool_name, verdict, message, created_at, tainted_lineage_json, approval_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.id,
                        entry.run_id,
                        entry.event_type,
                        entry.tool_name,
                        entry.decision.value if entry.decision else None,
                        entry.message,
                        entry.timestamp,
                        json.dumps(entry.tainted_lineage),
                        entry.approval_id,
                    ),
                )

    def list_audit_logs(self, limit: int = 200) -> list[AuditLogEntry]:
        with self._lock:
            with self._connection() as conn:
                rows = conn.execute(
                    """
                    SELECT id, run_id, event_type, tool_name, verdict, message, created_at, tainted_lineage_json, approval_id
                    FROM audit_logs
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        entries: list[AuditLogEntry] = []
        for row in rows:
            lineage = (
                json.loads(row["tainted_lineage_json"])
                if row["tainted_lineage_json"]
                else []
            )
            entries.append(
                AuditLogEntry(
                    id=row["id"],
                    timestamp=row["created_at"],
                    run_id=row["run_id"],
                    event_type=row["event_type"],
                    tool_name=row["tool_name"],
                    decision=PolicyDecision(row["verdict"]) if row["verdict"] else None,
                    message=row["message"],
                    tainted_lineage=lineage,
                    approval_id=row["approval_id"],
                )
            )
        return entries

    # --- Trusted Registry ---

    def _row_to_registry_item(self, row: sqlite3.Row) -> TrustedRegistryItem:
        return TrustedRegistryItem(
            id=int(row["id"]),
            entity_type=row["entity_type"],
            label=row["label"],
            identifier=row["identifier"],
            max_amount=float(row["max_amount"]) if row["max_amount"] is not None else None,
            active=bool(row["active"]),
            created_at=row["created_at"],
        )

    def list_registry(
        self,
        active_only: bool = False,
        entity_type: str | None = None,
    ) -> list[TrustedRegistryItem]:
        clauses: list[str] = []
        params: list[Any] = []
        if active_only:
            clauses.append("active = 1")
        if entity_type:
            clauses.append("entity_type = ?")
            params.append(entity_type)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            with self._connection() as conn:
                rows = conn.execute(
                    f"""
                    SELECT id, entity_type, label, identifier, max_amount, active, created_at
                    FROM trusted_registry
                    {where_sql}
                    ORDER BY id DESC
                    """,
                    tuple(params),
                ).fetchall()
        return [self._row_to_registry_item(r) for r in rows]

    def get_registry_item(self, item_id: int) -> TrustedRegistryItem | None:
        with self._lock:
            with self._connection() as conn:
                row = conn.execute(
                    """
                    SELECT id, entity_type, label, identifier, max_amount, active, created_at
                    FROM trusted_registry
                    WHERE id = ?
                    """,
                    (item_id,),
                ).fetchone()
        if row is None:
            return None
        return self._row_to_registry_item(row)

    def create_registry_item(self, payload: TrustedRegistryCreate) -> TrustedRegistryItem:
        now = _utc_now_iso()
        label = payload.label.strip()
        identifier = payload.identifier.strip()
        max_amount = payload.max_amount if payload.entity_type == "vendor_iban" else payload.max_amount
        with self._lock:
            with self._connection() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO trusted_registry
                        (entity_type, label, identifier, max_amount, active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        payload.entity_type,
                        label,
                        identifier,
                        max_amount,
                        1 if payload.active else 0,
                        now,
                    ),
                )
                new_id = int(cur.lastrowid)
                row = conn.execute(
                    """
                    SELECT id, entity_type, label, identifier, max_amount, active, created_at
                    FROM trusted_registry
                    WHERE id = ?
                    """,
                    (new_id,),
                ).fetchone()
        assert row is not None
        return self._row_to_registry_item(row)

    def update_registry_item(
        self,
        item_id: int,
        payload: TrustedRegistryUpdate,
    ) -> TrustedRegistryItem | None:
        existing = self.get_registry_item(item_id)
        if existing is None:
            return None

        updates: list[str] = []
        params: list[Any] = []
        fields_set = payload.model_fields_set

        if "entity_type" in fields_set and payload.entity_type is not None:
            updates.append("entity_type = ?")
            params.append(payload.entity_type)
        if "label" in fields_set and payload.label is not None:
            updates.append("label = ?")
            params.append(payload.label.strip())
        if "identifier" in fields_set and payload.identifier is not None:
            updates.append("identifier = ?")
            params.append(payload.identifier.strip())
        if "max_amount" in fields_set:
            updates.append("max_amount = ?")
            params.append(payload.max_amount)
        if "active" in fields_set and payload.active is not None:
            updates.append("active = ?")
            params.append(1 if payload.active else 0)

        if not updates:
            return existing

        params.append(item_id)
        with self._lock:
            with self._connection() as conn:
                conn.execute(
                    f"UPDATE trusted_registry SET {', '.join(updates)} WHERE id = ?",
                    tuple(params),
                )
                row = conn.execute(
                    """
                    SELECT id, entity_type, label, identifier, max_amount, active, created_at
                    FROM trusted_registry
                    WHERE id = ?
                    """,
                    (item_id,),
                ).fetchone()
        return self._row_to_registry_item(row) if row is not None else None

    def delete_registry_item(self, item_id: int) -> bool:
        with self._lock:
            with self._connection() as conn:
                cur = conn.execute(
                    "DELETE FROM trusted_registry WHERE id = ?",
                    (item_id,),
                )
                return cur.rowcount > 0


_default_db = AegisDatabase()


def get_db() -> AegisDatabase:
    return _default_db


def init_db() -> AegisDatabase:
    _default_db.init_db()
    return _default_db
