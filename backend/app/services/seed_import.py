"""Admin-facing database seeding & import service (CSV, Excel .xlsx, and read-only Remote HR DB)."""

from __future__ import annotations

import csv
import datetime
import io
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import sqlalchemy as sa
from dotenv import dotenv_values
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import BACKEND_DIR
from app.models.department import Department
from app.models.division import Division
from app.models.employee import Employee, EmployeeRole, Role
from app.models.employee_approver import EmployeeApprover
from app.models.leave_balance import EmployeeLeaveType, LeaveBalance
from app.models.leave_request import (
    ApprovalStatus,
    LeaveRequest,
    LeaveRequestAllocation,
    LeaveRequestApproval,
    RequestStatus,
)
from app.models.leave_type import LeaveType
from app.models.leave_year import LeaveYear
from app.services.day_calc import DayType
from app.services.report_rules import csv_safe
from app.services.reports import csv_chunk
from app.core.security import hash_password
from app.services.xlsx_reader import excel_serial_to_date, read_xlsx_sheets
from app.services.xlsx_writer import (
    STYLE_CENTER,
    STYLE_CENTER_ALT,
    STYLE_HEADER,
    STYLE_HEADER_CENTER,
    STYLE_INT,
    STYLE_INT_ALT,
    STYLE_SUBTITLE,
    STYLE_TEXT,
    STYLE_TEXT_ALT,
    STYLE_TITLE,
    CellSpec,
    SheetSpec,
    XlsxWorkbookBuilder,
)

SeedKind = Literal["auto", "employees", "leave_balances", "leave_requests"]
VALID_SEED_KINDS: tuple[str, ...] = ("auto", "employees", "leave_balances", "leave_requests")
SPECIAL_EXCLUSIONS = frozenset({"SOL-BAN-10001", "ADMIN"})
DEFAULT_INITIAL_PASSWORD = "123456"
MAX_SEED_BYTES = 5 * 1024 * 1024
MAX_SEED_ROWS = 5000


@dataclass
class SeedEmployeeRow:
    badge_id: str
    first_name: str
    last_name: str
    email: str
    phone: str | None = None
    department_name: str | None = None
    job_position: str | None = None
    reporting_manager_ref: str | None = None
    date_joined: datetime.date = field(default_factory=lambda: datetime.date(2025, 1, 1))
    is_active: bool = True
    is_superuser: bool = False
    is_staff: bool = False
    password_hash: str | None = None
    remote_emp_id: int | None = None
    reporting_manager_emp_id: int | None = None

    @property
    def full_name(self) -> str:
        name = f"{self.first_name} {self.last_name}".strip()
        return name if name else self.email.split("@")[0]


@dataclass
class SeedBalanceRow:
    badge_id: str
    leave_type_name: str
    total_leave_days: Decimal
    carryforward_days: Decimal
    available_days: Decimal
    remote_emp_id: int | None = None


@dataclass
class SeedRequestRow:
    badge_id: str
    leave_type_name: str
    start_date: datetime.date
    end_date: datetime.date
    requested_days: Decimal
    status: str = "approved"
    start_date_breakdown: str | None = None
    description: str | None = None
    created_at: datetime.datetime = field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
    )
    remote_id: int | None = None


@dataclass
class SeedResult:
    dry_run: bool = False
    sheets_detected: list[str] = field(default_factory=list)
    departments_created: int = 0
    employees_inserted: int = 0
    employees_updated: int = 0
    supervisors_linked: int = 0
    approver_lines_created: int = 0
    balances_created: int = 0
    balances_updated: int = 0
    requests_created: int = 0
    rows_skipped: int = 0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "sheets_detected": self.sheets_detected,
            "departments_created": self.departments_created,
            "employees_inserted": self.employees_inserted,
            "employees_updated": self.employees_updated,
            "supervisors_linked": self.supervisors_linked,
            "approver_lines_created": self.approver_lines_created,
            "balances_created": self.balances_created,
            "balances_updated": self.balances_updated,
            "requests_created": self.requests_created,
            "rows_skipped": self.rows_skipped,
            "warnings": self.warnings[:50],
            "warning_count": len(self.warnings),
        }


def get_remote_db_url() -> str | None:
    """Return configured remote HR database URL if non-empty, without exposing it."""
    for key in ("REMOTE_DATABASE_URL", "REMOTE_DB_URL", "psql", "PSQL"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    for env_path in (BACKEND_DIR / ".env", BACKEND_DIR.parent / ".env"):
        if env_path.is_file():
            vals = dotenv_values(str(env_path))
            for key in ("REMOTE_DATABASE_URL", "REMOTE_DB_URL", "psql", "PSQL"):
                val = (vals.get(key) or "").strip()
                if val:
                    return val
    return None


async def get_seed_status(session: AsyncSession) -> dict[str, Any]:
    active_year = (
        await session.scalars(select(LeaveYear).where(LeaveYear.is_active.is_(True)))
    ).first()
    emp_count = int((await session.execute(select(func.count(Employee.id)))).scalar_one())
    dept_count = int((await session.execute(select(func.count(Department.id)))).scalar_one())
    bal_count = int((await session.execute(select(func.count(LeaveBalance.id)))).scalar_one())
    req_count = int((await session.execute(select(func.count(LeaveRequest.id)))).scalar_one())
    return {
        "remote_db_configured": bool(get_remote_db_url()),
        "active_leave_year": active_year.name if active_year else None,
        "counts": {
            "employees": emp_count,
            "departments": dept_count,
            "balances": bal_count,
            "leave_requests": req_count,
        },
    }


def _norm_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (header or "").strip().lower()).strip("_")


def _pick(row_map: dict[str, str], *aliases: str) -> str:
    for alias in aliases:
        val = row_map.get(alias)
        if val is not None and val.strip() != "":
            return val.strip()
    return ""


def _parse_bool(val: str, default: bool = False) -> bool:
    cleaned = (val or "").strip().lower()
    if not cleaned:
        return default
    if cleaned in {"1", "true", "yes", "y", "active"}:
        return True
    if cleaned in {"0", "false", "no", "n", "inactive"}:
        return False
    return default


def _parse_decimal(val: str, default: Decimal = Decimal("0.00")) -> Decimal:
    cleaned = (val or "").strip().replace(",", "")
    if not cleaned:
        return default
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return default


def _parse_date(val: str, default: datetime.date | None = None) -> datetime.date | None:
    cleaned = (val or "").strip()
    if not cleaned:
        return default
    # Excel serial number
    if re.fullmatch(r"\d+(\.\d+)?", cleaned):
        num = float(cleaned)
        if 20000 <= num <= 80000:
            return excel_serial_to_date(num)
    # ISO / YYYY-MM-DD / timestamp
    head = cleaned[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.datetime.strptime(head if fmt == "%Y-%m-%d" else cleaned, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.date.fromisoformat(head)
    except ValueError:
        return default


def _detect_table_kind(sheet_name: str, norm_headers: set[str]) -> str | None:
    sname = _norm_header(sheet_name)
    if "balance" in sname or "available_leave" in sname or "quota" in sname:
        return "leave_balances"
    if "request" in sname:
        return "leave_requests"
    if "employee" in sname:
        return "employees"

    if {"start_date", "end_date"} <= norm_headers or "requested_days" in norm_headers:
        return "leave_requests"
    if {"total_leave_days", "available_days"} & norm_headers or (
        {"allocated", "available"} <= norm_headers
    ):
        return "leave_balances"
    if {"email", "work_email", "employee_email"} & norm_headers or {
        "employee_first_name",
        "first_name",
        "full_name",
    } & norm_headers:
        return "employees"
    return None


def _rows_to_dicts(rows: list[list[str]]) -> tuple[set[str], list[dict[str, str]]]:
    """Find the header row (skipping banner rows if exported from styled template) and map rows."""
    header_idx = 0
    for idx, row in enumerate(rows[:5]):
        normed = {_norm_header(c) for c in row if c.strip()}
        if normed & {"badge_id", "employee_code", "email", "work_email", "start_date", "leave_type_name", "leave_type"}:
            header_idx = idx
            break
    if header_idx >= len(rows):
        return set(), []
    headers = [_norm_header(h) for h in rows[header_idx]]
    header_set = {h for h in headers if h}
    mapped: list[dict[str, str]] = []
    for row in rows[header_idx + 1 :]:
        if not any((c or "").strip() for c in row):
            continue
        item = {headers[i]: (row[i] if i < len(row) else "").strip() for i in range(len(headers)) if headers[i]}
        mapped.append(item)
    return header_set, mapped


def _parse_csv_rows(payload: bytes) -> list[list[str]]:
    text = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = payload.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not decode CSV file.")
    return [row for row in csv.reader(io.StringIO(text)) if any(c.strip() for c in row)]


def parse_seed_upload(
    filename: str,
    payload: bytes,
    import_kind: str = "auto",
) -> tuple[
    list[SeedEmployeeRow],
    list[SeedBalanceRow],
    list[SeedRequestRow],
    list[str],
    list[str],
]:
    """Parse uploaded .xlsx or .csv into typed employee, balance, and request rows."""
    if import_kind not in VALID_SEED_KINDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid import_kind '{import_kind}'.")
    if len(payload) > MAX_SEED_BYTES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File exceeds 5 MB upload limit.")

    lower_name = (filename or "").lower()
    if lower_name.endswith(".xlsx"):
        try:
            raw_sheets = read_xlsx_sheets(payload)
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    elif lower_name.endswith(".csv"):
        raw_sheets = {"csv": _parse_csv_rows(payload)}
    else:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Unsupported file type. Please upload an Excel (.xlsx) or CSV (.csv) file.",
        )

    employees: list[SeedEmployeeRow] = []
    balances: list[SeedBalanceRow] = []
    requests: list[SeedRequestRow] = []
    detected: list[str] = []
    warnings: list[str] = []
    total_rows = 0

    for sheet_name, raw_rows in raw_sheets.items():
        if not raw_rows:
            continue
        headers, dicts = _rows_to_dicts(raw_rows)
        if not dicts:
            continue
        total_rows += len(dicts)
        if total_rows > MAX_SEED_ROWS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Upload exceeds {MAX_SEED_ROWS}-row limit.",
            )

        kind = (
            import_kind
            if import_kind != "auto"
            else _detect_table_kind(sheet_name, headers)
        )
        if kind is None:
            warnings.append(f"Skipped sheet '{sheet_name}': unrecognized column layout.")
            continue

        detected.append(f"{sheet_name} -> {kind} ({len(dicts)})")

        if kind == "employees":
            for idx, r in enumerate(dicts, start=2):
                badge = _pick(r, "badge_id", "employee_code", "emp_code", "code")
                email = _pick(r, "email", "work_email", "employee_email").lower()
                if not badge or not email:
                    warnings.append(f"{sheet_name} row {idx}: missing badge_id or email.")
                    continue
                first = _pick(r, "employee_first_name", "first_name")
                last = _pick(r, "employee_last_name", "last_name")
                if not first and not last:
                    full = _pick(r, "full_name", "employee_name", "name")
                    parts = full.split(None, 1)
                    first = parts[0] if parts else ""
                    last = parts[1] if len(parts) > 1 else ""
                joined = _parse_date(_pick(r, "date_joined", "joining_date"), datetime.date(2025, 1, 1))
                employees.append(
                    SeedEmployeeRow(
                        badge_id=badge,
                        first_name=first,
                        last_name=last,
                        email=email,
                        phone=_pick(r, "phone", "mobile") or None,
                        department_name=_pick(r, "department", "department_name") or None,
                        job_position=_pick(r, "job_position", "designation", "position") or None,
                        reporting_manager_ref=_pick(
                            r,
                            "reporting_manager_badge",
                            "reporting_manager",
                            "supervisor_code",
                            "supervisor_email",
                            "supervisor",
                            "manager",
                        ) or None,
                        date_joined=joined or datetime.date(2025, 1, 1),
                        is_active=_parse_bool(_pick(r, "is_active", "active"), True),
                        is_superuser=_parse_bool(_pick(r, "is_superuser", "is_admin", "admin"), False),
                        is_staff=_parse_bool(_pick(r, "is_staff"), False),
                        password_hash=_pick(r, "password_hash", "password") or None,
                    )
                )

        elif kind == "leave_balances":
            for idx, r in enumerate(dicts, start=2):
                badge = _pick(r, "badge_id", "employee_code", "emp_code")
                lt_name = _pick(r, "leave_type_name", "leave_type", "leave_type_code")
                if not badge or not lt_name:
                    warnings.append(f"{sheet_name} row {idx}: missing badge_id or leave_type_name.")
                    continue
                total_days = _parse_decimal(_pick(r, "total_leave_days", "allocated_days", "allocated"))
                carry_days = _parse_decimal(_pick(r, "carryforward_days", "carried_forward"))
                avail_raw = _pick(r, "available_days", "available")
                avail_days = _parse_decimal(avail_raw) if avail_raw else (total_days + carry_days)
                balances.append(
                    SeedBalanceRow(
                        badge_id=badge,
                        leave_type_name=lt_name,
                        total_leave_days=total_days,
                        carryforward_days=carry_days,
                        available_days=avail_days,
                    )
                )

        elif kind == "leave_requests":
            for idx, r in enumerate(dicts, start=2):
                badge = _pick(r, "badge_id", "employee_code", "emp_code")
                lt_name = _pick(r, "leave_type_name", "leave_type", "leave_type_code")
                s_date = _parse_date(_pick(r, "start_date"))
                e_date = _parse_date(_pick(r, "end_date")) or s_date
                if not badge or not lt_name or not s_date or not e_date:
                    warnings.append(f"{sheet_name} row {idx}: missing badge_id, leave_type_name, or dates.")
                    continue
                req_days = _parse_decimal(_pick(r, "requested_days", "chargeable_days", "days"), Decimal("1.00"))
                requests.append(
                    SeedRequestRow(
                        badge_id=badge,
                        leave_type_name=lt_name,
                        start_date=s_date,
                        end_date=e_date,
                        requested_days=req_days,
                        status=(_pick(r, "status") or "approved").lower(),
                        start_date_breakdown=_pick(r, "start_date_breakdown", "day_type") or None,
                        description=_pick(r, "description", "reason") or None,
                    )
                )

    return employees, balances, requests, detected, warnings


class SeedSynchronizer:
    """Idempotently upserts employees, departments, supervisors, balances, and requests."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.result = SeedResult()

    async def sync_all(
        self,
        employees: list[SeedEmployeeRow],
        balances: list[SeedBalanceRow],
        requests: list[SeedRequestRow],
        *,
        dry_run: bool = False,
        sheets_detected: list[str] | None = None,
        initial_warnings: list[str] | None = None,
    ) -> SeedResult:
        self.result.dry_run = dry_run
        if sheets_detected:
            self.result.sheets_detected = list(sheets_detected)
        if initial_warnings:
            self.result.warnings.extend(initial_warnings)

        # Build existing badge/email/name maps so partial uploads (only balances/requests) still work!
        existing_emps = list((await self.session.scalars(select(Employee))).all())
        local_badge_to_id: dict[str, int] = {e.employee_code: e.id for e in existing_emps}
        local_email_to_id: dict[str, int] = {e.email.lower(): e.id for e in existing_emps if e.email}
        local_name_to_id: dict[str, int] = {e.full_name.lower(): e.id for e in existing_emps if e.full_name}

        if employees:
            div_id, dept_map = await self._ensure_organization(employees)
            synced_map = await self._sync_employees(employees, dept_map, div_id)
            local_badge_to_id.update(synced_map)
            for e in employees:
                if e.badge_id in synced_map:
                    local_email_to_id[e.email.lower()] = synced_map[e.badge_id]
                    local_name_to_id[e.full_name.lower()] = synced_map[e.badge_id]
            await self._sync_supervisors(employees, local_badge_to_id, local_email_to_id, local_name_to_id)

        active_year = (
            await self.session.scalars(select(LeaveYear).where(LeaveYear.is_active.is_(True)))
        ).first()
        leave_types_list = list((await self.session.scalars(select(LeaveType))).all())
        lt_lookup: dict[str, LeaveType] = {}
        for lt in leave_types_list:
            lt_lookup[lt.name.strip().lower()] = lt
            lt_lookup[lt.code.strip().lower()] = lt

        if (balances or requests) and not active_year:
            self.result.warnings.append("No active leave year found; skipped balances and requests.")
        else:
            if balances and active_year:
                await self._sync_balances(employees, balances, active_year, lt_lookup, local_badge_to_id)
            if requests and active_year:
                await self._sync_requests(requests, active_year, lt_lookup, local_badge_to_id)

        if dry_run:
            await self.session.rollback()
        return self.result

    async def _ensure_organization(
        self, employees: list[SeedEmployeeRow]
    ) -> tuple[int, dict[str, int]]:
        head_office = (
            await self.session.scalars(select(Division).where(Division.name == "Head Office"))
        ).first()
        if not head_office:
            head_office = Division(name="Head Office", is_active=True)
            self.session.add(head_office)
            await self.session.flush()
        div_id = head_office.id

        needed = {
            e.department_name.strip()
            for e in employees
            if e.department_name and e.department_name.strip()
        }
        needed.add("General Management")

        dept_map: dict[str, int] = {}
        for dept_name in sorted(needed):
            dept = (
                await self.session.scalars(select(Department).where(Department.name == dept_name))
            ).first()
            if not dept:
                dept = Department(name=dept_name, division_id=div_id, is_active=True)
                self.session.add(dept)
                await self.session.flush()
                self.result.departments_created += 1
            dept_map[dept_name] = dept.id
        return div_id, dept_map

    async def _sync_employees(
        self,
        employees: list[SeedEmployeeRow],
        dept_map: dict[str, int],
        div_id: int,
    ) -> dict[str, int]:
        default_dept_id = dept_map.get("General Management") or next(iter(dept_map.values()))
        default_pw_hash = hash_password(DEFAULT_INITIAL_PASSWORD)
        badge_to_id: dict[str, int] = {}

        for emp in employees:
            target_dept_id = dept_map.get(emp.department_name or "", default_dept_id)
            local_emp = (
                await self.session.scalars(
                    select(Employee).where(
                        (Employee.employee_code == emp.badge_id) | (Employee.email == emp.email)
                    )
                )
            ).first()

            if local_emp:
                badge_to_id[emp.badge_id] = local_emp.id
                if emp.badge_id in ("SOL-BAN-18033", "ADMIN"):
                    continue
                local_emp.full_name = emp.full_name
                local_emp.email = emp.email
                if emp.password_hash:
                    local_emp.password_hash = emp.password_hash
                    local_emp.must_change_password = False
                local_emp.phone = emp.phone[:30] if emp.phone else None
                local_emp.designation = emp.job_position[:100] if emp.job_position else None
                local_emp.department_id = target_dept_id
                local_emp.division_id = div_id
                local_emp.joining_date = emp.date_joined
                local_emp.is_active = emp.is_active
                self.session.add(local_emp)
                await self.session.flush()
                self.result.employees_updated += 1
            else:
                new_emp = Employee(
                    employee_code=emp.badge_id,
                    full_name=emp.full_name,
                    email=emp.email,
                    password_hash=emp.password_hash or default_pw_hash,
                    phone=emp.phone[:30] if emp.phone else None,
                    designation=emp.job_position[:100] if emp.job_position else None,
                    department_id=target_dept_id,
                    division_id=div_id,
                    joining_date=emp.date_joined,
                    is_active=emp.is_active,
                    must_change_password=not bool(emp.password_hash),
                )
                self.session.add(new_emp)
                await self.session.flush()
                badge_to_id[emp.badge_id] = new_emp.id
                local_emp = new_emp
                self.result.employees_inserted += 1

            roles = {
                r.role
                for r in (
                    await self.session.scalars(
                        select(EmployeeRole).where(EmployeeRole.employee_id == local_emp.id)
                    )
                ).all()
            }
            if Role.EMPLOYEE not in roles:
                self.session.add(EmployeeRole(employee_id=local_emp.id, role=Role.EMPLOYEE))
            if (emp.is_superuser or emp.is_staff) and Role.ADMIN not in roles:
                self.session.add(EmployeeRole(employee_id=local_emp.id, role=Role.ADMIN))

        await self.session.flush()
        return badge_to_id

    async def _sync_supervisors(
        self,
        employees: list[SeedEmployeeRow],
        badge_to_id: dict[str, int],
        email_to_id: dict[str, int],
        name_to_id: dict[str, int],
    ) -> None:
        remote_emp_to_badge = {
            e.remote_emp_id: e.badge_id for e in employees if e.remote_emp_id is not None
        }
        for emp in employees:
            manager_local_id: int | None = None
            if emp.reporting_manager_emp_id and emp.reporting_manager_emp_id in remote_emp_to_badge:
                manager_local_id = badge_to_id.get(remote_emp_to_badge[emp.reporting_manager_emp_id])
            elif emp.reporting_manager_ref:
                ref = emp.reporting_manager_ref.strip()
                manager_local_id = (
                    badge_to_id.get(ref)
                    or email_to_id.get(ref.lower())
                    or name_to_id.get(ref.lower())
                )

            employee_local_id = badge_to_id.get(emp.badge_id)
            if not manager_local_id or not employee_local_id or manager_local_id == employee_local_id:
                continue

            local_emp = await self.session.get(Employee, employee_local_id)
            if local_emp and local_emp.supervisor_id != manager_local_id:
                local_emp.supervisor_id = manager_local_id
                self.session.add(local_emp)
                self.result.supervisors_linked += 1

            mgr_roles = {
                r.role
                for r in (
                    await self.session.scalars(
                        select(EmployeeRole).where(EmployeeRole.employee_id == manager_local_id)
                    )
                ).all()
            }
            if Role.APPROVER not in mgr_roles:
                self.session.add(EmployeeRole(employee_id=manager_local_id, role=Role.APPROVER))

            existing_app = (
                await self.session.scalars(
                    select(EmployeeApprover).where(
                        EmployeeApprover.employee_id == employee_local_id,
                        EmployeeApprover.approver_id == manager_local_id,
                    )
                )
            ).first()
            if not existing_app:
                self.session.add(
                    EmployeeApprover(
                        employee_id=employee_local_id,
                        approver_id=manager_local_id,
                        is_active=True,
                    )
                )
                self.result.approver_lines_created += 1

        await self.session.flush()

    async def _sync_balances(
        self,
        employees: list[SeedEmployeeRow],
        balances: list[SeedBalanceRow],
        active_year: LeaveYear,
        lt_lookup: dict[str, LeaveType],
        badge_to_id: dict[str, int],
    ) -> None:
        remote_emp_to_badge = {
            e.remote_emp_id: e.badge_id for e in employees if e.remote_emp_id is not None
        }
        for rec in balances:
            badge = rec.badge_id or (
                remote_emp_to_badge.get(rec.remote_emp_id, "") if rec.remote_emp_id else ""
            )
            if not badge or badge in SPECIAL_EXCLUSIONS or badge == "SOL-BAN-18033":
                self.result.rows_skipped += 1
                continue
            emp_id = badge_to_id.get(badge)
            lt = lt_lookup.get(rec.leave_type_name.strip().lower())
            if not emp_id or not lt:
                self.result.rows_skipped += 1
                self.result.warnings.append(
                    f"Balance skipped ({badge} / {rec.leave_type_name}): unknown employee or leave type."
                )
                continue

            if rec.total_leave_days >= Decimal("1000"):
                alloc = Decimal("0.00")
                carry = Decimal("0.00")
                raw_used = Decimal("0.00")
            else:
                alloc = rec.total_leave_days
                carry = rec.carryforward_days
                raw_used = max(Decimal("0.00"), alloc + carry - rec.available_days)

            elt = (
                await self.session.scalars(
                    select(EmployeeLeaveType).where(
                        EmployeeLeaveType.employee_id == emp_id,
                        EmployeeLeaveType.leave_type_id == lt.id,
                        EmployeeLeaveType.leave_year_id == active_year.id,
                    )
                )
            ).first()
            if not elt:
                self.session.add(
                    EmployeeLeaveType(
                        employee_id=emp_id,
                        leave_type_id=lt.id,
                        leave_year_id=active_year.id,
                        allocated_days=alloc,
                    )
                )
            elif elt.allocated_days != alloc:
                elt.allocated_days = alloc
                self.session.add(elt)

            lb = (
                await self.session.scalars(
                    select(LeaveBalance).where(
                        LeaveBalance.employee_id == emp_id,
                        LeaveBalance.leave_type_id == lt.id,
                        LeaveBalance.leave_year_id == active_year.id,
                    )
                )
            ).first()
            if not lb:
                self.session.add(
                    LeaveBalance(
                        employee_id=emp_id,
                        leave_type_id=lt.id,
                        leave_year_id=active_year.id,
                        allocated=alloc,
                        carried_forward=carry,
                        used=raw_used,
                        pending=Decimal("0.00"),
                    )
                )
                self.result.balances_created += 1
            else:
                # Account for existing pending days so available = alloc + carry - used - pending never goes negative
                if rec.total_leave_days >= Decimal("1000"):
                    used = Decimal("0.00")
                else:
                    max_used = max(Decimal("0.00"), alloc + carry - lb.pending)
                    used = min(max(Decimal("0.00"), alloc + carry - rec.available_days - lb.pending), max_used)
                min_total = used + lb.pending
                if alloc + carry < min_total:
                    alloc = max(Decimal("0.00"), min_total - carry)
                    if elt and elt.allocated_days != alloc:
                        elt.allocated_days = alloc
                        self.session.add(elt)
                if lb.allocated != alloc or lb.carried_forward != carry or lb.used != used:
                    lb.allocated = alloc
                    lb.carried_forward = carry
                    lb.used = used
                    self.session.add(lb)
                    self.result.balances_updated += 1

        await self.session.flush()

    async def _sync_requests(
        self,
        requests: list[SeedRequestRow],
        active_year: LeaveYear,
        lt_lookup: dict[str, LeaveType],
        badge_to_id: dict[str, int],
    ) -> None:
        admin_emp = (
            await self.session.scalars(select(Employee).where(Employee.email == "admin@solshare.com"))
        ).first() or (
            await self.session.scalars(select(Employee).where(Employee.email == "pnc@solshare.com"))
        ).first()
        admin_id = admin_emp.id if admin_emp else None

        for r in requests:
            emp_id = badge_to_id.get(r.badge_id)
            lt = lt_lookup.get(r.leave_type_name.strip().lower())
            if not emp_id or not lt:
                self.result.rows_skipped += 1
                self.result.warnings.append(
                    f"Request skipped ({r.badge_id} / {r.leave_type_name}): unknown employee or leave type."
                )
                continue

            breakdown = (r.start_date_breakdown or "").lower()
            if breakdown == "first_half":
                day_type = DayType.FIRST_HALF
            elif breakdown == "second_half":
                day_type = DayType.SECOND_HALF
            else:
                day_type = DayType.FULL_DAY

            if day_type != DayType.FULL_DAY and r.start_date != r.end_date:
                day_type = DayType.FULL_DAY

            chargeable = (
                r.requested_days
                if r.requested_days > Decimal("0")
                else (Decimal("0.50") if day_type != DayType.FULL_DAY else Decimal("1.00"))
            )

            status_raw = r.status.lower()
            if status_raw == "approved":
                req_status = RequestStatus.APPROVED
            elif status_raw == "cancelled":
                req_status = RequestStatus.CANCELLED
            elif status_raw == "rejected":
                req_status = RequestStatus.REJECTED
            else:
                req_status = RequestStatus.PENDING

            existing_req = (
                await self.session.scalars(
                    select(LeaveRequest).where(
                        LeaveRequest.employee_id == emp_id,
                        LeaveRequest.leave_type_id == lt.id,
                        LeaveRequest.start_date == r.start_date,
                        LeaveRequest.end_date == r.end_date,
                    )
                )
            ).first()
            if existing_req:
                self.result.rows_skipped += 1
                continue

            leave_req = LeaveRequest(
                employee_id=emp_id,
                leave_type_id=lt.id,
                leave_year_id=active_year.id,
                start_date=r.start_date,
                end_date=r.end_date,
                day_type=day_type,
                chargeable_days=chargeable,
                reason=r.description or f"{r.leave_type_name} request",
                status=req_status,
                submitted_at=r.created_at,
                final_decided_at=r.created_at if req_status == RequestStatus.APPROVED else None,
            )
            self.session.add(leave_req)
            await self.session.flush()
            self.result.requests_created += 1

            self.session.add(
                LeaveRequestAllocation(
                    leave_request_id=leave_req.id,
                    leave_year_id=active_year.id,
                    days=chargeable,
                )
            )

            approver_ids = [
                row.approver_id
                for row in (
                    await self.session.scalars(
                        select(EmployeeApprover).where(
                            EmployeeApprover.employee_id == emp_id,
                            EmployeeApprover.is_active.is_(True),
                        )
                    )
                ).all()
            ]
            if not approver_ids:
                emp_obj = await self.session.get(Employee, emp_id)
                if emp_obj and emp_obj.supervisor_id:
                    approver_ids = [emp_obj.supervisor_id]
                elif admin_id and admin_id != emp_id:
                    approver_ids = [admin_id]

            for app_id in approver_ids:
                if req_status == RequestStatus.APPROVED:
                    app_status = ApprovalStatus.APPROVED
                    acted = r.created_at
                elif req_status == RequestStatus.REJECTED:
                    app_status = ApprovalStatus.REJECTED
                    acted = r.created_at
                elif req_status == RequestStatus.CANCELLED:
                    app_status = ApprovalStatus.SKIPPED
                    acted = None
                else:
                    app_status = ApprovalStatus.PENDING
                    acted = None
                self.session.add(
                    LeaveRequestApproval(
                        leave_request_id=leave_req.id,
                        approver_id=app_id,
                        status=app_status,
                        acted_at=acted,
                    )
                )

        await self.session.flush()


EMP_TEMPLATE_HEADERS = [
    "badge_id",
    "employee_first_name",
    "employee_last_name",
    "email",
    "phone",
    "department",
    "job_position",
    "reporting_manager_badge",
    "date_joined",
    "is_active",
    "is_superuser",
    "is_staff",
]

BAL_TEMPLATE_HEADERS = [
    "badge_id",
    "leave_type_name",
    "total_leave_days",
    "carryforward_days",
    "available_days",
]

REQ_TEMPLATE_HEADERS = [
    "badge_id",
    "leave_type_name",
    "start_date",
    "end_date",
    "requested_days",
    "status",
    "start_date_breakdown",
    "description",
]


async def _snapshot_template_rows(
    session: AsyncSession,
) -> tuple[list[list[Any]], list[list[Any]], list[list[Any]]]:
    employees = list((await session.scalars(select(Employee).order_by(Employee.id))).all())
    depts = {d.id: d.name for d in (await session.scalars(select(Department))).all()}
    emp_by_id = {e.id: e for e in employees}
    admin_ids = {
        r.employee_id
        for r in (
            await session.scalars(select(EmployeeRole).where(EmployeeRole.role == Role.ADMIN))
        ).all()
    }

    emp_rows: list[list[Any]] = []
    for e in employees:
        if e.employee_code == "ADMIN":
            continue
        parts = (e.full_name or "").strip().split(None, 1)
        first = parts[0] if parts else ""
        last = parts[1] if len(parts) > 1 else ""
        mgr = emp_by_id.get(e.supervisor_id) if e.supervisor_id else None
        emp_rows.append([
            e.employee_code,
            first,
            last,
            e.email,
            e.phone or "",
            depts.get(e.department_id, "General Management"),
            e.designation or "",
            mgr.employee_code if mgr else "",
            e.joining_date.isoformat() if e.joining_date else "",
            "true" if e.is_active else "false",
            "true" if e.id in admin_ids else "false",
            "false",
        ])
    if not emp_rows:
        emp_rows.append([
            "SOL-BAN-99001", "Jane", "Doe", "jane.doe@solshare.com", "",
            "Operations", "Engineer", "", "2026-01-01", "true", "false", "false",
        ])

    active_year = (
        await session.scalars(select(LeaveYear).where(LeaveYear.is_active.is_(True)))
    ).first()
    lt_by_id = {lt.id: lt.name for lt in (await session.scalars(select(LeaveType))).all()}

    bal_rows: list[list[Any]] = []
    if active_year:
        bals = list(
            (
                await session.scalars(
                    select(LeaveBalance)
                    .where(LeaveBalance.leave_year_id == active_year.id)
                    .order_by(LeaveBalance.employee_id, LeaveBalance.leave_type_id)
                )
            ).all()
        )
        for b in bals:
            emp = emp_by_id.get(b.employee_id)
            if not emp:
                continue
            avail = b.allocated + b.carried_forward - b.used - b.pending
            bal_rows.append([
                emp.employee_code,
                lt_by_id.get(b.leave_type_id, ""),
                str(b.allocated),
                str(b.carried_forward),
                str(avail),
            ])
    if not bal_rows:
        bal_rows.append(["SOL-BAN-99001", "Annual Leave", "14.00", "0.00", "14.00"])

    req_rows: list[list[Any]] = []
    if active_year:
        reqs = list(
            (
                await session.scalars(
                    select(LeaveRequest)
                    .where(LeaveRequest.leave_year_id == active_year.id)
                    .order_by(LeaveRequest.start_date.desc())
                    .limit(100)
                )
            ).all()
        )
        for r in reqs:
            emp = emp_by_id.get(r.employee_id)
            if not emp:
                continue
            status_val = r.status.value if hasattr(r.status, "value") else str(r.status)
            day_val = r.day_type.value if hasattr(r.day_type, "value") else str(r.day_type)
            req_rows.append([
                emp.employee_code,
                lt_by_id.get(r.leave_type_id, ""),
                r.start_date.isoformat(),
                r.end_date.isoformat(),
                str(r.chargeable_days),
                status_val.lower(),
                day_val.lower(),
                r.reason or "",
            ])
    if not req_rows:
        req_rows.append([
            "SOL-BAN-99001", "Casual Leave", "2026-11-10", "2026-11-10",
            "1.00", "approved", "full_day", "Personal work",
        ])

    return emp_rows, bal_rows, req_rows


async def generate_seed_template_xlsx(session: AsyncSession) -> bytes:
    """Build a 3-sheet .xlsx template prefilled with current DB layout for easy HR edits."""
    emp_rows, bal_rows, req_rows = await _snapshot_template_rows(session)
    wb = XlsxWorkbookBuilder()

    for title, headers, data_rows in (
        ("Employees", EMP_TEMPLATE_HEADERS, emp_rows),
        ("Leave Balances", BAL_TEMPLATE_HEADERS, bal_rows),
        ("Leave Requests", REQ_TEMPLATE_HEADERS, req_rows),
    ):
        cols = len(headers)
        rows: list[list[CellSpec]] = [
            [CellSpec(h, STYLE_HEADER) for h in headers]
        ]
        for idx, r in enumerate(data_rows, start=1):
            st = STYLE_TEXT_ALT if idx % 2 == 0 else STYLE_TEXT
            rows.append([CellSpec(val, st) for val in r])
        wb.add_sheet(
            SheetSpec(
                title=title,
                rows=rows,
                row_heights={0: 24.0},
                freeze_row=1,
            )
        )
    return wb.build_bytes()


async def generate_seed_template_csv(
    session: AsyncSession,
    kind: Literal["employees", "leave_balances", "leave_requests"],
) -> bytes:
    emp_rows, bal_rows, req_rows = await _snapshot_template_rows(session)
    if kind == "employees":
        header, rows = EMP_TEMPLATE_HEADERS, emp_rows
    elif kind == "leave_balances":
        header, rows = BAL_TEMPLATE_HEADERS, bal_rows
    else:
        header, rows = REQ_TEMPLATE_HEADERS, req_rows
    safe_rows = [[csv_safe(c) for c in row] for row in rows]
    return b"\xef\xbb\xbf" + csv_chunk(header, safe_rows)


REQUIRED_REMOTE_SCHEMA: dict[str, set[str]] = {
    "employee_employee": {
        "id",
        "badge_id",
        "employee_first_name",
        "employee_last_name",
        "phone",
        "is_active",
        "employee_user_id_id",
    },
    "auth_user": {
        "id",
        "email",
        "password",
        "is_superuser",
        "is_staff",
        "is_active",
        "date_joined",
    },
    "employee_employeeworkinformation": {
        "employee_id_id",
        "department_id_id",
        "job_position_id_id",
        "reporting_manager_id_id",
    },
    "base_department": {"id", "department"},
    "base_jobposition": {"id", "job_position"},
    "leave_availableleave": {
        "employee_id_id",
        "leave_type_id_id",
        "available_days",
        "total_leave_days",
        "carryforward_days",
    },
    "leave_leavetype": {"id", "name"},
    "leave_leaverequest": {
        "id",
        "created_at",
        "employee_id_id",
        "leave_type_id_id",
        "start_date",
        "end_date",
        "requested_days",
        "status",
        "start_date_breakdown",
        "description",
    },
}


async def _validate_remote_schema(conn) -> None:
    """Ensure the remote HR PostgreSQL database has all required tables and columns."""
    res = await conn.execute(
        sa.text(
            "SELECT table_name, column_name "
            "FROM information_schema.columns "
            "WHERE table_schema = 'public';"
        )
    )
    existing: dict[str, set[str]] = {}
    for row in res.mappings().all():
        existing.setdefault(row["table_name"], set()).add(row["column_name"])

    missing_tables: list[str] = []
    missing_cols: list[str] = []
    for table, required_cols in REQUIRED_REMOTE_SCHEMA.items():
        if table not in existing:
            missing_tables.append(table)
        else:
            diff = sorted(required_cols - existing[table])
            if diff:
                missing_cols.append(f"{table} ({', '.join(diff)})")

    if missing_tables or missing_cols:
        parts = ["Remote HR database is missing required schema fields:"]
        if missing_tables:
            parts.append(f"• Missing table(s): {', '.join(missing_tables)}")
        if missing_cols:
            parts.append(f"• Missing column(s): {'; '.join(missing_cols)}")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "\n".join(parts))


async def run_remote_db_sync(
    session: AsyncSession,
    *,
    dry_run: bool = False,
    remote_db_url: str | None = None,
) -> SeedResult:
    """Connect read-only to REMOTE_DB_URL and sync into local LMS DB."""
    url = (remote_db_url or "").strip() or get_remote_db_url()
    if not url:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Remote HR database URL is not configured on the server. Paste a PostgreSQL URL or use CSV/Excel upload.",
        )

    if url.startswith("postgres://"):
        async_url = url.replace("postgres://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgresql://"):
        async_url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgresql+asyncpg://"):
        async_url = url
    else:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Remote HR database URL must start with postgres:// or postgresql://.",
        )

    engine = create_async_engine(async_url, echo=False)
    try:
        try:
            async with engine.connect() as conn:
                await conn.execute(sa.text("SET TRANSACTION READ ONLY;"))
                await _validate_remote_schema(conn)
                emp_res = await conn.execute(
                    sa.text("""
                        SELECT
                            e.id AS emp_id,
                            e.badge_id,
                            e.employee_first_name,
                            e.employee_last_name,
                            e.phone,
                            e.is_active AS emp_active,
                            u.email,
                            u.password AS password_hash,
                            u.is_superuser,
                            u.is_staff,
                            u.is_active AS user_active,
                            u.date_joined,
                            d.department AS department_name,
                            p.job_position,
                            w.reporting_manager_id_id AS reporting_manager_emp_id
                        FROM employee_employee e
                        JOIN auth_user u ON e.employee_user_id_id = u.id
                        LEFT JOIN employee_employeeworkinformation w ON w.employee_id_id = e.id
                        LEFT JOIN base_department d ON w.department_id_id = d.id
                        LEFT JOIN base_jobposition p ON w.job_position_id_id = p.id
                        ORDER BY e.id;
                    """)
                )
                emp_raw = emp_res.mappings().all()

                bal_res = await conn.execute(
                    sa.text("""
                        SELECT
                            al.employee_id_id,
                            lt.name AS leave_type_name,
                            al.available_days,
                            al.total_leave_days,
                            al.carryforward_days
                        FROM leave_availableleave al
                        JOIN leave_leavetype lt ON al.leave_type_id_id = lt.id;
                    """)
                )
                bal_raw = bal_res.mappings().all()

                active_year = (
                    await session.scalars(select(LeaveYear).where(LeaveYear.is_active.is_(True)))
                ).first()
                start_d = active_year.start_date if active_year else datetime.date(2026, 4, 1)
                end_d = active_year.end_date if active_year else datetime.date(2027, 3, 31)

                req_res = await conn.execute(
                    sa.text("""
                        SELECT
                            lr.id AS remote_id,
                            lr.created_at,
                            e.badge_id,
                            lt.name AS leave_type_name,
                            lr.start_date,
                            lr.end_date,
                            lr.requested_days,
                            lr.status,
                            lr.start_date_breakdown,
                            lr.description
                        FROM leave_leaverequest lr
                        JOIN employee_employee e ON lr.employee_id_id = e.id
                        JOIN leave_leavetype lt ON lr.leave_type_id_id = lt.id
                        WHERE lr.start_date >= :start_date AND lr.start_date <= :end_date
                        ORDER BY lr.start_date, lr.id;
                    """),
                    {"start_date": start_d, "end_date": end_d},
                )
                req_raw = req_res.mappings().all()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Could not read from Remote HR database: {exc}",
            ) from None
    finally:
        await engine.dispose()

    employees = [
        SeedEmployeeRow(
            remote_emp_id=r["emp_id"],
            badge_id=(r["badge_id"] or "").strip(),
            first_name=(r["employee_first_name"] or "").strip(),
            last_name=(r["employee_last_name"] or "").strip(),
            email=(r["email"] or "").strip().lower(),
            password_hash=r["password_hash"],
            phone=(r["phone"] or "").strip() or None,
            is_active=bool(r["emp_active"] and r["user_active"]),
            is_superuser=bool(r["is_superuser"]),
            is_staff=bool(r["is_staff"]),
            date_joined=r["date_joined"].date() if r["date_joined"] else datetime.date(2025, 1, 1),
            department_name=r["department_name"],
            job_position=(r["job_position"] or "").strip() or None,
            reporting_manager_emp_id=r["reporting_manager_emp_id"],
        )
        for r in emp_raw
        if (r["badge_id"] or "").strip() and (r["email"] or "").strip()
    ]
    balances = [
        SeedBalanceRow(
            badge_id="",
            remote_emp_id=r["employee_id_id"],
            leave_type_name=r["leave_type_name"],
            available_days=Decimal(str(r["available_days"] or 0)),
            total_leave_days=Decimal(str(r["total_leave_days"] or 0)),
            carryforward_days=Decimal(str(r["carryforward_days"] or 0)),
        )
        for r in bal_raw
    ]
    requests = [
        SeedRequestRow(
            remote_id=r["remote_id"],
            created_at=(
                r["created_at"].replace(tzinfo=datetime.timezone.utc)
                if r["created_at"] and r["created_at"].tzinfo is None
                else (r["created_at"] or datetime.datetime.now(datetime.timezone.utc))
            ),
            badge_id=(r["badge_id"] or "").strip(),
            leave_type_name=r["leave_type_name"],
            start_date=r["start_date"],
            end_date=r["end_date"],
            requested_days=Decimal(str(r["requested_days"] or 0)),
            status=(r["status"] or "requested").strip().lower(),
            start_date_breakdown=r["start_date_breakdown"],
            description=(r["description"] or "").strip() or None,
        )
        for r in req_raw
        if (r["badge_id"] or "").strip()
    ]

    syncer = SeedSynchronizer(session)
    return await syncer.sync_all(
        employees,
        balances,
        requests,
        dry_run=dry_run,
        sheets_detected=[
            f"Employees & DB Passwords ({len(employees)})",
            f"Leave Balances ({len(balances)})",
            f"Leave Requests ({len(requests)})",
        ],
    )
