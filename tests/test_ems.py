from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_ems.db"
    app = create_app(db_path=str(db_file))
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str, password: str = "Password123!"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_security_headers_and_health(client: TestClient):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["standard"] == "ISO/IEC 25010"
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in res.headers["Content-Security-Policy"]


def test_unauthenticated_access_rejected(client: TestClient):
    assert client.get("/api/employees").status_code == 401
    assert client.get("/api/leaves").status_code == 401
    assert client.get("/api/audit-logs").status_code == 401


def test_rbac_employee_restrictions_and_salary_redaction(client: TestClient):
    res = _login(client, "jonas.lindqvist@meridian.corp")
    assert res.status_code == 200

    emps = client.get("/api/employees").json()["items"]
    own = next(e for e in emps if e["email"] == "jonas.lindqvist@meridian.corp")
    other = next(e for e in emps if e["email"] == "elena.vance@meridian.corp")
    assert own["base_salary"] == 142000
    assert other["base_salary"] is None

    # Cannot create employee or read audit logs
    create_res = client.post(
        "/api/employees",
        json={
            "full_name": "Test User",
            "email": "test@meridian.corp",
            "department": "Engineering",
            "title": "Engineer",
            "role": "EMPLOYEE",
            "status": "ACTIVE",
            "location": "Remote",
            "hire_date": "2026-01-01",
            "base_salary": 90000,
        },
    )
    assert create_res.status_code == 403
    assert client.get("/api/audit-logs").status_code == 403


def test_admin_crud_and_sql_injection_safety(client: TestClient):
    assert _login(client, "elena.vance@meridian.corp").status_code == 200

    # SQL injection attempt in search returns 0 rows safely
    sqli = client.get("/api/employees", params={"search": "' OR 1=1 --"})
    assert sqli.status_code == 200
    assert sqli.json()["total"] == 0

    # Create employee
    created = client.post(
        "/api/employees",
        json={
            "full_name": "Claire Moreau",
            "email": "claire.moreau@meridian.corp",
            "department": "Legal",
            "title": "Privacy Counsel",
            "role": "EMPLOYEE",
            "status": "ACTIVE",
            "location": "Paris",
            "hire_date": "2026-06-01",
            "base_salary": 125000,
        },
    )
    assert created.status_code == 201
    emp_id = created.json()["item"]["id"]

    # Update employee
    updated = client.patch(f"/api/employees/{emp_id}", json={"status": "ON_LEAVE"})
    assert updated.status_code == 200
    assert updated.json()["item"]["status"] == "ON_LEAVE"

    # Delete employee
    deleted = client.delete(f"/api/employees/{emp_id}")
    assert deleted.status_code == 200

    # Audit log recorded
    logs = client.get("/api/audit-logs").json()["items"]
    actions = {l["action"] for l in logs}
    assert {"AUTH_LOGIN", "EMPLOYEE_CREATE", "EMPLOYEE_UPDATE", "EMPLOYEE_DELETE"}.issubset(actions)


def test_leave_workflow(client: TestClient):
    _login(client, "jonas.lindqvist@meridian.corp")
    lv = client.post(
        "/api/leaves",
        json={
            "employee_id": "emp-004",
            "type": "ANNUAL",
            "start_date": "2026-12-28",
            "end_date": "2026-12-30",
            "reason": "Year-end rest",
        },
    )
    assert lv.status_code == 201
    leave_id = lv.json()["item"]["id"]

    # Employee cannot approve own leave
    assert client.patch(f"/api/leaves/{leave_id}/review", json={"status": "APPROVED"}).status_code == 403

    # Department lead can approve
    _login(client, "priya.nair@meridian.corp")
    rev = client.patch(
        f"/api/leaves/{leave_id}/review",
        json={"status": "APPROVED", "reviewer_note": "Approved"},
    )
    assert rev.status_code == 200
    assert rev.json()["item"]["status"] == "APPROVED"


def test_analytics_balances_and_exports(client: TestClient):
    _login(client, "jonas.lindqvist@meridian.corp")
    emp_analytics = client.get("/api/analytics")
    assert emp_analytics.status_code == 200
    assert emp_analytics.json()["salary_bands"] is None

    bal = client.get("/api/leaves/balances")
    assert bal.status_code == 200
    assert any(b["type"] == "ANNUAL" and b["allowance"] == 20 for b in bal.json()["balances"])

    _login(client, "elena.vance@meridian.corp")
    adm_analytics = client.get("/api/analytics")
    assert adm_analytics.status_code == 200
    assert len(adm_analytics.json()["salary_bands"]) > 0

    csv_emp = client.get("/api/employees/export")
    assert csv_emp.status_code == 200
    assert "text/csv" in csv_emp.headers["content-type"]

    csv_audit = client.get("/api/audit-logs/export")
    assert csv_audit.status_code == 200


def test_password_change_and_account_lockout(client: TestClient):
    _login(client, "jonas.lindqvist@meridian.corp")
    pw = client.patch(
        "/api/auth/password",
        json={"current_password": "Password123!", "new_password": "NewPassword456!"},
    )
    assert pw.status_code == 200

    # 5 failed attempts trigger 423 Locked
    for _ in range(4):
        r = _login(client, "elena.vance@meridian.corp", "WrongPass999!")
        assert r.status_code == 401
    locked = _login(client, "elena.vance@meridian.corp", "WrongPass999!")
    assert locked.status_code == 423


def test_bulk_csv_import(client: TestClient):
    _login(client, "elena.vance@meridian.corp")
    csv_body = (
        "full_name,email,department,title,role,status,location,hire_date,base_salary\n"
        "Nadia Petrova,nadia.petrova@meridian.corp,Engineering,QA Engineer,EMPLOYEE,ACTIVE,Warsaw,2026-05-01,95000\n"
    )
    res = client.post(
        "/api/employees/import",
        files={"file": ("employees.csv", csv_body.encode("utf-8"), "text/csv")},
    )
    assert res.status_code == 200
    assert res.json()["imported"] == 1


def test_leave_validation_overlap_rereview_and_year_balance(client: TestClient, monkeypatch):
    _login(client, "jonas.lindqvist@meridian.corp")

    # Invalid calendar date rejected (422)
    bad_date = client.post(
        "/api/leaves",
        json={
            "employee_id": "emp-004",
            "type": "ANNUAL",
            "start_date": "2026-02-30",
            "end_date": "2026-03-01",
            "reason": "Invalid date test",
        },
    )
    assert bad_date.status_code == 422

    # Valid leave request
    lv = client.post(
        "/api/leaves",
        json={
            "employee_id": "emp-004",
            "type": "ANNUAL",
            "start_date": "2026-05-10",
            "end_date": "2026-05-12",
            "reason": "Spring break",
        },
    )
    assert lv.status_code == 201
    leave_id = lv.json()["item"]["id"]

    # Overlapping leave rejected (409)
    overlap = client.post(
        "/api/leaves",
        json={
            "employee_id": "emp-004",
            "type": "SICK",
            "start_date": "2026-05-11",
            "end_date": "2026-05-13",
            "reason": "Overlapping request",
        },
    )
    assert overlap.status_code == 409

    # Approve once, then re-review rejected (409)
    _login(client, "priya.nair@meridian.corp")
    assert client.patch(f"/api/leaves/{leave_id}/review", json={"status": "APPROVED"}).status_code == 200
    assert client.patch(f"/api/leaves/{leave_id}/review", json={"status": "REJECTED"}).status_code == 409

    # Year-scoped balance & configurable quota
    _login(client, "jonas.lindqvist@meridian.corp")
    monkeypatch.setenv("LEAVE_QUOTAS_JSON", '{"ANNUAL": 25}')
    bal_2026 = client.get("/api/leaves/balances", params={"year": 2026}).json()
    annual_2026 = next(b for b in bal_2026["balances"] if b["type"] == "ANNUAL")
    assert annual_2026["allowance"] == 25
    assert annual_2026["used"] == 3
    assert annual_2026["remaining"] == 22

    bal_2025 = client.get("/api/leaves/balances", params={"year": 2025}).json()
    annual_2025 = next(b for b in bal_2025["balances"] if b["type"] == "ANNUAL")
    assert annual_2025["used"] == 0


def test_chat_membership_spoofing_validation_and_pagination(client: TestClient):
    _login(client, "jonas.lindqvist@meridian.corp")

    # Start direct chat with Priya
    dc = client.post("/api/chat/conversations/direct", json={"peer_id": "emp-003"})
    assert dc.status_code == 201
    cid = dc.json()["item"]["id"]

    # Empty/whitespace message rejected (422)
    assert client.post(f"/api/chat/conversations/{cid}/messages", json={"body": "   "}).status_code == 422

    # Send 3 messages (sender_id derived from session, even if extra field sent)
    m1 = client.post(f"/api/chat/conversations/{cid}/messages", json={"body": "Msg 1", "sender_id": "emp-001"})
    assert m1.status_code == 201
    assert m1.json()["item"]["sender_id"] == "emp-004"
    mid = m1.json()["item"]["id"]

    client.post(f"/api/chat/conversations/{cid}/messages", json={"body": "Msg 2"})
    client.post(f"/api/chat/conversations/{cid}/messages", json={"body": "Msg 3"})

    # Pagination
    page1 = client.get(f"/api/chat/conversations/{cid}/messages", params={"limit": 2, "offset": 0}).json()["items"]
    assert len(page1) == 2

    # Non-member (Elena) denied (403)
    _login(client, "elena.vance@meridian.corp")
    assert client.get(f"/api/chat/conversations/{cid}/messages").status_code == 403
    assert client.post(f"/api/chat/conversations/{cid}/messages", json={"body": "Sneaky"}).status_code == 403

    # Priya (member) can read, but cannot edit/delete Jonas's message (403)
    _login(client, "priya.nair@meridian.corp")
    assert client.get(f"/api/chat/conversations/{cid}/messages").status_code == 200
    assert client.patch(f"/api/chat/messages/{mid}", json={"body": "Hacked"}).status_code == 403
    assert client.delete(f"/api/chat/messages/{mid}").status_code == 403


def test_avatar_upload_validation_and_ownership(client: TestClient):
    _login(client, "jonas.lindqvist@meridian.corp")

    # Invalid MIME type rejected
    bad = client.post(
        "/api/profile/avatar",
        files={"file": ("evil.txt", b"not an image", "text/plain")},
    )
    assert bad.status_code == 400

    # Valid PNG accepted for own employee_id
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    ok = client.post(
        "/api/profile/avatar",
        files={"file": ("avatar.png", png_bytes, "image/png")},
    )
    assert ok.status_code == 200
    assert ok.json()["employee"]["id"] == "emp-004"

    # Authenticated fetch works
    img = client.get("/api/employees/emp-004/avatar")
    assert img.status_code == 200
    assert img.content == png_bytes


def test_attendance_qr_auth_expiry_duplicate_and_correction(client: TestClient):
    from datetime import datetime, timezone
    from app.security import create_qr_token

    # Employee cannot create attendance session (403)
    _login(client, "jonas.lindqvist@meridian.corp")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assert client.post(
        "/api/attendance/sessions",
        json={"title": "Morning", "session_date": today, "window_start": "00:00", "window_end": "23:59"},
    ).status_code == 403

    # Department lead creates active session and generates QR
    _login(client, "priya.nair@meridian.corp")
    s_res = client.post(
        "/api/attendance/sessions",
        json={"title": "Morning", "session_date": today, "window_start": "00:00", "window_end": "23:59"},
    )
    assert s_res.status_code == 201
    sid = s_res.json()["item"]["id"]
    qr_token = client.get(f"/api/attendance/sessions/{sid}/qr").json()["token"]

    # Expired QR token rejected (400)
    _login(client, "jonas.lindqvist@meridian.corp")
    expired_token = create_qr_token(sid, ttl_seconds=-10)
    assert client.post("/api/attendance/check-in", json={"qr_token": expired_token}).status_code == 400

    # Valid check-in records server timestamp and session employee_id
    ci = client.post("/api/attendance/check-in", json={"qr_token": qr_token, "employee_id": "emp-001"})
    assert ci.status_code == 201
    rec = ci.json()["item"]
    assert rec["employee_id"] == "emp-004"
    assert rec["checked_in_at"]

    # Duplicate scan rejected (409)
    assert client.post("/api/attendance/check-in", json={"qr_token": qr_token}).status_code == 409

    # HR/Admin can correct record with reason; Employee cannot (403)
    assert client.patch(f"/api/attendance/records/{rec['id']}", json={"status": "LATE", "reason": "Bus delay"}).status_code == 403
    _login(client, "elena.vance@meridian.corp")
    corr = client.patch(f"/api/attendance/records/{rec['id']}", json={"status": "LATE", "reason": "Bus delay"})
    assert corr.status_code == 200
    assert corr.json()["item"]["status"] == "LATE"
