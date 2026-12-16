from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from postgrest.exceptions import APIError

from app.db import EMSRepository
from app.schemas import (
    AttendanceCheckInRequest,
    AttendanceCorrectionRequest,
    AttendanceSessionCreate,
    DirectChatCreate,
    EmployeeCreate,
    EmployeeUpdate,
    GroupChatCreate,
    GroupMemberAdd,
    LeaveCreate,
    LeaveReview,
    LoginRequest,
    MessageCreate,
    MessageUpdate,
    PasswordChangeRequest,
)
from app.supabase_repo import SupabaseEMSRepository
from app.security import (
    SECURITY_HEADERS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    AccountLockout,
    RateLimiter,
    create_qr_token,
    create_session_token,
    hash_password,
    has_permission,
    verify_password,
    verify_qr_token,
    verify_session_token,
)

PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"


def create_app(db_path: Optional[str] = None) -> FastAPI:
    load_dotenv()
    app = FastAPI(title="Meridian EMS", version="1.0.0", docs_url="/api/docs", redoc_url=None)
    supabase_url = os.environ.get("SUPABASE_URL")
    supabase_secret = os.environ.get("SUPABASE_SECRET_KEY")
    if db_path is not None:
        repo: Any = EMSRepository(db_path=db_path)
    else:
        if not supabase_url or not supabase_secret:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SECRET_KEY must be set in .env")
        repo = SupabaseEMSRepository(supabase_url, supabase_secret)
    limiter = RateLimiter()
    lockout = AccountLockout(max_attempts=5, lockout_seconds=900)

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        client_ip = request.client.host if request.client else "unknown"
        path = request.url.path

        if path == "/api/auth/login" and request.method == "POST":
            allowed, retry = limiter.check(client_ip, "login", max_requests=10, window_seconds=60)
            if not allowed:
                return JSONResponse(
                    {"detail": "Too many login attempts. Try again later."},
                    status_code=429,
                    headers={"Retry-After": str(retry), **SECURITY_HEADERS},
                )
        elif path.startswith("/api/"):
            allowed, retry = limiter.check(client_ip, "api", max_requests=120, window_seconds=60)
            if not allowed:
                return JSONResponse(
                    {"detail": "Rate limit exceeded."},
                    status_code=429,
                    headers={"Retry-After": str(retry), **SECURITY_HEADERS},
                )

        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers[k] = v
        return response

    def get_current_user(request: Request) -> Dict[str, Any]:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
        payload = verify_session_token(token)
        if not payload:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
        return payload

    def require_permission(permission: str):
        def _checker(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
            if not has_permission(str(user["role"]), permission):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
            return user

        return _checker

    def _redact_employee(emp: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
        can_see_comp = has_permission(str(user["role"]), "employees:read_compensation") or emp["id"] == user["eid"]
        if not can_see_comp:
            emp = {**emp, "base_salary": None}
        return emp

    @app.get("/api/health")
    def health():
        return {"status": "ok", "standard": "ISO/IEC 25010"}

    @app.post("/api/auth/login")
    def login(body: LoginRequest, request: Request, response: Response):
        ip = request.client.host if request.client else "unknown"
        locked, retry = lockout.is_locked(body.email)
        if locked:
            raise HTTPException(
                status_code=423,
                detail=f"Account temporarily locked due to repeated failed attempts. Try again in {retry}s.",
                headers={"Retry-After": str(retry)},
            )

        user = repo.get_user_by_email(body.email)
        if not user or not verify_password(body.password, user["password_hash"]):
            now_locked, lock_secs = lockout.record_failure(body.email)
            if now_locked:
                repo.log_audit("system", body.email, "AUTH_LOCKOUT", "user", body.email, f"Locked for {lock_secs}s after 5 failed attempts", ip)
                raise HTTPException(
                    status_code=423,
                    detail=f"Account locked for {lock_secs}s due to repeated failed login attempts.",
                    headers={"Retry-After": str(lock_secs)},
                )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

        lockout.reset(body.email)
        token = create_session_token(user["id"], user["employee_id"], user["email"], user["role"])
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            max_age=SESSION_TTL_SECONDS,
            path="/",
        )
        repo.log_audit(user["id"], user["email"], "AUTH_LOGIN", "user", user["id"], "Session started", ip)
        return {
            "user": {
                "id": user["id"],
                "employee_id": user["employee_id"],
                "email": user["email"],
                "role": user["role"],
            }
        }

    @app.patch("/api/auth/password")
    def change_password(
        body: PasswordChangeRequest,
        request: Request,
        user: Dict[str, Any] = Depends(get_current_user),
    ):
        db_user = repo.get_user_by_email(str(user["email"]))
        if not db_user or not verify_password(body.current_password, db_user["password_hash"]):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
        new_hash = hash_password(body.new_password)
        repo.update_user_password(str(user["uid"]), new_hash)
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "AUTH_PASSWORD_CHANGE", "user", str(user["uid"]), "Password updated", ip)
        return {"ok": True}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if token:
            payload = verify_session_token(token)
            if payload:
                ip = request.client.host if request.client else "unknown"
                repo.log_audit(str(payload["uid"]), str(payload["email"]), "AUTH_LOGOUT", "user", str(payload["uid"]), "Session ended", ip)
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(user: Dict[str, Any] = Depends(get_current_user)):
        return {"user": user}

    @app.get("/api/employees")
    def list_employees(
        search: Optional[str] = Query(default=None, max_length=80),
        department: Optional[str] = Query(default=None, max_length=40),
        status_filter: Optional[str] = Query(default=None, alias="status", max_length=20),
        sort_by: str = Query(default="employee_code"),
        sort_order: str = Query(default="asc"),
        user: Dict[str, Any] = Depends(require_permission("employees:read")),
    ):
        rows = repo.list_employees(
            search=search,
            department=department,
            status=status_filter,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        return {"items": [_redact_employee(r, user) for r in rows], "total": len(rows)}

    @app.post("/api/employees", status_code=status.HTTP_201_CREATED)
    def create_employee(
        body: EmployeeCreate,
        request: Request,
        user: Dict[str, Any] = Depends(require_permission("employees:write")),
    ):
        try:
            emp = repo.create_employee(body.model_dump())
        except (sqlite3.IntegrityError, APIError):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Employee email or code already exists")
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "EMPLOYEE_CREATE", "employee", emp["id"], f"Created {emp['full_name']} ({emp['employee_code']})", ip)
        return {"item": emp}

    @app.patch("/api/employees/{employee_id}")
    def update_employee(
        employee_id: str,
        body: EmployeeUpdate,
        request: Request,
        user: Dict[str, Any] = Depends(require_permission("employees:write")),
    ):
        try:
            emp = repo.update_employee(employee_id, body.model_dump(exclude_unset=True))
        except (sqlite3.IntegrityError, APIError):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already in use")
        if not emp:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found")
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "EMPLOYEE_UPDATE", "employee", employee_id, f"Updated fields: {', '.join(body.model_dump(exclude_unset=True).keys())}", ip)
        return {"item": emp}

    @app.delete("/api/employees/{employee_id}")
    def delete_employee(
        employee_id: str,
        request: Request,
        user: Dict[str, Any] = Depends(require_permission("employees:delete")),
    ):
        if employee_id == user["eid"]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete your own active account")
        deleted = repo.delete_employee(employee_id)     
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found")
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "EMPLOYEE_DELETE", "employee", employee_id, "Deleted employee record", ip)
        return {"ok": True}

    @app.get("/api/leaves")
    def list_leaves(user: Dict[str, Any] = Depends(require_permission("leaves:read"))):
        if user["role"] == "EMPLOYEE":
            rows = repo.list_leaves(employee_id=str(user["eid"]))
        else:
            rows = repo.list_leaves()
        return {"items": rows, "total": len(rows)}

    @app.post("/api/leaves", status_code=status.HTTP_201_CREATED)
    def create_leave(
        body: LeaveCreate,
        request: Request,
        user: Dict[str, Any] = Depends(require_permission("leaves:create")),
    ):
        if user["role"] == "EMPLOYEE" and body.employee_id != user["eid"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Employees can only submit leave for themselves")
        if not repo.get_employee(body.employee_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found")
        existing = repo.list_leaves(employee_id=body.employee_id)
        for lv in existing:
            if lv["status"] in ("PENDING", "APPROVED"):
                if not (body.end_date < lv["start_date"] or body.start_date > lv["end_date"]):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Leave dates overlap with an existing pending or approved request",
                    )
        leave = repo.create_leave(body.model_dump())
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "LEAVE_CREATE", "leave_request", leave["id"], f"{body.type} {body.start_date}..{body.end_date}", ip)
        return {"item": leave}

    @app.patch("/api/leaves/{leave_id}/review")
    def review_leave(
        leave_id: str,
        body: LeaveReview,
        request: Request,
        user: Dict[str, Any] = Depends(require_permission("leaves:review")),
    ):
        existing = next((lv for lv in repo.list_leaves() if lv["id"] == leave_id), None)
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Leave request not found")
        if existing["status"] != "PENDING":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Leave request already {existing['status']}")
        leave = repo.review_leave(leave_id, body.status, str(user["eid"]), body.reviewer_note)
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "LEAVE_REVIEW", "leave_request", leave_id, f"Marked {body.status}", ip)
        return {"item": leave}

    @app.get("/api/audit-logs")
    def get_audit_logs(
        limit: int = Query(default=50, ge=1, le=200),
        user: Dict[str, Any] = Depends(require_permission("audit:read")),
    ):
        return {"items": repo.list_audit_logs(limit=limit)}

    @app.get("/api/analytics")
    def get_analytics(user: Dict[str, Any] = Depends(require_permission("employees:read"))):
        employees = repo.list_employees()
        leaves = repo.list_leaves() if user["role"] != "EMPLOYEE" else repo.list_leaves(employee_id=str(user["eid"]))

        dept_counts = Counter(e["department"] for e in employees)
        status_counts = Counter(e["status"] for e in employees)

        monthly_leaves: Dict[str, int] = defaultdict(int)
        for lv in leaves:
            month_key = str(lv["start_date"])[:7]
            monthly_leaves[month_key] += 1

        salary_bands = None
        if has_permission(str(user["role"]), "employees:read_compensation"):
            by_dept: Dict[str, List[int]] = defaultdict(list)
            for e in employees:
                if e.get("base_salary") is not None:
                    by_dept[e["department"]].append(int(e["base_salary"]))
            salary_bands = [
                {
                    "department": dept,
                    "count": len(vals),
                    "min": min(vals),
                    "avg": round(sum(vals) / len(vals)),
                    "max": max(vals),
                }
                for dept, vals in sorted(by_dept.items())
            ]

        return {
            "by_department": [{"department": k, "count": v} for k, v in sorted(dept_counts.items())],
            "by_status": [{"status": k, "count": v} for k, v in sorted(status_counts.items())],
            "monthly_leaves": [{"month": k, "count": v} for k, v in sorted(monthly_leaves.items())],
            "salary_bands": salary_bands,
        }

    @app.get("/api/leaves/balances")
    def get_leave_balances(
        year: Optional[int] = Query(default=None, ge=2000, le=2100),
        user: Dict[str, Any] = Depends(require_permission("leaves:read")),
    ):
        target_year = year or datetime.now(timezone.utc).year
        allowances = {"ANNUAL": 20, "SICK": 10, "PARENTAL": 60, "UNPAID": 30}
        raw_quotas = os.environ.get("LEAVE_QUOTAS_JSON")
        if raw_quotas:
            try:
                parsed = json.loads(raw_quotas)
                for k in allowances:
                    if isinstance(parsed.get(k), int) and parsed[k] >= 0:
                        allowances[k] = parsed[k]
            except Exception:
                pass

        year_start = date(target_year, 1, 1)
        year_end = date(target_year, 12, 31)
        leaves = repo.list_leaves(employee_id=str(user["eid"]))
        used: Dict[str, int] = defaultdict(int)
        for lv in leaves:
            if lv["status"] == "APPROVED":
                d1 = max(date.fromisoformat(lv["start_date"]), year_start)
                d2 = min(date.fromisoformat(lv["end_date"]), year_end)
                if d2 >= d1:
                    used[lv["type"]] += (d2 - d1).days + 1
        return {
            "year": target_year,
            "balances": [
                {
                    "type": ltype,
                    "allowance": total,
                    "used": used[ltype],
                    "remaining": max(0, total - used[ltype]),
                }
                for ltype, total in allowances.items()
            ],
        }

    def _csv_response(filename: str, headers: List[str], rows: List[List[Any]]) -> StreamingResponse:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerows(rows)
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/employees/export")
    def export_employees(user: Dict[str, Any] = Depends(require_permission("employees:read"))):
        rows = [_redact_employee(r, user) for r in repo.list_employees()]
        headers = ["employee_code", "full_name", "email", "department", "title", "role", "status", "location", "hire_date", "base_salary"]
        data_rows = [[r.get(h, "") for h in headers] for r in rows]
        return _csv_response("meridian-employees.csv", headers, data_rows)

    @app.get("/api/leaves/export")
    def export_leaves(user: Dict[str, Any] = Depends(require_permission("leaves:read"))):
        rows = repo.list_leaves() if user["role"] != "EMPLOYEE" else repo.list_leaves(employee_id=str(user["eid"]))
        headers = ["id", "employee_name", "department", "type", "start_date", "end_date", "status", "reason", "reviewer_note"]
        data_rows = [[r.get(h, "") for h in headers] for r in rows]
        return _csv_response("meridian-leaves.csv", headers, data_rows)

    @app.get("/api/audit-logs/export")
    def export_audit_logs(user: Dict[str, Any] = Depends(require_permission("audit:read"))):
        rows = repo.list_audit_logs(limit=200)
        headers = ["created_at", "actor_email", "action", "target_type", "target_id", "details", "ip_address"]
        data_rows = [[r.get(h, "") for h in headers] for r in rows]
        return _csv_response("meridian-audit-logs.csv", headers, data_rows)

    @app.post("/api/employees/import")
    async def import_employees(
        request: Request,
        file: UploadFile = File(...),
        user: Dict[str, Any] = Depends(require_permission("employees:write")),
    ):
        raw = await file.read()
        if len(raw) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="CSV file too large (max 2MB)")
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        imported = 0
        errors: List[str] = []
        for idx, row in enumerate(reader, start=2):
            try:
                payload = EmployeeCreate(
                    employee_code=row.get("employee_code") or None,
                    full_name=row["full_name"],
                    email=row["email"],
                    department=row["department"],  # type: ignore[arg-type]
                    title=row["title"],
                    role=(row.get("role") or "EMPLOYEE"),  # type: ignore[arg-type]
                    status=(row.get("status") or "ACTIVE"),  # type: ignore[arg-type]
                    location=row["location"],
                    hire_date=row["hire_date"],
                    base_salary=int(row["base_salary"]),
                )
                repo.create_employee(payload.model_dump())
                imported += 1
            except Exception as exc:
                errors.append(f"Row {idx}: {exc}")

        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "EMPLOYEE_BULK_IMPORT", "employee", "csv", f"Imported {imported}, errors {len(errors)}", ip)
        return {"imported": imported, "errors": errors[:20]}

    # --- Profile Avatar ---
    ALLOWED_AVATAR_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
    AVATAR_DIR = Path(__file__).resolve().parent.parent / "data" / "avatars"

    @app.post("/api/profile/avatar")
    async def upload_avatar(
        request: Request,
        file: UploadFile = File(...),
        user: Dict[str, Any] = Depends(get_current_user),
    ):
        ext = ALLOWED_AVATAR_TYPES.get(file.content_type or "")
        if not ext:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only PNG, JPEG, or WebP images are allowed")
        data = await file.read()
        if not data or len(data) > 2 * 1024 * 1024:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Avatar must be between 1 byte and 2MB")

        eid = str(user["eid"])
        storage_path = f"{eid}.{ext}"
        if hasattr(repo, "upload_avatar_bytes"):
            repo.upload_avatar_bytes(storage_path, data, file.content_type or "image/png")
        else:
            AVATAR_DIR.mkdir(parents=True, exist_ok=True)
            (AVATAR_DIR / storage_path).write_bytes(data)

        emp = repo.update_avatar_path(eid, storage_path)
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "AVATAR_UPDATE", "employee", eid, f"Uploaded {storage_path}", ip)
        return {"avatar_path": storage_path, "employee": emp}

    @app.get("/api/employees/{employee_id}/avatar")
    def get_avatar(employee_id: str, user: Dict[str, Any] = Depends(get_current_user)):
        emp = repo.get_employee(employee_id)
        if not emp or not emp.get("avatar_path"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found")
        path_str = str(emp["avatar_path"])
        ext = path_str.rsplit(".", 1)[-1].lower()
        media = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}.get(ext, "application/octet-stream")
        if hasattr(repo, "download_avatar_bytes"):
            raw = repo.download_avatar_bytes(path_str)
            if not raw:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar file missing")
            return Response(content=raw, media_type=media)
        file_path = AVATAR_DIR / Path(path_str).name
        if not file_path.exists():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar file missing")
        return FileResponse(str(file_path), media_type=media)

    # --- Employee Chat ---
    def _require_member(cid: str, eid: str) -> None:
        if not repo.is_conversation_member(cid, eid):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this conversation")

    @app.get("/api/chat/conversations")
    def list_conversations(user: Dict[str, Any] = Depends(get_current_user)):
        return {"items": repo.list_conversations(str(user["eid"]))}

    @app.post("/api/chat/conversations/direct", status_code=status.HTTP_201_CREATED)
    def start_direct_chat(body: DirectChatCreate, user: Dict[str, Any] = Depends(get_current_user)):
        if not repo.get_employee(body.peer_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Peer employee not found")
        conv = repo.get_or_create_direct_chat(str(user["eid"]), body.peer_id)
        return {"item": conv}

    @app.post("/api/chat/conversations/group", status_code=status.HTTP_201_CREATED)
    def create_group_chat(body: GroupChatCreate, user: Dict[str, Any] = Depends(get_current_user)):
        conv = repo.create_group_chat(str(user["eid"]), body.name, body.member_ids)
        return {"item": conv}

    @app.post("/api/chat/conversations/{cid}/members")
    def add_group_member(cid: str, body: GroupMemberAdd, user: Dict[str, Any] = Depends(get_current_user)):
        _require_member(cid, str(user["eid"]))
        if not repo.get_employee(body.employee_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found")
        if not repo.add_group_member(cid, body.employee_id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot add member to this conversation")
        return {"ok": True}

    @app.get("/api/chat/conversations/{cid}/messages")
    def list_chat_messages(
        cid: str,
        limit: int = Query(default=30, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        user: Dict[str, Any] = Depends(get_current_user),
    ):
        _require_member(cid, str(user["eid"]))
        return {"items": repo.list_messages(cid, limit=limit, offset=offset)}

    @app.post("/api/chat/conversations/{cid}/messages", status_code=status.HTTP_201_CREATED)
    def send_chat_message(cid: str, body: MessageCreate, user: Dict[str, Any] = Depends(get_current_user)):
        _require_member(cid, str(user["eid"]))
        msg = repo.send_message(cid, str(user["eid"]), body.body)
        return {"item": msg}

    @app.post("/api/chat/conversations/{cid}/read")
    def mark_chat_read(cid: str, user: Dict[str, Any] = Depends(get_current_user)):
        _require_member(cid, str(user["eid"]))
        repo.mark_conversation_read(cid, str(user["eid"]))
        return {"ok": True}

    @app.patch("/api/chat/messages/{mid}")
    def edit_chat_message(mid: str, body: MessageUpdate, user: Dict[str, Any] = Depends(get_current_user)):
        res = repo.update_message(mid, str(user["eid"]), body.body)
        if res is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
        if res == "FORBIDDEN":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only edit your own messages")
        return {"item": res}

    @app.delete("/api/chat/messages/{mid}")
    def delete_chat_message(mid: str, user: Dict[str, Any] = Depends(get_current_user)):
        res = repo.delete_message(mid, str(user["eid"]))
        if res is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
        if res == "FORBIDDEN":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only delete your own messages")
        return {"ok": True}

    # --- Attendance & QR Check-in ---
    @app.post("/api/attendance/sessions", status_code=status.HTTP_201_CREATED)
    def create_attendance_session(
        body: AttendanceSessionCreate,
        request: Request,
        user: Dict[str, Any] = Depends(require_permission("attendance:manage")),
    ):
        sess = repo.create_attendance_session(body.model_dump(), str(user["eid"]))
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "ATTENDANCE_SESSION_CREATE", "attendance_session", sess["id"], body.title, ip)
        return {"item": sess}

    @app.get("/api/attendance/sessions")
    def list_attendance_sessions(user: Dict[str, Any] = Depends(get_current_user)):
        return {"items": repo.list_attendance_sessions()}

    @app.get("/api/attendance/sessions/{session_id}/qr")
    def get_attendance_qr(
        session_id: str,
        user: Dict[str, Any] = Depends(require_permission("attendance:manage")),
    ):
        sess = repo.get_attendance_session(session_id)
        if not sess or not sess.get("is_active"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active attendance session not found")
        return {"token": create_qr_token(session_id, ttl_seconds=120), "expires_in": 120}

    @app.post("/api/attendance/check-in", status_code=status.HTTP_201_CREATED)
    def attendance_check_in(
        body: AttendanceCheckInRequest,
        request: Request,
        user: Dict[str, Any] = Depends(get_current_user),
    ):
        payload = verify_qr_token(body.qr_token)
        if not payload:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired QR token")
        sid = str(payload["sid"])
        sess = repo.get_attendance_session(sid)
        if not sess or not sess.get("is_active"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Attendance session is inactive")

        now_dt = datetime.now(timezone.utc)
        now_date = now_dt.strftime("%Y-%m-%d")
        now_hm = now_dt.strftime("%H:%M")
        if now_date != sess["session_date"] or not (sess["window_start"] <= now_hm <= sess["window_end"]):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Check-in outside configured session time window")

        eid = str(user["eid"])
        try:
            rec = repo.check_in_attendance(sid, eid, "PRESENT")
        except (sqlite3.IntegrityError, APIError):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Already checked in for this session")

        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "ATTENDANCE_CHECKIN", "attendance_record", rec["id"], f"Session {sid}", ip)
        return {"item": rec}

    @app.get("/api/attendance/records")
    def list_attendance_records(user: Dict[str, Any] = Depends(get_current_user)):
        if user["role"] == "EMPLOYEE":
            rows = repo.list_attendance_records(employee_id=str(user["eid"]))
        else:
            rows = repo.list_attendance_records()
        return {"items": rows}

    @app.patch("/api/attendance/records/{record_id}")
    def correct_attendance_record(
        record_id: str,
        body: AttendanceCorrectionRequest,
        request: Request,
        user: Dict[str, Any] = Depends(require_permission("attendance:correct")),
    ):
        rec = repo.correct_attendance_record(record_id, body.status, str(user["eid"]), body.reason)
        if not rec:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attendance record not found")
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "ATTENDANCE_CORRECT", "attendance_record", record_id, f"{body.status}: {body.reason}", ip)
        return {"item": rec}

    @app.get("/api/attendance/export")
    def export_attendance(user: Dict[str, Any] = Depends(get_current_user)):
        rows = repo.list_attendance_records(employee_id=str(user["eid"])) if user["role"] == "EMPLOYEE" else repo.list_attendance_records()
        headers = ["id", "session_title", "employee_name", "department", "status", "checked_in_at", "correction_reason"]
        data_rows = [[r.get(h, "") for h in headers] for r in rows]
        return _csv_response("meridian-attendance.csv", headers, data_rows)

    if PUBLIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(PUBLIC_DIR)), name="static")

        @app.get("/")
        def index():
            return FileResponse(str(PUBLIC_DIR / "index.html"))

    return app


app = None if "pytest" in sys.modules else create_app()
