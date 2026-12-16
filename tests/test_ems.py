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
