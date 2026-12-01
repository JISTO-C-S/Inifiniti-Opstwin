"""Suppliers, warehouses, procurement and a stock movement ledger."""
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import field_validator

from .. import crm, platform
from ..models import Form, Name, Notes, Short, amount_minor, normalize_email, timestamp
from .shared import ADMIN, INVENTORY, Money, PositiveUnits, Slice, add, get, notice, rows, update
from .workflow import dispatch


class Supplier(Form):
    name: Name
    email: str = ""
    phone: Short = ""

    @field_validator("email")
    @classmethod
    def check_email(cls, value):
        return normalize_email(value) if value.strip() else ""


class Warehouse(Form):
    name: Name
    location: Name


class Item(Form):
    name: Name
    sku: Name
    unit: Name
    reorder_level: Slice = 0


class Purchase(Form):
    supplier_id: UUID
    warehouse_id: UUID
    item_id: UUID
    units: PositiveUnits
    unit_cost: Money
    notes: Notes = ""


class PurchaseAction(Form):
    action: Literal["Submit", "Approve", "Reject", "Receive"]


class StockMovement(Form):
    item_id: UUID
    warehouse_id: UUID
    destination_id: UUID | None = None
    units: PositiveUnits
    action: Literal["Receive stock", "Issue stock", "Transfer"]
    reason: Name


def balance(tx, who, item_id, warehouse_id):
    return tx.scalar("""SELECT COALESCE(SUM(units), 0) AS units FROM inv_movements
                        WHERE organization_id = ? AND item_id = ? AND warehouse_id = ?""",
                     (who.organization_id, item_id, warehouse_id))


def post_stock(tx, who, warehouse, item, units, reason, purchase_id=None):
    return add(tx, who, "inv_movements", warehouse_id=warehouse, item_id=item, units=units,
               reason=reason, purchase_id=purchase_id, actor_id=who.user_id, created_at=timestamp())


def mount(api, Auth):
    @api.get("/suite/inventory/{section}", tags=["Inventory"])
    def inventory_index(section: Literal["suppliers", "warehouses", "items", "purchases", "movements", "stock"],
                        auth: Auth, offset: Slice = 0):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        if section == "stock":
            columns = """i.id AS item_id, i.sku, i.name AS item_name, i.unit, i.reorder_level,
                         w.id AS warehouse_id, w.name AS warehouse_name,
                         COALESCE((SELECT SUM(m.units) FROM inv_movements m WHERE m.organization_id = i.organization_id
                                  AND m.item_id = i.id AND m.warehouse_id = w.id), 0) AS balance"""
            return crm.page(tx, columns,
                            "FROM inv_items i JOIN inv_warehouses w ON w.organization_id = i.organization_id",
                            "i.organization_id = ?", (who.organization_id,), "i.name, w.name, i.id, w.id", 60, offset)
        ordering = "created_at DESC, id" if section in {"purchases", "movements"} else "name, id"
        return rows(tx, who, "inv_" + section, order=ordering, offset=offset)

    @api.post("/suite/inventory/suppliers", status_code=201, tags=["Inventory"])
    def create_supplier(form: Supplier, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        key = add(tx, who, "inv_suppliers", **form.model_dump())
        crm.activity(tx, who, "Supplier added", form.name)
        return get(tx, who, "inv_suppliers", key)

    @api.post("/suite/inventory/warehouses", status_code=201, tags=["Inventory"])
    def create_warehouse(form: Warehouse, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        key = add(tx, who, "inv_warehouses", **form.model_dump())
        crm.activity(tx, who, "Warehouse added", form.name)
        return get(tx, who, "inv_warehouses", key)

    @api.post("/suite/inventory/items", status_code=201, tags=["Inventory"])
    def create_item(form: Item, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        key = add(tx, who, "inv_items", **form.model_dump())
        crm.activity(tx, who, "Stock item added", form.sku)
        return get(tx, who, "inv_items", key)

    @api.put("/suite/inventory/suppliers/{key}", tags=["Inventory"])
    def edit_supplier(key: UUID, form: Supplier, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        get(tx, who, "inv_suppliers", key, "Supplier")
        update(tx, who, "inv_suppliers", key, **form.model_dump())
        crm.activity(tx, who, "Supplier updated", form.name)
        return get(tx, who, "inv_suppliers", key)

    @api.put("/suite/inventory/warehouses/{key}", tags=["Inventory"])
    def edit_warehouse(key: UUID, form: Warehouse, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        get(tx, who, "inv_warehouses", key, "Warehouse")
        update(tx, who, "inv_warehouses", key, **form.model_dump())
        crm.activity(tx, who, "Warehouse updated", form.name)
        return get(tx, who, "inv_warehouses", key)

    @api.put("/suite/inventory/items/{key}", tags=["Inventory"])
    def edit_item(key: UUID, form: Item, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        get(tx, who, "inv_items", key, "Stock item")
        update(tx, who, "inv_items", key, **form.model_dump())
        crm.activity(tx, who, "Stock item updated", form.sku)
        return get(tx, who, "inv_items", key)

    @api.post("/suite/inventory/purchases", status_code=201, tags=["Inventory"])
    def create_purchase(form: Purchase, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        supplier = get(tx, who, "inv_suppliers", form.supplier_id, "Supplier")
        warehouse = get(tx, who, "inv_warehouses", form.warehouse_id, "Warehouse")
        item = get(tx, who, "inv_items", form.item_id, "Stock item")
        key = add(tx, who, "inv_purchases", supplier_id=supplier["id"], warehouse_id=warehouse["id"], item_id=item["id"],
                  units=form.units, unit_cost_minor=amount_minor(form.unit_cost), currency=platform.organization(tx, who)["currency"],
                  status="Draft", requester_id=who.user_id, notes=form.notes, created_at=timestamp())
        crm.activity(tx, who, "Purchase draft created", item["sku"])
        return get(tx, who, "inv_purchases", key)

    @api.post("/suite/inventory/purchases/{key}/transition", tags=["Inventory"])
    def purchase_transition(key: UUID, form: PurchaseAction, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        purchase = get(tx, who, "inv_purchases", key, "Purchase order")
        status = purchase["status"]
        transition = {"Submit": ("Draft", "Submitted"), "Approve": ("Submitted", "Approved"),
                      "Reject": ("Submitted", "Rejected"), "Receive": ("Approved", "Received")}[form.action]
        if form.action == "Receive" and status == "Received":
            return purchase
        if status != transition[0]:
            raise HTTPException(409, f"This purchase is {status.lower()}.")
        values = {"status": transition[1]}
        if form.action == "Submit":
            reviewer = dispatch(tx, who, "Purchase submitted", purchase["id"],
                                "Purchase order needs review", "inventory?tab=purchases")
            if reviewer:
                values["reviewer_id"] = reviewer
        elif form.action in {"Approve", "Reject"}:
            reviewer = purchase["reviewer_id"]
            can_review = reviewer == who.user_id or who.role in ADMIN
            crm.require(can_review, "This decision needs the assigned reviewer or a workspace administrator.")
            notice(tx, who, purchase["requester_id"], f"Purchase {transition[1].lower()}",
                   "Open the purchase register to see the updated status.", "inventory?tab=purchases")
        else:
            post_stock(tx, who, purchase["warehouse_id"], purchase["item_id"], purchase["units"],
                       "Purchase receipt", purchase["id"])
        update(tx, who, "inv_purchases", key, **values)
        crm.activity(tx, who, "Purchase status updated", transition[1])
        return get(tx, who, "inv_purchases", key)

    @api.post("/suite/inventory/movements", status_code=201, tags=["Inventory"])
    def move_stock(form: StockMovement, auth: Auth):
        tx, who = auth
        crm.require(who.role in INVENTORY)
        source = get(tx, who, "inv_warehouses", form.warehouse_id, "Warehouse")
        product = get(tx, who, "inv_items", form.item_id, "Stock item")
        item, warehouse = product["id"], source["id"]
        if form.action != "Receive stock" and balance(tx, who, item, warehouse) < form.units:
            raise HTTPException(409, "The selected warehouse has insufficient stock.")
        if form.action == "Transfer":
            destination = get(tx, who, "inv_warehouses", form.destination_id, "Destination warehouse")
            if destination["id"] == warehouse:
                raise HTTPException(422, "Choose a different destination warehouse.")
            post_stock(tx, who, destination["id"], item, form.units, "Transfer in: " + form.reason)
        reason = form.action + ": " + form.reason
        movement = post_stock(tx, who, warehouse, item, form.units if form.action == "Receive stock" else -form.units, reason)
        crm.activity(tx, who, "Stock movement recorded", product["sku"])
        return get(tx, who, "inv_movements", movement)
