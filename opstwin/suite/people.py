"""Recruiting, employee records, attendance and payroll tracking."""
import re
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import field_validator

from .. import crm, platform
from ..models import Form, Name, Notes, Short, amount_minor, normalize_email, timestamp
from .shared import HR, Money, Slice, add, get, local_today, member, notice, rows, update

Status = Literal["Active", "Inactive"]


class Candidate(Form):
    full_name: Name
    email: str
    position: Name
    notes: Notes = ""

    _email = field_validator("email")(normalize_email)


class CandidateStage(Form):
    stage: Literal["Applied", "Interview", "Offered", "Rejected"]


class Hire(Form):
    department: Name
    starts_on: date
    base_pay: Money = 0
    user_id: UUID | None = None


class Employee(Hire):
    full_name: Name
    work_email: str
    job_title: Name
    status: Status = "Active"

    _email = field_validator("work_email")(normalize_email)


class Punch(Form):
    employee_id: UUID | None = None
    action: Literal["Check in", "Check out"]


class Payroll(Form):
    employee_id: UUID
    period: str
    additions: Money = 0
    deductions: Money = 0

    @field_validator("period")
    @classmethod
    def validate_period(cls, value):
        if not re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", value):
            raise ValueError("Use a payroll month in YYYY-MM format.")
        return value


class PayrollStatus(Form):
    status: Literal["Approved", "Paid"]
    reference: Short = ""


def employee_values(tx, who, form):
    return {
        "full_name": form.full_name, "work_email": form.work_email, "job_title": form.job_title,
        "department": form.department, "starts_on": form.starts_on.isoformat(), "status": form.status,
        "base_pay_minor": amount_minor(form.base_pay), "user_id": member(tx, who, form.user_id),
    }


def mount(api, Auth):
    @api.get("/suite/hr/{section}", tags=["HR"])
    def hr_index(section: Literal["candidates", "employees", "attendance", "payroll"], auth: Auth, offset: Slice = 0):
        tx, who = auth
        hr = who.role in HR
        if section == "candidates":
            crm.require(hr)
            return rows(tx, who, "hr_candidates", order="created_at DESC, id", offset=offset)
        if section == "employees":
            return rows(tx, who, "hr_employees", where="1 = 1" if hr else "user_id = ?",
                        params=() if hr else (who.user_id,), order="full_name, id", offset=offset)
        conditions = "1 = 1"
        params = ()
        if not hr:
            conditions = """employee_id IN (SELECT e.id FROM hr_employees e
                WHERE e.organization_id = a.organization_id AND e.user_id = ?)"""
            if section == "payroll":
                conditions += " AND a.status IN ('Approved', 'Paid')"
            params = (who.user_id,)
        table = "hr_attendance" if section == "attendance" else "hr_payroll"
        order = "a.work_date DESC, a.id" if section == "attendance" else "a.period DESC, a.id"
        columns = """a.*, (SELECT e.full_name FROM hr_employees e
                     WHERE e.organization_id = a.organization_id AND e.id = a.employee_id) AS employee_name"""
        return rows(tx, who, table + " a", columns=columns, where=conditions, params=params, order=order, offset=offset)

    @api.post("/suite/hr/candidates", status_code=201, tags=["HR"])
    def create_candidate(form: Candidate, auth: Auth):
        tx, who = auth
        crm.require(who.role in HR)
        key = add(tx, who, "hr_candidates", **form.model_dump(), stage="Applied", created_at=timestamp())
        crm.activity(tx, who, "Candidate added")
        return get(tx, who, "hr_candidates", key)

    @api.patch("/suite/hr/candidates/{key}", tags=["HR"])
    def change_candidate(key: UUID, form: CandidateStage, auth: Auth):
        tx, who = auth
        crm.require(who.role in HR)
        candidate = get(tx, who, "hr_candidates", key, "Candidate")
        if candidate["stage"] == "Hired":
            raise HTTPException(409, "The hired candidate already has an employee record.")
        update(tx, who, "hr_candidates", key, stage=form.stage)
        crm.activity(tx, who, "Recruitment stage updated")
        return {"status": form.stage}

    @api.post("/suite/hr/candidates/{key}/hire", status_code=201, tags=["HR"])
    def hire_candidate(key: UUID, form: Hire, auth: Auth):
        tx, who = auth
        crm.require(who.role in HR)
        candidate = get(tx, who, "hr_candidates", key, "Candidate")
        if candidate["stage"] != "Offered":
            raise HTTPException(409, "Move the candidate to Offered before hiring.")
        employee = Employee(**form.model_dump(), full_name=candidate["full_name"], work_email=candidate["email"],
                            job_title=candidate["position"])
        employee_id = add(tx, who, "hr_employees", **employee_values(tx, who, employee),
                          currency=platform.organization(tx, who)["currency"])
        update(tx, who, "hr_candidates", key, stage="Hired", employee_id=employee_id)
        crm.activity(tx, who, "Candidate hired")
        return {"id": employee_id}

    @api.post("/suite/hr/employees", status_code=201, tags=["HR"])
    def create_employee(form: Employee, auth: Auth):
        tx, who = auth
        crm.require(who.role in HR)
        key = add(tx, who, "hr_employees", **employee_values(tx, who, form),
                  currency=platform.organization(tx, who)["currency"])
        crm.activity(tx, who, "Employee record created")
        return get(tx, who, "hr_employees", key)

    @api.put("/suite/hr/employees/{key}", tags=["HR"])
    def edit_employee(key: UUID, form: Employee, auth: Auth):
        tx, who = auth
        crm.require(who.role in HR)
        get(tx, who, "hr_employees", key, "Employee")
        update(tx, who, "hr_employees", key, **employee_values(tx, who, form))
        crm.activity(tx, who, "Employee record updated")
        return get(tx, who, "hr_employees", key)

    @api.post("/suite/hr/attendance", tags=["HR"])
    def punch(form: Punch, auth: Auth):
        tx, who = auth
        if form.employee_id and who.role in HR:
            employee = get(tx, who, "hr_employees", form.employee_id, "Employee")
        else:
            employee = crm.found(tx.one("SELECT * FROM hr_employees WHERE organization_id = ? AND user_id = ?",
                                        (who.organization_id, who.user_id)), "Linked employee")
        crm.require(employee["status"] == "Active", "The employee record must be active.")
        today = local_today(tx, who).isoformat()
        now = timestamp()
        if form.action == "Check in":
            earlier = tx.one("""SELECT id FROM hr_attendance WHERE organization_id = ? AND employee_id = ?
                                 AND (ended_at IS NULL OR work_date = ?)""",
                             (who.organization_id, employee["id"], today))
            if earlier:
                raise HTTPException(409, "This employee already has an open shift or an attendance entry today.")
            key = add(tx, who, "hr_attendance", employee_id=employee["id"], work_date=today, started_at=now)
        else:
            open_shift = tx.one("""SELECT id FROM hr_attendance WHERE organization_id = ? AND employee_id = ?
                                    AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1""",
                                (who.organization_id, employee["id"]))
            if not open_shift:
                raise HTTPException(409, "Check in before checking out.")
            key = open_shift["id"]
            update(tx, who, "hr_attendance", key, ended_at=now)
        crm.activity(tx, who, "Attendance recorded", f"{form.action} · {today}")
        return get(tx, who, "hr_attendance", key)

    @api.post("/suite/hr/payroll", status_code=201, tags=["HR"])
    def draft_payroll(form: Payroll, auth: Auth):
        tx, who = auth
        crm.require(who.role in HR)
        employee = get(tx, who, "hr_employees", form.employee_id, "Employee")
        crm.require(employee["status"] == "Active", "The employee record must be active.")
        base = employee["base_pay_minor"]
        additions, deductions = amount_minor(form.additions), amount_minor(form.deductions)
        total = base + additions - deductions
        if total < 0:
            raise HTTPException(422, "Deductions cannot exceed base pay and additions.")
        key = add(tx, who, "hr_payroll", employee_id=employee["id"], period=form.period,
                  currency=employee["currency"], base_minor=base, additions_minor=additions, deductions_minor=deductions,
                  net_minor=total, status="Draft", reference="", created_at=timestamp())
        crm.activity(tx, who, "Payroll draft created")
        return get(tx, who, "hr_payroll", key)

    @api.patch("/suite/hr/payroll/{key}", tags=["HR"])
    def payroll_status(key: UUID, form: PayrollStatus, auth: Auth):
        tx, who = auth
        crm.require(who.role in HR)
        line = get(tx, who, "hr_payroll", key, "Payroll entry")
        if (line["status"], form.status) not in {("Draft", "Approved"), ("Approved", "Paid")}:
            raise HTTPException(409, "Approve the draft before recording payment.")
        if form.status == "Paid" and not form.reference:
            raise HTTPException(422, "Enter the payment reference.")
        update(tx, who, "hr_payroll", key, status=form.status, reference=form.reference)
        employee = get(tx, who, "hr_employees", line["employee_id"])
        notice(tx, who, employee["user_id"], f"Payroll {form.status.lower()}", line["period"], "people?tab=payroll")
        crm.activity(tx, who, "Payroll status updated")
        return get(tx, who, "hr_payroll", key)
