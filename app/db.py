from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.security import hash_password

ROOT_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT_DIR / "sql" / "schema.sql"
DEFAULT_DB_PATH = ROOT_DIR / "data" / "ems.db"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class EMSRepository:
    """
    SQLite-backed repository implementing the exact schema in sql/schema.sql.
    Designed as a drop-in interface for Supabase (PostgreSQL) migration later.
    All queries use parameterized bindings to prevent SQL injection.
    """

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or os.environ.get("EMS_DB_PATH") or str(DEFAULT_DB_PATH)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._connect() as conn:
            conn.executescript(schema_sql)

    def _seed_if_empty(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
            if count > 0:
                return

            now = _utc_now()
            # Demo accounts (all use password: "Password123!" for local evaluation)
            demo_pw = hash_password("Password123!")

            employees = [
                ("emp-001", "EMP-1001", "Elena Vance", "elena.vance@meridian.corp", "Operations", "VP of Operations", "ADMIN", "ACTIVE", "New York", "2021-03-15", 185000, None),
                ("emp-002", "EMP-1002", "Marcus Chen", "marcus.chen@meridian.corp", "People Ops", "HR Director", "HR_MANAGER", "ACTIVE", "San Francisco", "2022-01-10", 148000, "emp-001"),
                ("emp-003", "EMP-1003", "Priya Nair", "priya.nair@meridian.corp", "Engineering", "Principal Engineer", "DEPARTMENT_LEAD", "ACTIVE", "London", "2021-08-01", 172000, "emp-001"),
                ("emp-004", "EMP-1004", "Jonas Lindqvist", "jonas.lindqvist@meridian.corp", "Engineering", "Staff Backend Engineer", "EMPLOYEE", "ACTIVE", "Stockholm", "2023-02-20", 142000, "emp-003"),
                ("emp-005", "EMP-1005", "Sofia Alvarez", "sofia.alvarez@meridian.corp", "Finance", "Financial Controller", "DEPARTMENT_LEAD", "ACTIVE", "Madrid", "2022-05-12", 136000, "emp-001"),
                ("emp-006", "EMP-1006", "David Okafor", "david.okafor@meridian.corp", "Product", "Senior Product Manager", "EMPLOYEE", "ON_LEAVE", "Toronto", "2023-07-03", 132000, "emp-001"),
                ("emp-007", "EMP-1007", "Hannah Richter", "hannah.richter@meridian.corp", "Legal", "Compliance Counsel", "EMPLOYEE", "ACTIVE", "Berlin", "2024-01-15", 128000, "emp-001"),
                ("emp-008", "EMP-1008", "Kenji Takahashi", "kenji.takahashi@meridian.corp", "Engineering", "Platform Engineer", "EMPLOYEE", "PROBATION", "Tokyo", "2026-10-01", 118000, "emp-003"),
            ]

            for emp in employees:
                conn.execute(
                    """
                    INSERT INTO employees (
                        id, employee_code, full_name, email, department, title,
                        role, status, location, hire_date, base_salary, manager_id,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*emp, now, now),
                )
                conn.execute(
                    """
                    INSERT INTO users (id, employee_id, email, password_hash, role, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?)
                    """,
                    (str(uuid.uuid4()), emp[0], emp[3], demo_pw, emp[6], now),
                )

            leaves = [
                ("lv-001", "emp-006", "ANNUAL", "2026-12-14", "2026-12-21", "Year-end family travel", "APPROVED", "emp-001", "Approved. Coverage confirmed.", now, now),
                ("lv-002", "emp-004", "SICK", "2026-12-18", "2026-12-19", "Medical appointment and recovery", "PENDING", None, None, now, now),
                ("lv-003", "emp-008", "ANNUAL", "2026-12-24", "2026-12-28", "Winter holiday break", "PENDING", None, None, now, now),
            ]
            for lv in leaves:
                conn.execute(
                    """
                    INSERT INTO leave_requests (
                        id, employee_id, type, start_date, end_date, reason,
                        status, reviewer_id, reviewer_note, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    lv,
                )

            conn.execute(
                """
                INSERT INTO audit_logs (id, actor_id, actor_email, action, target_type, target_id, details, ip_address, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), "system", "system@meridian.corp", "SYSTEM_SEED", "database", "ems.db", "Initial ISO 25010 seed completed", "127.0.0.1", now),
            )

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ? AND is_active = 1",
                (email.lower().strip(),),
            ).fetchone()
            return dict(row) if row else None

    def update_user_password(self, user_id: str, new_password_hash: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (new_password_hash, user_id),
            )
            return cur.rowcount > 0

    def list_employees(
        self,
        search: Optional[str] = None,
        department: Optional[str] = None,
        status: Optional[str] = None,
        sort_by: str = "employee_code",
        sort_order: str = "asc",
    ) -> List[Dict[str, Any]]:
        allowed_sort = {"employee_code", "full_name", "department", "hire_date", "status"}
        col = sort_by if sort_by in allowed_sort else "employee_code"
        direction = "DESC" if sort_order.lower() == "desc" else "ASC"

        clauses = ["1=1"]
        params: List[Any] = []
        if search:
            clauses.append("(full_name LIKE ? OR email LIKE ? OR employee_code LIKE ? OR title LIKE ?)")
            term = f"%{search.strip()}%"
            params.extend([term, term, term, term])
        if department:
            clauses.append("department = ?")
            params.append(department)
        if status:
            clauses.append("status = ?")
            params.append(status)

        query = f"SELECT * FROM employees WHERE {' AND '.join(clauses)} ORDER BY {col} {direction}"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    def get_employee(self, employee_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
            return dict(row) if row else None

    def create_employee(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = _utc_now()
        emp_id = str(uuid.uuid4())
        with self._connect() as conn:
            code = data.get("employee_code")
            if not code:
                count = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
                code = f"EMP-{1001 + count + 1}"
            conn.execute(
                """
                INSERT INTO employees (
                    id, employee_code, full_name, email, department, title,
                    role, status, location, hire_date, base_salary, manager_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    emp_id,
                    code,
                    data["full_name"],
                    data["email"].lower(),
                    data["department"],
                    data["title"],
                    data["role"],
                    data["status"],
                    data["location"],
                    data["hire_date"],
                    data["base_salary"],
                    data.get("manager_id"),
                    now,
                    now,
                ),
            )
        return self.get_employee(emp_id)  # type: ignore[return-value]

    def update_employee(self, employee_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed_fields = {
            "full_name", "email", "department", "title", "role",
            "status", "location", "hire_date", "base_salary", "manager_id",
        }
        filtered = {k: v for k, v in updates.items() if k in allowed_fields and v is not None}
        if not filtered:
            return self.get_employee(employee_id)
        if "email" in filtered:
            filtered["email"] = filtered["email"].lower()
        filtered["updated_at"] = _utc_now()

        set_clause = ", ".join(f"{k} = ?" for k in filtered)
        params = list(filtered.values()) + [employee_id]
        with self._connect() as conn:
            cur = conn.execute(f"UPDATE employees SET {set_clause} WHERE id = ?", params)
            if cur.rowcount == 0:
                return None
        return self.get_employee(employee_id)

    def delete_employee(self, employee_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM employees WHERE id = ?", (employee_id,))
            return cur.rowcount > 0

    def list_leaves(self, employee_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if employee_id:
                rows = conn.execute(
                    """
                    SELECT lr.*, e.full_name AS employee_name, e.department AS department
                    FROM leave_requests lr
                    JOIN employees e ON e.id = lr.employee_id
                    WHERE lr.employee_id = ?
                    ORDER BY lr.created_at DESC
                    """,
                    (employee_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT lr.*, e.full_name AS employee_name, e.department AS department
                    FROM leave_requests lr
                    JOIN employees e ON e.id = lr.employee_id
                    ORDER BY lr.created_at DESC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def create_leave(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = _utc_now()
        leave_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO leave_requests (
                    id, employee_id, type, start_date, end_date, reason,
                    status, reviewer_id, reviewer_note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'PENDING', NULL, NULL, ?, ?)
                """,
                (leave_id, data["employee_id"], data["type"], data["start_date"], data["end_date"], data["reason"], now, now),
            )
            row = conn.execute(
                """
                SELECT lr.*, e.full_name AS employee_name, e.department AS department
                FROM leave_requests lr
                JOIN employees e ON e.id = lr.employee_id
                WHERE lr.id = ?
                """,
                (leave_id,),
            ).fetchone()
            return dict(row)

    def review_leave(self, leave_id: str, status: str, reviewer_id: str, note: Optional[str]) -> Optional[Dict[str, Any]]:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE leave_requests
                SET status = ?, reviewer_id = ?, reviewer_note = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, reviewer_id, note, now, leave_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                """
                SELECT lr.*, e.full_name AS employee_name, e.department AS department
                FROM leave_requests lr
                JOIN employees e ON e.id = lr.employee_id
                WHERE lr.id = ?
                """,
                (leave_id,),
            ).fetchone()
            return dict(row)

    def log_audit(self, actor_id: str, actor_email: str, action: str, target_type: str, target_id: str, details: str, ip_address: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (id, actor_id, actor_email, action, target_type, target_id, details, ip_address, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), actor_id, actor_email, action, target_type, target_id, details, ip_address, _utc_now()),
            )

    def list_audit_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?",
                (min(max(limit, 1), 200),),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_avatar_path(self, employee_id: str, avatar_path: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            conn.execute(
                "UPDATE employees SET avatar_path = ?, updated_at = ? WHERE id = ?",
                (avatar_path, _utc_now(), employee_id),
            )
        return self.get_employee(employee_id)

    def is_conversation_member(self, conversation_id: str, employee_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id = ? AND employee_id = ?",
                (conversation_id, employee_id),
            ).fetchone()
            return row is not None

    def list_conversations(self, employee_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            convs = conn.execute(
                """
                SELECT c.*, cm.last_read_at
                FROM conversations c
                JOIN conversation_members cm ON cm.conversation_id = c.id
                WHERE cm.employee_id = ?
                ORDER BY c.updated_at DESC
                """,
                (employee_id,),
            ).fetchall()
            result: List[Dict[str, Any]] = []
            for c in convs:
                cd = dict(c)
                cid = cd["id"]
                members = conn.execute(
                    """
                    SELECT e.id, e.full_name, e.email, e.avatar_path
                    FROM conversation_members cm
                    JOIN employees e ON e.id = cm.employee_id
                    WHERE cm.conversation_id = ?
                    """,
                    (cid,),
                ).fetchall()
                cd["members"] = [dict(m) for m in members]
                last_msg = conn.execute(
                    """
                    SELECT m.*, e.full_name AS sender_name
                    FROM messages m
                    JOIN employees e ON e.id = m.sender_id
                    WHERE m.conversation_id = ?
                    ORDER BY m.created_at DESC
                    LIMIT 1
                    """,
                    (cid,),
                ).fetchone()
                cd["last_message"] = dict(last_msg) if last_msg else None
                last_read = cd.get("last_read_at") or ""
                unread = conn.execute(
                    """
                    SELECT COUNT(*) FROM messages
                    WHERE conversation_id = ? AND sender_id != ? AND created_at > ? AND deleted_at IS NULL
                    """,
                    (cid, employee_id, last_read),
                ).fetchone()[0]
                cd["unread_count"] = unread
                result.append(cd)
            return result

    def get_or_create_direct_chat(self, employee_id: str, peer_id: str) -> Dict[str, Any]:
        with self._connect() as conn:
            existing = conn.execute(
                """
                SELECT c.id FROM conversations c
                JOIN conversation_members m1 ON m1.conversation_id = c.id AND m1.employee_id = ?
                JOIN conversation_members m2 ON m2.conversation_id = c.id AND m2.employee_id = ?
                WHERE c.type = 'DIRECT'
                LIMIT 1
                """,
                (employee_id, peer_id),
            ).fetchone()
            if existing:
                cid = existing[0]
            else:
                now = _utc_now()
                cid = str(uuid.uuid4())
                conn.execute(
                    "INSERT INTO conversations (id, type, name, created_by, created_at, updated_at) VALUES (?, 'DIRECT', NULL, ?, ?, ?)",
                    (cid, employee_id, now, now),
                )
                for eid in {employee_id, peer_id}:
                    conn.execute(
                        "INSERT INTO conversation_members (conversation_id, employee_id, last_read_at, joined_at) VALUES (?, ?, ?, ?)",
                        (cid, eid, now, now),
                    )
        return next(c for c in self.list_conversations(employee_id) if c["id"] == cid)

    def create_group_chat(self, creator_id: str, name: str, member_ids: List[str]) -> Dict[str, Any]:
        now = _utc_now()
        cid = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, type, name, created_by, created_at, updated_at) VALUES (?, 'GROUP', ?, ?, ?, ?)",
                (cid, name, creator_id, now, now),
            )
            for eid in set(member_ids) | {creator_id}:
                conn.execute(
                    "INSERT OR IGNORE INTO conversation_members (conversation_id, employee_id, last_read_at, joined_at) VALUES (?, ?, ?, ?)",
                    (cid, eid, now, now),
                )
        return next(c for c in self.list_conversations(creator_id) if c["id"] == cid)

    def add_group_member(self, conversation_id: str, employee_id: str) -> bool:
        now = _utc_now()
        with self._connect() as conn:
            conv = conn.execute("SELECT type FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if not conv or conv[0] != "GROUP":
                return False
            conn.execute(
                "INSERT OR IGNORE INTO conversation_members (conversation_id, employee_id, last_read_at, joined_at) VALUES (?, ?, ?, ?)",
                (conversation_id, employee_id, now, now),
            )
            return True

    def list_messages(self, conversation_id: str, limit: int = 30, offset: int = 0) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.*, e.full_name AS sender_name, e.avatar_path AS sender_avatar
                FROM messages m
                JOIN employees e ON e.id = m.sender_id
                WHERE m.conversation_id = ?
                ORDER BY m.created_at DESC
                LIMIT ? OFFSET ?
                """,
                (conversation_id, limit, offset),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def send_message(self, conversation_id: str, sender_id: str, body: str) -> Dict[str, Any]:
        now = _utc_now()
        mid = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (id, conversation_id, sender_id, body, created_at) VALUES (?, ?, ?, ?, ?)",
                (mid, conversation_id, sender_id, body, now),
            )
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
            conn.execute(
                "UPDATE conversation_members SET last_read_at = ? WHERE conversation_id = ? AND employee_id = ?",
                (now, conversation_id, sender_id),
            )
            row = conn.execute(
                """
                SELECT m.*, e.full_name AS sender_name, e.avatar_path AS sender_avatar
                FROM messages m JOIN employees e ON e.id = m.sender_id
                WHERE m.id = ?
                """,
                (mid,),
            ).fetchone()
            return dict(row)

    def update_message(self, message_id: str, sender_id: str, body: str) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row:
                return None
            if row["sender_id"] != sender_id:
                return "FORBIDDEN"
            now = _utc_now()
            conn.execute(
                "UPDATE messages SET body = ?, edited_at = ? WHERE id = ?",
                (body, now, message_id),
            )
            updated = conn.execute(
                "SELECT m.*, e.full_name AS sender_name FROM messages m JOIN employees e ON e.id = m.sender_id WHERE m.id = ?",
                (message_id,),
            ).fetchone()
            return dict(updated)

    def delete_message(self, message_id: str, sender_id: str) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row:
                return None
            if row["sender_id"] != sender_id:
                return "FORBIDDEN"
            now = _utc_now()
            conn.execute(
                "UPDATE messages SET body = '[deleted]', deleted_at = ? WHERE id = ?",
                (now, message_id),
            )
            return True

    def mark_conversation_read(self, conversation_id: str, employee_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE conversation_members SET last_read_at = ? WHERE conversation_id = ? AND employee_id = ?",
                (_utc_now(), conversation_id, employee_id),
            )

    def create_attendance_session(self, data: Dict[str, Any], created_by: str) -> Dict[str, Any]:
        sid = str(uuid.uuid4())
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO attendance_sessions (id, title, session_date, window_start, window_end, is_active, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (sid, data["title"], data["session_date"], data["window_start"], data["window_end"], created_by, now),
            )
            row = conn.execute("SELECT * FROM attendance_sessions WHERE id = ?", (sid,)).fetchone()
            return dict(row)

    def list_attendance_sessions(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM attendance_sessions ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

    def get_attendance_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM attendance_sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def check_in_attendance(self, session_id: str, employee_id: str, status_val: str = "PRESENT") -> Dict[str, Any]:
        now = _utc_now()
        rid = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO attendance_records (id, session_id, employee_id, status, checked_in_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (rid, session_id, employee_id, status_val, now, now, now),
            )
            row = conn.execute(
                """
                SELECT ar.*, e.full_name AS employee_name, e.department AS department, s.title AS session_title
                FROM attendance_records ar
                JOIN employees e ON e.id = ar.employee_id
                JOIN attendance_sessions s ON s.id = ar.session_id
                WHERE ar.id = ?
                """,
                (rid,),
            ).fetchone()
            return dict(row)

    def list_attendance_records(self, employee_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            q = """
                SELECT ar.*, e.full_name AS employee_name, e.department AS department, s.title AS session_title
                FROM attendance_records ar
                JOIN employees e ON e.id = ar.employee_id
                JOIN attendance_sessions s ON s.id = ar.session_id
            """
            if employee_id:
                rows = conn.execute(q + " WHERE ar.employee_id = ? ORDER BY ar.checked_in_at DESC", (employee_id,)).fetchall()
            else:
                rows = conn.execute(q + " ORDER BY ar.checked_in_at DESC").fetchall()
            return [dict(r) for r in rows]

    def correct_attendance_record(self, record_id: str, status_val: str, corrected_by: str, reason: str) -> Optional[Dict[str, Any]]:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE attendance_records
                SET status = ?, corrected_by = ?, correction_reason = ?, updated_at = ?
                WHERE id = ?
                """,
                (status_val, corrected_by, reason, now, record_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                """
                SELECT ar.*, e.full_name AS employee_name, e.department AS department, s.title AS session_title
                FROM attendance_records ar
                JOIN employees e ON e.id = ar.employee_id
                JOIN attendance_sessions s ON s.id = ar.session_id
                WHERE ar.id = ?
                """,
                (record_id,),
            ).fetchone()
            return dict(row)
