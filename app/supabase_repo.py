from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from supabase import Client, create_client

from app.security import hash_password


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SupabaseEMSRepository:
    """
    Supabase (PostgreSQL) repository implementing the exact same interface as EMSRepository.
    Uses SUPABASE_SECRET_KEY server-side only; never exposed to the browser.
    """

    def __init__(self, url: str, secret_key: str) -> None:
        self.client: Client = create_client(url, secret_key)
        self._seed_if_empty()

    def _seed_if_empty(self) -> None:
        res = self.client.table("employees").select("id", count="exact").limit(1).execute()
        if (res.count or 0) > 0:
            return

        now = _utc_now()
        demo_pw = hash_password("Password123!")

        employees = [
            {"id": "emp-001", "employee_code": "EMP-1001", "full_name": "Elena Vance", "email": "elena.vance@meridian.corp", "department": "Operations", "title": "VP of Operations", "role": "ADMIN", "status": "ACTIVE", "location": "New York", "hire_date": "2021-03-15", "base_salary": 185000, "manager_id": None, "created_at": now, "updated_at": now},
            {"id": "emp-002", "employee_code": "EMP-1002", "full_name": "Marcus Chen", "email": "marcus.chen@meridian.corp", "department": "People Ops", "title": "HR Director", "role": "HR_MANAGER", "status": "ACTIVE", "location": "San Francisco", "hire_date": "2022-01-10", "base_salary": 148000, "manager_id": "emp-001", "created_at": now, "updated_at": now},
            {"id": "emp-003", "employee_code": "EMP-1003", "full_name": "Priya Nair", "email": "priya.nair@meridian.corp", "department": "Engineering", "title": "Principal Engineer", "role": "DEPARTMENT_LEAD", "status": "ACTIVE", "location": "London", "hire_date": "2021-08-01", "base_salary": 172000, "manager_id": "emp-001", "created_at": now, "updated_at": now},
            {"id": "emp-004", "employee_code": "EMP-1004", "full_name": "Jonas Lindqvist", "email": "jonas.lindqvist@meridian.corp", "department": "Engineering", "title": "Staff Backend Engineer", "role": "EMPLOYEE", "status": "ACTIVE", "location": "Stockholm", "hire_date": "2023-02-20", "base_salary": 142000, "manager_id": "emp-003", "created_at": now, "updated_at": now},
            {"id": "emp-005", "employee_code": "EMP-1005", "full_name": "Sofia Alvarez", "email": "sofia.alvarez@meridian.corp", "department": "Finance", "title": "Financial Controller", "role": "DEPARTMENT_LEAD", "status": "ACTIVE", "location": "Madrid", "hire_date": "2022-05-12", "base_salary": 136000, "manager_id": "emp-001", "created_at": now, "updated_at": now},
            {"id": "emp-006", "employee_code": "EMP-1006", "full_name": "David Okafor", "email": "david.okafor@meridian.corp", "department": "Product", "title": "Senior Product Manager", "role": "EMPLOYEE", "status": "ON_LEAVE", "location": "Toronto", "hire_date": "2023-07-03", "base_salary": 132000, "manager_id": "emp-001", "created_at": now, "updated_at": now},
            {"id": "emp-007", "employee_code": "EMP-1007", "full_name": "Hannah Richter", "email": "hannah.richter@meridian.corp", "department": "Legal", "title": "Compliance Counsel", "role": "EMPLOYEE", "status": "ACTIVE", "location": "Berlin", "hire_date": "2024-01-15", "base_salary": 128000, "manager_id": "emp-001", "created_at": now, "updated_at": now},
            {"id": "emp-008", "employee_code": "EMP-1008", "full_name": "Kenji Takahashi", "email": "kenji.takahashi@meridian.corp", "department": "Engineering", "title": "Platform Engineer", "role": "EMPLOYEE", "status": "PROBATION", "location": "Tokyo", "hire_date": "2026-10-01", "base_salary": 118000, "manager_id": "emp-003", "created_at": now, "updated_at": now},
        ]
        self.client.table("employees").insert(employees).execute()

        users = [
            {
                "id": str(uuid.uuid4()),
                "employee_id": e["id"],
                "email": e["email"],
                "password_hash": demo_pw,
                "role": e["role"],
                "is_active": 1,
                "created_at": now,
            }
            for e in employees
        ]
        self.client.table("users").insert(users).execute()

        leaves = [
            {"id": "lv-001", "employee_id": "emp-006", "type": "ANNUAL", "start_date": "2026-12-14", "end_date": "2026-12-21", "reason": "Year-end family travel", "status": "APPROVED", "reviewer_id": "emp-001", "reviewer_note": "Approved. Coverage confirmed.", "created_at": now, "updated_at": now},
            {"id": "lv-002", "employee_id": "emp-004", "type": "SICK", "start_date": "2026-12-18", "end_date": "2026-12-19", "reason": "Medical appointment and recovery", "status": "PENDING", "reviewer_id": None, "reviewer_note": None, "created_at": now, "updated_at": now},
            {"id": "lv-003", "employee_id": "emp-008", "type": "ANNUAL", "start_date": "2026-12-24", "end_date": "2026-12-28", "reason": "Winter holiday break", "status": "PENDING", "reviewer_id": None, "reviewer_note": None, "created_at": now, "updated_at": now},
        ]
        self.client.table("leave_requests").insert(leaves).execute()

        self.log_audit("system", "system@meridian.corp", "SYSTEM_SEED", "database", "supabase", "Initial ISO 25010 seed completed", "127.0.0.1")

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("users")
            .select("*")
            .eq("email", email.lower().strip())
            .eq("is_active", 1)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def update_user_password(self, user_id: str, new_password_hash: str) -> bool:
        res = (
            self.client.table("users")
            .update({"password_hash": new_password_hash})
            .eq("id", user_id)
            .execute()
        )
        return bool(res.data)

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
        desc = sort_order.lower() == "desc"

        q = self.client.table("employees").select("*")
        if department:
            q = q.eq("department", department)
        if status:
            q = q.eq("status", status)
        if search:
            term = search.strip()
            q = q.or_(
                f"full_name.ilike.%{term}%,email.ilike.%{term}%,employee_code.ilike.%{term}%,title.ilike.%{term}%"
            )
        res = q.order(col, desc=desc).execute()
        return res.data or []

    def get_employee(self, employee_id: str) -> Optional[Dict[str, Any]]:
        res = self.client.table("employees").select("*").eq("id", employee_id).limit(1).execute()
        return res.data[0] if res.data else None

    def create_employee(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = _utc_now()
        emp_id = str(uuid.uuid4())
        code = data.get("employee_code")
        if not code:
            count_res = self.client.table("employees").select("id", count="exact").limit(1).execute()
            code = f"EMP-{1001 + (count_res.count or 0) + 1}"

        row = {
            "id": emp_id,
            "employee_code": code,
            "full_name": data["full_name"],
            "email": data["email"].lower(),
            "department": data["department"],
            "title": data["title"],
            "role": data["role"],
            "status": data["status"],
            "location": data["location"],
            "hire_date": data["hire_date"],
            "base_salary": data["base_salary"],
            "manager_id": data.get("manager_id"),
            "created_at": now,
            "updated_at": now,
        }
        res = self.client.table("employees").insert(row).execute()
        return res.data[0]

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

        res = self.client.table("employees").update(filtered).eq("id", employee_id).execute()
        return res.data[0] if res.data else None

    def delete_employee(self, employee_id: str) -> bool:
        res = self.client.table("employees").delete().eq("id", employee_id).execute()
        return bool(res.data)

    def _enrich_leaves(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not rows:
            return []
        emps = self.client.table("employees").select("id,full_name,department").execute().data or []
        emp_map = {e["id"]: e for e in emps}
        for r in rows:
            emp = emp_map.get(r["employee_id"], {})
            r["employee_name"] = emp.get("full_name", r["employee_id"])
            r["department"] = emp.get("department", "-")
        return rows

    def list_leaves(self, employee_id: Optional[str] = None) -> List[Dict[str, Any]]:
        q = self.client.table("leave_requests").select("*")
        if employee_id:
            q = q.eq("employee_id", employee_id)
        res = q.order("created_at", desc=True).execute()
        return self._enrich_leaves(res.data or [])

    def create_leave(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = _utc_now()
        row = {
            "id": str(uuid.uuid4()),
            "employee_id": data["employee_id"],
            "type": data["type"],
            "start_date": data["start_date"],
            "end_date": data["end_date"],
            "reason": data["reason"],
            "status": "PENDING",
            "reviewer_id": None,
            "reviewer_note": None,
            "created_at": now,
            "updated_at": now,
        }
        res = self.client.table("leave_requests").insert(row).execute()
        return self._enrich_leaves(res.data)[0]

    def review_leave(self, leave_id: str, status: str, reviewer_id: str, note: Optional[str]) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("leave_requests")
            .update({
                "status": status,
                "reviewer_id": reviewer_id,
                "reviewer_note": note,
                "updated_at": _utc_now(),
            })
            .eq("id", leave_id)
            .execute()
        )
        if not res.data:
            return None
        return self._enrich_leaves(res.data)[0]

    def log_audit(self, actor_id: str, actor_email: str, action: str, target_type: str, target_id: str, details: str, ip_address: str) -> None:
        self.client.table("audit_logs").insert({
            "id": str(uuid.uuid4()),
            "actor_id": actor_id,
            "actor_email": actor_email,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": details,
            "ip_address": ip_address,
            "created_at": _utc_now(),
        }).execute()

    def list_audit_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        res = (
            self.client.table("audit_logs")
            .select("*")
            .order("created_at", desc=True)
            .limit(min(max(limit, 1), 200))
            .execute()
        )
        return res.data or []

    def update_avatar_path(self, employee_id: str, avatar_path: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("employees")
            .update({"avatar_path": avatar_path, "updated_at": _utc_now()})
            .eq("id", employee_id)
            .execute()
        )
        return res.data[0] if res.data else None

    def upload_avatar_bytes(self, storage_path: str, data: bytes, content_type: str) -> None:
        self.client.storage.from_("avatars").upload(
            storage_path,
            data,
            file_options={"content-type": content_type, "upsert": "true"},
        )

    def download_avatar_bytes(self, storage_path: str) -> Optional[bytes]:
        try:
            return self.client.storage.from_("avatars").download(storage_path)
        except Exception:
            return None

    def is_conversation_member(self, conversation_id: str, employee_id: str) -> bool:
        res = (
            self.client.table("conversation_members")
            .select("conversation_id")
            .eq("conversation_id", conversation_id)
            .eq("employee_id", employee_id)
            .limit(1)
            .execute()
        )
        return bool(res.data)

    def list_conversations(self, employee_id: str) -> List[Dict[str, Any]]:
        mem_res = (
            self.client.table("conversation_members")
            .select("conversation_id,last_read_at")
            .eq("employee_id", employee_id)
            .execute()
        )
        if not mem_res.data:
            return []
        read_map = {r["conversation_id"]: r.get("last_read_at") or "" for r in mem_res.data}
        cids = list(read_map.keys())
        convs = (
            self.client.table("conversations")
            .select("*")
            .in_("id", cids)
            .order("updated_at", desc=True)
            .execute()
        ).data or []

        emps = {
            e["id"]: e
            for e in (self.client.table("employees").select("id,full_name,email,avatar_path").execute().data or [])
        }
        all_members = (
            self.client.table("conversation_members")
            .select("conversation_id,employee_id")
            .in_("conversation_id", cids)
            .execute()
        ).data or []

        result: List[Dict[str, Any]] = []
        for c in convs:
            cid = c["id"]
            c["last_read_at"] = read_map.get(cid)
            c["members"] = [emps[m["employee_id"]] for m in all_members if m["conversation_id"] == cid and m["employee_id"] in emps]
            last_msgs = (
                self.client.table("messages")
                .select("*")
                .eq("conversation_id", cid)
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            ).data or []
            if last_msgs:
                lm = last_msgs[0]
                lm["sender_name"] = emps.get(lm["sender_id"], {}).get("full_name", lm["sender_id"])
                c["last_message"] = lm
            else:
                c["last_message"] = None

            unread_res = (
                self.client.table("messages")
                .select("id", count="exact")
                .eq("conversation_id", cid)
                .neq("sender_id", employee_id)
                .gt("created_at", read_map.get(cid) or "")
                .is_("deleted_at", "null")
                .execute()
            )
            c["unread_count"] = unread_res.count or 0
            result.append(c)
        return result

    def get_or_create_direct_chat(self, employee_id: str, peer_id: str) -> Dict[str, Any]:
        for conv in self.list_conversations(employee_id):
            if conv["type"] == "DIRECT":
                m_ids = {m["id"] for m in conv["members"]}
                if peer_id in m_ids and len(m_ids) <= 2:
                    return conv
        now = _utc_now()
        cid = str(uuid.uuid4())
        self.client.table("conversations").insert({
            "id": cid, "type": "DIRECT",
            "created_by": employee_id, "created_at": now, "updated_at": now,
        }).execute()
        self.client.table("conversation_members").insert([
            {"conversation_id": cid, "employee_id": eid, "last_read_at": now, "joined_at": now}
            for eid in {employee_id, peer_id}
        ]).execute()
        return next(c for c in self.list_conversations(employee_id) if c["id"] == cid)

    def create_group_chat(self, creator_id: str, name: str, member_ids: List[str]) -> Dict[str, Any]:
        now = _utc_now()
        cid = str(uuid.uuid4())
        self.client.table("conversations").insert({
            "id": cid, "type": "GROUP", "name": name,
            "created_by": creator_id, "created_at": now, "updated_at": now,
        }).execute()
        self.client.table("conversation_members").insert([
            {"conversation_id": cid, "employee_id": eid, "last_read_at": now, "joined_at": now}
            for eid in set(member_ids) | {creator_id}
        ]).execute()
        return next(c for c in self.list_conversations(creator_id) if c["id"] == cid)

    def add_group_member(self, conversation_id: str, employee_id: str) -> bool:
        conv = self.client.table("conversations").select("type").eq("id", conversation_id).limit(1).execute()
        if not conv.data or conv.data[0]["type"] != "GROUP":
            return False
        self.client.table("conversation_members").upsert({
            "conversation_id": conversation_id, "employee_id": employee_id,
            "last_read_at": _utc_now(), "joined_at": _utc_now(),
        }).execute()
        return True

    def list_messages(self, conversation_id: str, limit: int = 30, offset: int = 0) -> List[Dict[str, Any]]:
        rows = (
            self.client.table("messages")
            .select("*")
            .eq("conversation_id", conversation_id)
            .order("created_at", desc=True)
            .range(offset, offset + limit - 1)
            .execute()
        ).data or []
        emps = {
            e["id"]: e
            for e in (self.client.table("employees").select("id,full_name,avatar_path").execute().data or [])
        }
        for r in rows:
            emp = emps.get(r["sender_id"], {})
            r["sender_name"] = emp.get("full_name", r["sender_id"])
            r["sender_avatar"] = emp.get("avatar_path")
        return list(reversed(rows))

    def send_message(self, conversation_id: str, sender_id: str, body: str) -> Dict[str, Any]:
        now = _utc_now()
        mid = str(uuid.uuid4())
        res = self.client.table("messages").insert({
            "id": mid, "conversation_id": conversation_id,
            "sender_id": sender_id, "body": body, "created_at": now,
        }).execute()
        self.client.table("conversations").update({"updated_at": now}).eq("id", conversation_id).execute()
        self.client.table("conversation_members").update({"last_read_at": now}).eq("conversation_id", conversation_id).eq("employee_id", sender_id).execute()
        msg = res.data[0]
        emp = self.get_employee(sender_id) or {}
        msg["sender_name"] = emp.get("full_name", sender_id)
        msg["sender_avatar"] = emp.get("avatar_path")
        return msg

    def update_message(self, message_id: str, sender_id: str, body: str) -> Any:
        existing = self.client.table("messages").select("*").eq("id", message_id).limit(1).execute()
        if not existing.data:
            return None
        if existing.data[0]["sender_id"] != sender_id:
            return "FORBIDDEN"
        res = self.client.table("messages").update({"body": body, "edited_at": _utc_now()}).eq("id", message_id).execute()
        msg = res.data[0]
        emp = self.get_employee(sender_id) or {}
        msg["sender_name"] = emp.get("full_name", sender_id)
        return msg

    def delete_message(self, message_id: str, sender_id: str) -> Any:
        existing = self.client.table("messages").select("*").eq("id", message_id).limit(1).execute()
        if not existing.data:
            return None
        if existing.data[0]["sender_id"] != sender_id:
            return "FORBIDDEN"
        self.client.table("messages").update({"body": "[deleted]", "deleted_at": _utc_now()}).eq("id", message_id).execute()
        return True

    def mark_conversation_read(self, conversation_id: str, employee_id: str) -> None:
        self.client.table("conversation_members").update({"last_read_at": _utc_now()}).eq("conversation_id", conversation_id).eq("employee_id", employee_id).execute()

    def create_attendance_session(self, data: Dict[str, Any], created_by: str) -> Dict[str, Any]:
        sid = str(uuid.uuid4())
        now = _utc_now()
        res = self.client.table("attendance_sessions").insert({
            "id": sid, "title": data["title"], "session_date": data["session_date"],
            "window_start": data["window_start"], "window_end": data["window_end"],
            "is_active": 1, "created_by": created_by, "created_at": now,
        }).execute()
        return res.data[0]

    def list_attendance_sessions(self) -> List[Dict[str, Any]]:
        return (self.client.table("attendance_sessions").select("*").order("created_at", desc=True).execute()).data or []

    def get_attendance_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        res = self.client.table("attendance_sessions").select("*").eq("id", session_id).limit(1).execute()
        return res.data[0] if res.data else None

    def _enrich_attendance(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not rows:
            return []
        emps = {e["id"]: e for e in (self.client.table("employees").select("id,full_name,department").execute().data or [])}
        sess = {s["id"]: s for s in (self.client.table("attendance_sessions").select("id,title").execute().data or [])}
        for r in rows:
            emp = emps.get(r["employee_id"], {})
            r["employee_name"] = emp.get("full_name", r["employee_id"])
            r["department"] = emp.get("department", "-")
            r["session_title"] = sess.get(r["session_id"], {}).get("title", r["session_id"])
        return rows

    def check_in_attendance(self, session_id: str, employee_id: str, status_val: str = "PRESENT") -> Dict[str, Any]:
        now = _utc_now()
        res = self.client.table("attendance_records").insert({
            "id": str(uuid.uuid4()), "session_id": session_id, "employee_id": employee_id,
            "status": status_val, "checked_in_at": now, "created_at": now, "updated_at": now,
        }).execute()
        return self._enrich_attendance(res.data)[0]

    def list_attendance_records(self, employee_id: Optional[str] = None) -> List[Dict[str, Any]]:
        q = self.client.table("attendance_records").select("*")
        if employee_id:
            q = q.eq("employee_id", employee_id)
        rows = q.order("checked_in_at", desc=True).execute().data or []
        return self._enrich_attendance(rows)

    def correct_attendance_record(self, record_id: str, status_val: str, corrected_by: str, reason: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("attendance_records")
            .update({"status": status_val, "corrected_by": corrected_by, "correction_reason": reason, "updated_at": _utc_now()})
            .eq("id", record_id)
            .execute()
        )
        if not res.data:
            return None
        return self._enrich_attendance(res.data)[0]
