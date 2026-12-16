from __future__ import annotations

import re
from datetime import date
from typing import Literal, Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

Role = Literal["ADMIN", "HR_MANAGER", "DEPARTMENT_LEAD", "EMPLOYEE"]
EmployeeStatus = Literal["ACTIVE", "ON_LEAVE", "PROBATION", "TERMINATED"]
LeaveStatus = Literal["PENDING", "APPROVED", "REJECTED"]
LeaveType = Literal["ANNUAL", "SICK", "PARENTAL", "UNPAID"]
Department = Literal["Engineering", "Operations", "Finance", "People Ops", "Legal", "Product"]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EMP_CODE_RE = re.compile(r"^EMP-\d{4}$")


class EmployeeCreate(BaseModel):
    employee_code: Optional[str] = Field(default=None, max_length=16)
    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    department: Department
    title: str = Field(min_length=2, max_length=80)
    role: Role = "EMPLOYEE"
    status: EmployeeStatus = "ACTIVE"
    location: str = Field(min_length=2, max_length=60)
    hire_date: str
    base_salary: int = Field(ge=20000, le=1000000)
    manager_id: Optional[str] = None

    @field_validator("full_name", "title", "location")
    @classmethod
    def strip_text(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Must be at least 2 non-whitespace characters")
        return cleaned

    @field_validator("hire_date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        if not DATE_RE.match(v):
            raise ValueError("Date must be YYYY-MM-DD")
        return v

    @field_validator("employee_code")
    @classmethod
    def validate_code(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not EMP_CODE_RE.match(v.strip()):
            raise ValueError("employee_code must match EMP-0000")
        return v.strip() if v else None


class EmployeeUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    email: Optional[EmailStr] = None
    department: Optional[Department] = None
    title: Optional[str] = Field(default=None, min_length=2, max_length=80)
    role: Optional[Role] = None
    status: Optional[EmployeeStatus] = None
    location: Optional[str] = Field(default=None, min_length=2, max_length=60)
    hire_date: Optional[str] = None
    base_salary: Optional[int] = Field(default=None, ge=20000, le=1000000)
    manager_id: Optional[str] = None

    @field_validator("hire_date")
    @classmethod
    def validate_date(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not DATE_RE.match(v):
            raise ValueError("Date must be YYYY-MM-DD")
        return v

    @model_validator(mode="after")
    def require_at_least_one(self) -> "EmployeeUpdate":
        if all(getattr(self, f) is None for f in self.model_fields):
            raise ValueError("At least one field must be provided")
        return self


class LeaveCreate(BaseModel):
    employee_id: str = Field(min_length=1, max_length=64)
    type: LeaveType
    start_date: str
    end_date: str
    reason: str = Field(min_length=5, max_length=300)

    @field_validator("start_date", "end_date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        if not DATE_RE.match(v):
            raise ValueError("Date must be YYYY-MM-DD")
        try:
            date.fromisoformat(v)
        except ValueError as exc:
            raise ValueError("Invalid calendar date") from exc
        return v

    @model_validator(mode="after")
    def check_range(self) -> "LeaveCreate":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class LeaveReview(BaseModel):
    status: Literal["APPROVED", "REJECTED"]
    reviewer_note: Optional[str] = Field(default=None, max_length=250)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class DirectChatCreate(BaseModel):
    peer_id: str = Field(min_length=1, max_length=64)


class GroupChatCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    member_ids: list[str] = Field(min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def strip_group_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Group name must be at least 2 characters")
        return cleaned


class GroupMemberAdd(BaseModel):
    employee_id: str = Field(min_length=1, max_length=64)


class MessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def strip_body(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty")
        return cleaned


class MessageUpdate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def strip_body(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty")
        return cleaned


class AttendanceSessionCreate(BaseModel):
    title: str = Field(min_length=2, max_length=100)
    session_date: str
    window_start: str
    window_end: str

    @field_validator("session_date")
    @classmethod
    def validate_session_date(cls, v: str) -> str:
        if not DATE_RE.match(v):
            raise ValueError("Date must be YYYY-MM-DD")
        date.fromisoformat(v)
        return v


class AttendanceCheckInRequest(BaseModel):
    qr_token: str = Field(min_length=10, max_length=512)


class AttendanceCorrectionRequest(BaseModel):
    status: Literal["PRESENT", "LATE", "ABSENT", "EXCUSED"]
    reason: str = Field(min_length=3, max_length=250)
