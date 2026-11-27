"""Sample records for the isolated demo workspace."""
from datetime import timedelta

from ..models import timestamp
from .insights import boundary
from .inventory import post_stock
from .shared import add, update


def seed_departments(tx, who, team, project_id, leads, now):
    meera = team["Meera Nair"]
    email = tx.scalar("SELECT email FROM users WHERE id = ?", (meera,))
    employee = add(tx, who, "hr_employees", full_name="Meera Nair", work_email=email, job_title="Sales executive",
                   department="Sales", starts_on=(now.date() - timedelta(days=45)).isoformat(), status="Active",
                   base_pay_minor=4_200_000, currency="INR", user_id=meera)
    add(tx, who, "hr_candidates", full_name="Sam Thomas", email="sam@example.test", position="Customer success lead",
        notes="Confirm availability for the second interview.", stage="Interview", created_at=timestamp())
    add(tx, who, "hr_payroll", employee_id=employee, period=boundary(now, -1, now.tzinfo).strftime("%Y-%m"),
        currency="INR", base_minor=4_200_000, additions_minor=300_000, deductions_minor=0, net_minor=4_500_000,
        status="Approved", reference="", created_at=timestamp())

    update(tx, who, "projects", project_id, deadline=(now.date() + timedelta(days=25)).isoformat())
    milestone = add(tx, who, "project_milestones", project_id=project_id, title="Pilot report approved",
                    due_on=(now.date() + timedelta(days=7)).isoformat(), status="Open")
    add(tx, who, "project_tasks", project_id=project_id, milestone_id=milestone, title="Validate dashboard figures",
        notes="Reconcile the client’s two reporting sources.", due_on=(now.date() - timedelta(days=2)).isoformat(),
        assignee_id=team["Priya Sharma"], status="In progress", created_at=timestamp())
    add(tx, who, "project_resources", project_id=project_id, user_id=team["Priya Sharma"],
        responsibility="Pilot delivery", planned_hours=16)

    add(tx, who, "inv_suppliers", name="Westline Supplies", email="orders@westline.example.test", phone="")
    warehouse = add(tx, who, "inv_warehouses", name="Kochi office", location="Main stock room")
    item = add(tx, who, "inv_items", name="USB-C hub", sku="IT-USB-HUB", unit="pcs", reorder_level=8)
    post_stock(tx, who, warehouse, item, 5, "Opening balance")

    for number, company in enumerate(("Helio Works", "Ridge Consulting", "Solstice Digital"), start=1):
        lead = leads[company]
        day = boundary(now, -number, now.tzinfo) + timedelta(days=5)
        add(tx, who, "sales_orders", lead_id=lead["id"], customer_id=lead["customer_id"],
            order_number=f"SO-DEMO-00{number}", notes="", total_minor=lead["amount_minor"], currency="INR",
            status="Fulfilled", created_at=timestamp(day), confirmed_at=timestamp(day))
    channel = add(tx, who, "team_channels", name="General", description="Team updates and announcements")
    add(tx, who, "team_messages", channel_id=channel, user_id=who.user_id,
        body="The pilot workspace is ready for your first project review.", created_at=timestamp())
    asset = add(tx, who, "it_assets", asset_tag="DEMO-014", name="Conference room display", category="Display",
                serial_number="", status="Available")
    add(tx, who, "it_tickets", title="Review display setup", details="Verify casting before the pilot meeting.",
        asset_id=asset, requester_id=who.user_id, priority="Normal", status="Open",
        created_at=timestamp(), updated_at=timestamp())
