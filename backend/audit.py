import json
import sqlite3
import threading
from pathlib import Path
from typing import List, Dict, Any, Optional

class ActionAuditLog:
    """
    Append-only SQLite audit log recording all action executions,
    state transitions, detailed error diagnostics, and token prefixes.
    """
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._lock, self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS action_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    action_id TEXT NOT NULL,
                    project TEXT NOT NULL,
                    action TEXT NOT NULL,
                    state_transitions TEXT NOT NULL,
                    result TEXT NOT NULL,
                    error_detail TEXT,
                    device_token_id_prefix TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_action_id ON action_audit(action_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON action_audit(timestamp)")
            conn.commit()

    def record_event(
        self,
        timestamp: float,
        action_id: str,
        project: str,
        action: str,
        state_transitions: List[str],
        result: str,
        error_detail: Optional[Any] = None,
        device_token_id_prefix: Optional[str] = None
    ) -> int:
        """Appends a new immutable action audit record."""
        transitions_json = json.dumps(state_transitions)
        error_json = json.dumps(error_detail) if error_detail is not None else None

        with self._lock, self._get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO action_audit (
                    timestamp, action_id, project, action,
                    state_transitions, result, error_detail, device_token_id_prefix
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                timestamp, action_id, project, action,
                transitions_json, result, error_json, device_token_id_prefix
            ))
            conn.commit()
            return cursor.lastrowid

    def list_events(
        self,
        limit: int = 100,
        offset: int = 0,
        project: Optional[str] = None,
        action: Optional[str] = None,
        result: Optional[str] = None,
        date_str: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Retrieves recent audit log entries, newest first, with optional filters and pagination."""
        query = """
            SELECT id, timestamp, action_id, project, action,
                   state_transitions, result, error_detail, device_token_id_prefix
            FROM action_audit
        """
        clauses = []
        params = []
        if project:
            clauses.append("project = ?")
            params.append(project)
        if action:
            clauses.append("action = ?")
            params.append(action)
        if result:
            clauses.append("result = ?")
            params.append(result)
        if date_str:
            try:
                from datetime import datetime, timezone
                dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                start_ts = dt.timestamp()
                end_ts = start_ts + 86400
                clauses.append("timestamp >= ? AND timestamp < ?")
                params.extend([start_ts, end_ts])
            except Exception:
                pass
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self._lock, self._get_connection() as conn:
            cursor = conn.execute(query, tuple(params))
            rows = cursor.fetchall()

        results = []
        for row in rows:
            results.append(self._row_to_dict(row))
        return results

    def count_events(
        self,
        project: Optional[str] = None,
        action: Optional[str] = None,
        result: Optional[str] = None,
        date_str: Optional[str] = None
    ) -> int:
        """Counts total audit events matching filters."""
        query = "SELECT COUNT(*) FROM action_audit"
        clauses = []
        params = []
        if project:
            clauses.append("project = ?")
            params.append(project)
        if action:
            clauses.append("action = ?")
            params.append(action)
        if result:
            clauses.append("result = ?")
            params.append(result)
        if date_str:
            try:
                from datetime import datetime, timezone
                dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                start_ts = dt.timestamp()
                end_ts = start_ts + 86400
                clauses.append("timestamp >= ? AND timestamp < ?")
                params.extend([start_ts, end_ts])
            except Exception:
                pass
        if clauses:
            query += " WHERE " + " AND ".join(clauses)

        with self._lock, self._get_connection() as conn:
            cursor = conn.execute(query, tuple(params))
            return cursor.fetchone()[0]


    def get_event_by_action_id(self, action_id: str) -> Optional[Dict[str, Any]]:
        """Finds the most recent audit entry for a specific action ID."""
        with self._lock, self._get_connection() as conn:
            cursor = conn.execute("""
                SELECT id, timestamp, action_id, project, action,
                       state_transitions, result, error_detail, device_token_id_prefix
                FROM action_audit
                WHERE action_id = ?
                ORDER BY id DESC
                LIMIT 1
            """, (action_id,))
            row = cursor.fetchone()

        if not row:
            return None
        return self._row_to_dict(row)

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        transitions = []
        if row["state_transitions"]:
            try:
                transitions = json.loads(row["state_transitions"])
            except Exception:
                transitions = [row["state_transitions"]]

        error_detail = None
        if row["error_detail"]:
            try:
                error_detail = json.loads(row["error_detail"])
            except Exception:
                error_detail = row["error_detail"]

        return {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "action_id": row["action_id"],
            "project": row["project"],
            "action": row["action"],
            "state_transitions": transitions,
            "result": row["result"],
            "error_detail": error_detail,
            "device_token_id_prefix": row["device_token_id_prefix"]
        }
