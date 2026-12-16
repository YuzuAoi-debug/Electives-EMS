from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from postgrest.exceptions import APIError

from app.db import EMSRepository
from app.schemas import EmployeeCreate, EmployeeUpdate, LeaveCreate, LeaveReview, LoginRequest
from app.supabase_repo import SupabaseEMSRepository
from app.security import (
    SECURITY_HEADERS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    RateLimiter,
    create_session_token,
    has_permission,
    verify_password,
    verify_session_token,
)

PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"


def create_app(db_path: Optional[str] = None) -> FastAPI:
    load_dotenv()
    app = FastAPI(title="Meridian EMS", version="1.0.0", docs_url="/api/docs", redoc_url=None)
    supabase_url = os.environ.get("SUPABASE_URL")
    supabase_secret = os.environ.get("SUPABASE_SECRET_KEY")
    if db_path is None and supabase_url and supabase_secret:
        try:
            repo: Any = SupabaseEMSRepository(supabase_url, supabase_secret)
        except Exception as exc:
            print(f"[WARN] Supabase unavailable ({exc}); falling back to local SQLite.")
            repo = EMSRepository(db_path=db_path)
    else:
        repo = EMSRepository(db_path=db_path)
    limiter = RateLimiter()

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
        user = repo.get_user_by_email(body.email)
        if not user or not verify_password(body.password, user["password_hash"]):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

        token = create_session_token(user["id"], user["employee_id"], user["email"], user["role"])
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            max_age=SESSION_TTL_SECONDS,
            path="/",
        )
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(user["id"], user["email"], "AUTH_LOGIN", "user", user["id"], "Session started", ip)
        return {
            "user": {
                "id": user["id"],
                "employee_id": user["employee_id"],
                "email": user["email"],
                "role": user["role"],
            }
        }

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
        leave = repo.review_leave(leave_id, body.status, str(user["eid"]), body.reviewer_note)
        if not leave:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Leave request not found")
        ip = request.client.host if request.client else "unknown"
        repo.log_audit(str(user["uid"]), str(user["email"]), "LEAVE_REVIEW", "leave_request", leave_id, f"Marked {body.status}", ip)
        return {"item": leave}

    @app.get("/api/audit-logs")
    def get_audit_logs(
        limit: int = Query(default=50, ge=1, le=200),
        user: Dict[str, Any] = Depends(require_permission("audit:read")),
    ):
        return {"items": repo.list_audit_logs(limit=limit)}

    if PUBLIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(PUBLIC_DIR)), name="static")

        @app.get("/")
        def index():
            return FileResponse(str(PUBLIC_DIR / "index.html"))

    return app


app = None if "pytest" in sys.modules else create_app()
