"""Sales orders connected to the existing CRM pipeline."""
from typing import Literal
from uuid import UUID

from fastapi import HTTPException

from .. import crm
from ..models import Form, Name, Notes, timestamp
from .shared import Slice, add, get, update
from .workflow import dispatch


class Order(Form):
    lead_id: UUID
    order_number: Name
    notes: Notes = ""


class OrderStatus(Form):
    status: Literal["Confirmed", "Fulfilled", "Cancelled"]


ORDER_FROM = """FROM sales_orders o JOIN leads l ON l.organization_id = o.organization_id AND l.id = o.lead_id
    JOIN customers c ON c.organization_id = o.organization_id AND c.id = o.customer_id
    LEFT JOIN projects p ON p.organization_id = o.organization_id AND p.lead_id = o.lead_id"""


def mount(api, Auth):
    @api.get("/suite/sales/orders", tags=["Sales orders"])
    def orders(auth: Auth, offset: Slice = 0):
        tx, who = auth
        crm.require(who.can("crm.write"))
        scope, params = crm.lead_scope(who)
        return crm.page(tx, "o.*, l.title AS lead_title, c.name AS customer_name, p.id AS project_id",
                        ORDER_FROM, f"o.organization_id = ? AND {scope}", (who.organization_id, *params),
                        "o.created_at DESC, o.id", 60, offset)

    @api.get("/suite/sales/order-leads", tags=["Sales orders"])
    def eligible_leads(auth: Auth, q: str = "", offset: Slice = 0):
        tx, who = auth
        crm.require(who.can("crm.write"))
        scope, args = crm.lead_scope(who)
        match = crm.escaped_search(q[:160])
        conditions = f"""l.organization_id = ? AND l.archived_at IS NULL AND c.archived_at IS NULL
            AND {scope} AND l.stage = 'Won'
            AND NOT EXISTS (SELECT 1 FROM sales_orders o WHERE o.organization_id = l.organization_id AND o.lead_id = l.id)
            AND (LOWER(l.title) LIKE ? ESCAPE '!' OR LOWER(c.name) LIKE ? ESCAPE '!')"""
        return crm.page(tx, "l.id, l.title, c.name AS customer_name", crm.LEAD_FROM, conditions,
                        (who.organization_id, *args, match, match), "l.title, l.id", 100, offset)


    @api.post("/suite/sales/orders", status_code=201, tags=["Sales orders"])
    def create_order(form: Order, auth: Auth):
        tx, who = auth
        crm.require(who.can("crm.write"))
        lead = crm.lead(tx, who, form.lead_id)
        if lead["stage"] != "Won":
            raise HTTPException(409, "Mark this lead as Won before creating its order.")
        key = add(tx, who, "sales_orders", lead_id=lead["id"], customer_id=lead["customer_id"],
                  order_number=form.order_number, notes=form.notes, total_minor=lead["amount_minor"],
                  currency=lead["currency"], status="Draft", created_at=timestamp())
        crm.activity(tx, who, "Sales order drafted", form.order_number, lead["customer_id"], lead["id"])
        return get(tx, who, "sales_orders", key)

    @api.patch("/suite/sales/orders/{key}", tags=["Sales orders"])
    def order_status(key: UUID, form: OrderStatus, auth: Auth):
        tx, who = auth
        crm.require(who.can("crm.write"))
        scope, args = crm.lead_scope(who)
        order = crm.found(tx.one(
            f"SELECT o.*, p.id AS project_id, l.stage AS lead_stage {ORDER_FROM} WHERE o.organization_id = ? AND o.id = ? AND {scope}",
            (who.organization_id, str(key), *args)), "Order")
        states = {"Draft": {"Confirmed", "Cancelled"}, "Confirmed": {"Fulfilled", "Cancelled"}}
        if form.status not in states.get(order["status"], set()):
            raise HTTPException(409, f"This order is {order['status'].lower()}.")
        changes = {"status": form.status}
        if form.status == "Confirmed":
            if order["lead_stage"] != "Won":
                raise HTTPException(409, "The linked lead must be Won to confirm this order.")
            changes["confirmed_at"] = timestamp()
            dispatch(tx, who, "Sales order confirmed", order["id"], order["order_number"], "sales-orders",
                     project_id=order["project_id"])
        update(tx, who, "sales_orders", key, **changes)
        crm.activity(tx, who, f"Sales order {form.status.lower()}", order["order_number"],
                     order["customer_id"], order["lead_id"])
        return get(tx, who, "sales_orders", key)
