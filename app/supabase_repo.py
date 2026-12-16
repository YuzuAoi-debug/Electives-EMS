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
