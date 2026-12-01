"""Combine the workspace and Finance audit trails in chronological order."""
from heapq import merge
from itertools import islice

from fastapi import HTTPException

from . import crm


def _pages(first, fetch):
    page = first
    while page["items"]:
        yield from page["items"]
        next_offset = page["offset"] + len(page["items"])
        if next_offset >= page["total"]:
            return
        page = fetch(page["limit"], next_offset)


def workspace_activity(tx, who, finance, limit, offset):
    def core_page(size, start):
        return crm.page(tx, "a.id, a.action, a.detail, a.created_at, u.name AS actor_name",
                        "FROM activity a JOIN users u ON u.id = a.actor_id",
                        "a.organization_id = ?", (who.organization_id,),
                        "a.created_at DESC, a.id DESC", size, start)

    if finance:
        try:
            remote = lambda size, start: finance.audit_page(who, size, start)
            finance_first = remote(limit, 0)
            if finance_first["total"]:
                core_first = core_page(limit, 0)
                total = core_first["total"] + finance_first["total"]
                if offset >= total:
                    items = []
                elif not core_first["total"]:
                    items = remote(limit, offset)["items"] if offset else finance_first["items"]
                else:
                    combined = merge(_pages(core_first, core_page), _pages(finance_first, remote),
                                     key=lambda row: (row["created_at"], row["id"]), reverse=True)
                    items = list(islice(combined, offset, offset + limit))
                return {"total": total, "limit": limit, "offset": offset, "items": items}
        except HTTPException:
            return {**core_page(limit, offset), "finance_unavailable": True}
    return core_page(limit, offset)
