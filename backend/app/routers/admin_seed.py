"""Super Admin & delegated HR database import endpoints."""

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db.session import get_session
from app.models.employee import Employee, EmployeeRole, Role, is_super_admin_employee
from app.services.audit import record
from app.services.seed_import import (
    SeedSynchronizer,
    generate_seed_template_csv,
    generate_seed_template_xlsx,
    get_seed_status,
    parse_seed_upload,
    run_remote_db_sync,
)

router = APIRouter(prefix="/admin/seed", tags=["admin-seed"])


async def require_data_import_access(
    actor: Employee = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Employee:
    """Allow any ADMIN, Super Admin, or delegated employee to use CSV/Excel Data Import."""
    if is_super_admin_employee(actor) or bool(actor.can_import_data):
        return actor
    has_admin = (
        await session.scalars(
            select(EmployeeRole).where(
                EmployeeRole.employee_id == actor.id,
                EmployeeRole.role == Role.ADMIN,
            )
        )
    ).first()
    if has_admin:
        return actor
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        "Only Admin, Super Admin, or an authorized employee can access Data Import.",
    )


async def require_password_sync_access(
    actor: Employee = Depends(get_current_user),
) -> Employee:
    """Allow only Super Admin or employees explicitly granted password/remote-sync access."""
    if is_super_admin_employee(actor) or bool(actor.can_import_data):
        return actor
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        "Only Super Admin or an authorized employee can fetch/sync passwords.",
    )


async def require_super_admin(
    actor: Employee = Depends(get_current_user),
) -> Employee:
    """Allow only Super Admin."""
    if is_super_admin_employee(actor):
        return actor
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        "Only Super Admin can manage Data Import permissions.",
    )


DATA_IMPORT_ACCESS = [Depends(require_data_import_access)]
PASSWORD_SYNC_ACCESS = [Depends(require_password_sync_access)]
SUPER_ADMIN_ONLY = [Depends(require_super_admin)]


@router.get("/status", dependencies=DATA_IMPORT_ACCESS)
async def seed_status(session: AsyncSession = Depends(get_session)):
    """Return current directory/leave counts and remote DB availability."""
    return await get_seed_status(session)


@router.get("/template", dependencies=DATA_IMPORT_ACCESS)
async def download_seed_template(
    format: str = "xlsx",
    kind: str = "all",
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Download a prefilled Excel (.xlsx) or CSV (.csv) seed template matching the HR schema."""
    fmt = (format or "xlsx").strip().lower()
    if fmt == "xlsx":
        payload = await generate_seed_template_xlsx(session)
        return Response(
            content=payload,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="lms-seed-template.xlsx"'},
        )
    if fmt == "csv":
        if kind not in ("employees", "leave_balances", "leave_requests"):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "For CSV templates, specify kind=employees, leave_balances, or leave_requests.",
            )
        payload = await generate_seed_template_csv(session, kind)
        return Response(
            content=payload,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="lms-seed-{kind}.csv"'},
        )
    raise HTTPException(
        status.HTTP_400_BAD_REQUEST,
        "Unsupported template format. Choose 'xlsx' or 'csv'.",
    )


@router.post("/import", dependencies=DATA_IMPORT_ACCESS)
async def import_seed_file(
    file: UploadFile = File(...),
    import_kind: str = Form("auto"),
    dry_run: bool = Form(False),
    session: AsyncSession = Depends(get_session),
    actor: Employee = Depends(get_current_user),
):
    """Upload an Excel (.xlsx) or CSV (.csv) export from HR to seed/update LMS (Admin only)."""
    payload = await file.read()
    employees, balances, requests, detected, warnings = parse_seed_upload(
        file.filename or "", payload, import_kind=import_kind
    )
    if not (is_super_admin_employee(actor) or bool(actor.can_import_data)):
        for emp in employees:
            emp.password_hash = None
    if not employees and not balances and not requests:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No valid employee, balance, or leave request rows found in the uploaded file.",
        )

    syncer = SeedSynchronizer(session)
    result = await syncer.sync_all(
        employees,
        balances,
        requests,
        dry_run=dry_run,
        sheets_detected=detected,
        initial_warnings=warnings,
    )

    if not dry_run:
        await record(
            session,
            actor.id,
            "seed",
            None,
            "SEED_IMPORT",
            new={
                "filename": file.filename,
                "import_kind": import_kind,
                **result.to_dict(),
            },
        )
        await session.commit()

    return result.to_dict()


class RemoteSyncRequest(BaseModel):
    remote_db_url: str | None = None


@router.post("/remote-sync", dependencies=PASSWORD_SYNC_ACCESS)
async def sync_from_remote_db(
    dry_run: bool = False,
    payload: RemoteSyncRequest | None = Body(default=None),
    session: AsyncSession = Depends(get_session),
    actor: Employee = Depends(get_current_user),
):
    """Run read-only synchronization from the configured remote HR database."""
    result = await run_remote_db_sync(
        session,
        dry_run=dry_run,
        remote_db_url=payload.remote_db_url if payload else None,
    )
    if not dry_run:
        await record(
            session,
            actor.id,
            "seed",
            None,
            "SEED_REMOTE_SYNC",
            new=result.to_dict(),
        )
        await session.commit()

    return result.to_dict()


class AdminIdsUpdate(BaseModel):
    employee_ids: list[int]


@router.get("/admins", dependencies=SUPER_ADMIN_ONLY)
async def get_seeded_admins(session: AsyncSession = Depends(get_session)):
    """Return active employees and which ones currently have the ADMIN role (Super Admin only)."""
    employees = (
        await session.scalars(
            select(Employee).where(Employee.is_active == True).order_by(Employee.full_name)  # noqa: E712
        )
    ).all()
    admin_emp_ids = set(
        (
            await session.scalars(
                select(EmployeeRole.employee_id).where(EmployeeRole.role == Role.ADMIN)
            )
        ).all()
    )
    items = [
        {
            "id": e.id,
            "employee_code": e.employee_code,
            "full_name": e.full_name,
            "email": e.email,
            "is_admin": e.id in admin_emp_ids,
            "is_super_admin": is_super_admin_employee(e),
        }
        for e in employees
    ]
    return {
        "admin_ids": [e["id"] for e in items if e["is_admin"] and not e["is_super_admin"]],
        "employees": items,
    }


@router.put("/admins", dependencies=SUPER_ADMIN_ONLY)
async def update_seeded_admins(
    payload: AdminIdsUpdate,
    session: AsyncSession = Depends(get_session),
    actor: Employee = Depends(get_current_user),
):
    """Assign or revoke the ADMIN role for employees (Super Admin only)."""
    target_ids = set(payload.employee_ids)
    employees = (await session.scalars(select(Employee))).all()
    current_admin_ids = set(
        (
            await session.scalars(
                select(EmployeeRole.employee_id).where(EmployeeRole.role == Role.ADMIN)
            )
        ).all()
    )
    old_ids = sorted(
        e.id for e in employees if e.id in current_admin_ids and not is_super_admin_employee(e)
    )
    new_ids = []
    for emp in employees:
        if is_super_admin_employee(emp):
            continue
        should_be_admin = emp.id in target_ids and emp.is_active
        is_currently_admin = emp.id in current_admin_ids
        if should_be_admin and not is_currently_admin:
            session.add(EmployeeRole(employee_id=emp.id, role=Role.ADMIN))
        elif not should_be_admin and is_currently_admin:
            await session.execute(
                delete(EmployeeRole).where(
                    EmployeeRole.employee_id == emp.id,
                    EmployeeRole.role == Role.ADMIN,
                )
            )
        if should_be_admin:
            new_ids.append(emp.id)
    new_ids.sort()
    await record(
        session,
        actor.id,
        "seed",
        None,
        "SEED_ADMIN_ASSIGN",
        old={"admin_ids": old_ids},
        new={"admin_ids": new_ids},
    )
    await session.commit()
    return {"admin_ids": new_ids}
