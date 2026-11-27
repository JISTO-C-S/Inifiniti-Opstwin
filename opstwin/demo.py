"""Create an isolated sample workspace when demo mode is enabled."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import crm, models, platform
from .security import token
from .suite.demo import seed_departments


def seed_workspace(tx):
    owner = platform.create_user(tx, "Alex Morgan", f"demo-{crm.record_id()}@example.test", token())
    who = platform.create_workspace(tx, owner, "Infiniti Code Technologies", "Asia/Kolkata", "INR")
    team = {}
    for name, role in (("Meera Nair", "sales"), ("Arjun Menon", "sales"), ("Priya Sharma", "project_manager")):
        key = platform.create_user(tx, name, f"demo-{crm.record_id()}@example.test", token())
        tx.execute("INSERT INTO memberships VALUES (?, ?, ?, 1, ?)",
                   (who.organization_id, key, role, models.timestamp()))
        team[name] = key

    examples = [
        ("Cobalt Studio", "Design system rollout", "New", 240000),
        ("Fable Labs", "Sales portal discovery", "Contacted", 185000),
        ("Northlight Co.", "Operations reporting", "Lost", 125000),
        ("Marigold Retail", "Store inventory integration", "New", 170000),
        ("Vertex Systems", "Client portal revamp", "Contacted", 260000),
        ("Helio Works", "Analytics implementation", "Won", 310000),
        ("Kindred Studio", "Booking workflow", "New", 115000),
        ("Oakline Digital", "Platform integration", "Contacted", 240000),
        ("Cove Services", "Operational dashboard", "New", 135000),
        ("Silver Fern", "Customer intake app", "New", 92000),
        ("Newstead Foods", "Site workflow upgrade", "Contacted", 195000),
        ("Beacon Hospitality", "Guest feedback portal", "Won", 220000),
        ("Aster Cloud", "Usage reporting", "Lost", 120000),
        ("Trellis Media", "Campaign reporting portal", "New", 140000),
        ("Parlor Group", "Scheduling audit", "Contacted", 98000),
        ("Arbor Tech", "Employee self-service", "New", 215000),
        ("Ridge Consulting", "Proposal system", "Won", 175000),
        ("Kite Commerce", "Renewal pipeline", "New", 135000),
        ("Woven Coffee", "Supplier onboarding", "Lost", 112000),
        ("Maple & Co.", "Operations dashboard", "New", 180000),
        ("Solstice Digital", "Data migration project", "Won", 420000),
        ("Horizon Labs", "CRM integration", "Contacted", 250000),
        ("Bloom Retail", "E-commerce platform", "New", 320000),
        ("Terra Ventures", "Website modernization", "Contacted", 180000),
    ]
    result = {}
    for index, (company, title, stage, amount) in enumerate(examples):
        customer = models.CustomerInput(
            name=company, status="Active" if stage == "Won" else "Prospect", contact=("Nina Patel", "James Lee", "Neha Rao")[index % 3],
            email=f"hello@company-{index + 1}.example.test", industry=("Services", "Technology", "Consulting")[index % 3],
        )
        lead = crm.create_lead(tx, who, models.LeadInput(
            title=title, customer=customer, stage=stage, amount=amount,
            source=("Referral", "Website", "Inbound email")[index % 3],
            assigned_to=None if company == "Cobalt Studio" else (team["Meera Nair"], team["Arjun Menon"], owner)[index % 3],
        ), "INR")
        result[company] = lead
        if company == "Helio Works":
            project, _ = crm.convert(tx, who, lead["id"], models.ProjectInput(
                description="Implement reporting across the client’s delivery operations.",
                manager_id=team["Priya Sharma"],
            ))
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    for company, title, kind, hours in (
        ("Horizon Labs", "Review integration proposal", "Call", -4),
        ("Terra Ventures", "Send discovery recap", "Email", 2),
        ("Bloom Retail", "E-commerce requirements call", "Meeting", 24),
        ("Oakline Digital", "Confirm project scope", "Task", 50),
    ):
        lead = result[company]
        crm.add_followup(tx, who, models.FollowupInput(title=title, kind=kind, due_at=now + timedelta(hours=hours)),
                         lead["customer_id"], lead["id"])
    seed_departments(tx, who, team, project["id"], result, now)
    return who
