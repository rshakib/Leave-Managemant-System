"""Offline unit tests for Admin CSV/Excel seed import and XLSX reader."""

import datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.models.department import Department
from app.models.division import Division
from app.models.employee import Employee
from app.models.leave_type import LeaveType
from app.models.leave_year import LeaveYear
from app.services.seed_import import (
    SeedEmployeeRow,
    SeedSynchronizer,
    parse_seed_upload,
)
from app.services.xlsx_reader import excel_serial_to_date, read_xlsx_sheets
from app.services.xlsx_writer import CellSpec, SheetSpec, XlsxWorkbookBuilder


def test_xlsx_reader_roundtrip_and_serial_date():
    wb = XlsxWorkbookBuilder()
    wb.add_sheet(
        SheetSpec(
            title="Employees",
            rows=[
                [CellSpec("badge_id"), CellSpec("email"), CellSpec("date_joined")],
                [CellSpec("SOL-BAN-9001"), CellSpec("alice@solshare.com"), CellSpec("2026-01-15")],
            ],
        )
    )
    wb.add_sheet(
        SheetSpec(
            title="Leave Balances",
            rows=[
                [CellSpec("badge_id"), CellSpec("leave_type_name"), CellSpec("total_leave_days")],
                [CellSpec("SOL-BAN-9001"), CellSpec("Annual Leave"), CellSpec(14)],
            ],
        )
    )
    sheets = read_xlsx_sheets(wb.build_bytes())
    assert list(sheets.keys()) == ["Employees", "Leave Balances"]
    assert sheets["Employees"][1] == ["SOL-BAN-9001", "alice@solshare.com", "2026-01-15"]
    assert sheets["Leave Balances"][1] == ["SOL-BAN-9001", "Annual Leave", "14"]
    assert excel_serial_to_date(46037) == datetime.date(2026, 1, 15)


def test_parse_seed_upload_multisheet_xlsx_and_csv_aliases():
    wb = XlsxWorkbookBuilder()
    wb.add_sheet(
        SheetSpec(
            title="Employees",
            rows=[
                [
                    CellSpec("Badge ID"),
                    CellSpec("First Name"),
                    CellSpec("Last Name"),
                    CellSpec("Work Email"),
                    CellSpec("Department"),
                    CellSpec("Reporting Manager"),
                ],
                [
                    CellSpec("SOL-BAN-9001"),
                    CellSpec("Alice"),
                    CellSpec("Rahman"),
                    CellSpec("alice@solshare.com"),
                    CellSpec("Operations"),
                    CellSpec("SOL-BAN-9000"),
                ],
            ],
        )
    )
    wb.add_sheet(
        SheetSpec(
            title="Leave Balances",
            rows=[
                [CellSpec("Badge ID"), CellSpec("Leave Type"), CellSpec("Total Leave Days"), CellSpec("Available Days")],
                [CellSpec("SOL-BAN-9001"), CellSpec("Annual Leave"), CellSpec("14"), CellSpec("10")],
            ],
        )
    )
    wb.add_sheet(
        SheetSpec(
            title="Leave Requests",
            rows=[
                [
                    CellSpec("Badge ID"),
                    CellSpec("Leave Type"),
                    CellSpec("Start Date"),
                    CellSpec("End Date"),
                    CellSpec("Requested Days"),
                    CellSpec("Status"),
                    CellSpec("Start Date Breakdown"),
                ],
                [
                    CellSpec("SOL-BAN-9001"),
                    CellSpec("Annual Leave"),
                    CellSpec("2026-11-10"),
                    CellSpec("2026-11-10"),
                    CellSpec("0.5"),
                    CellSpec("approved"),
                    CellSpec("first_half"),
                ],
            ],
        )
    )

    emps, bals, reqs, detected, warnings = parse_seed_upload("hr_export.xlsx", wb.build_bytes())
    assert not warnings
    assert len(detected) == 3
    assert len(emps) == 1
    assert emps[0].full_name == "Alice Rahman"
    assert emps[0].reporting_manager_ref == "SOL-BAN-9000"
    assert len(bals) == 1
    assert bals[0].total_leave_days == Decimal("14")
    assert bals[0].available_days == Decimal("10")
    assert len(reqs) == 1
    assert reqs[0].start_date_breakdown == "first_half"

    csv_bytes = (
        "badge_id,full_name,email,department\n"
        "SOL-BAN-9002,Bob Karim,bob@solshare.com,Engineering\n"
    ).encode("utf-8")
    c_emps, c_bals, c_reqs, _, _ = parse_seed_upload("employees.csv", csv_bytes, import_kind="employees")
    assert len(c_emps) == 1
    assert c_emps[0].first_name == "Bob"
    assert c_emps[0].last_name == "Karim"
    assert c_bals == [] and c_reqs == []


def test_parse_seed_upload_rejects_bad_extension():
    with pytest.raises(HTTPException) as exc:
        parse_seed_upload("data.json", b"{}")
    assert exc.value.status_code == 400


@pytest.mark.anyio
async def test_seed_synchronizer_dry_run_rolls_back():
    session = AsyncMock()
    session.add = MagicMock()

    next_id = 100

    async def fake_flush():
        nonlocal next_id
        for call in session.add.call_args_list:
            obj = call[0][0]
            if hasattr(obj, "id") and getattr(obj, "id", None) is None:
                next_id += 1
                obj.id = next_id

    session.flush.side_effect = fake_flush

    empty_scalars = MagicMock()
    empty_scalars.all.return_value = []
    empty_scalars.first.return_value = None

    div_scalars = MagicMock()
    div_scalars.first.return_value = Division(id=1, name="Head Office", is_active=True)
    dept_scalars = MagicMock()
    dept_scalars.first.return_value = Department(id=2, name="General Management", division_id=1, is_active=True)
    ops_scalars = MagicMock()
    ops_scalars.first.return_value = None

    year_scalars = MagicMock()
    year_scalars.first.return_value = LeaveYear(
        id=1, name="2026-2027", start_date=datetime.date(2026, 4, 1), end_date=datetime.date(2027, 3, 31), is_active=True
    )
    lt_scalars = MagicMock()
    lt_scalars.all.return_value = [LeaveType(id=1, code="AL", name="Annual Leave", default_quota=Decimal("14"))]

    session.scalars.side_effect = [
        empty_scalars,  # existing_emps
        div_scalars,    # Head Office
        dept_scalars,   # General Management
        ops_scalars,    # Operations (created)
        empty_scalars,  # local_emp lookup
        empty_scalars,  # EmployeeRole lookup
        year_scalars,   # active LeaveYear
        lt_scalars,     # LeaveTypes
    ]

    syncer = SeedSynchronizer(session)
    res = await syncer.sync_all(
        [
            SeedEmployeeRow(
                badge_id="SOL-BAN-9001",
                first_name="Alice",
                last_name="Rahman",
                email="alice@solshare.com",
                department_name="Operations",
            )
        ],
        [],
        [],
        dry_run=True,
    )

    assert res.dry_run is True
    assert res.departments_created == 1
    assert res.employees_inserted == 1
    session.rollback.assert_awaited_once()
