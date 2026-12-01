"""Operator-triggered delivery through one configured, idempotent gateway."""
import json
import os
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from fastapi import HTTPException


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def configured(workspace_id):
    return bool(os.getenv("OPSTWIN_GROWTH_CONNECTOR_URL") and os.getenv("OPSTWIN_GROWTH_CONNECTOR_TOKEN") and
                os.getenv("OPSTWIN_GROWTH_CONNECTOR_WORKSPACE_ID") == workspace_id)


def deliver(action, operation_id, payload, *, workspace_id):
    if not configured(workspace_id):
        raise HTTPException(503, "Configure the approved growth connector first.")
    endpoint = os.environ["OPSTWIN_GROWTH_CONNECTOR_URL"]
    token = os.environ["OPSTWIN_GROWTH_CONNECTOR_TOKEN"]
    try:
        address = urlsplit(endpoint)
        if address.scheme != "https" or not address.hostname or address.username or address.password or address.fragment:
            raise ValueError()
        request = Request(endpoint, method="POST", headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + token,
            "Idempotency-Key": operation_id,
        }, data=json.dumps({"action": action, "operation_id": operation_id, "workspace_id": workspace_id, "payload": payload}).encode())
        with build_opener(NoRedirect()).open(request, timeout=5) as response:
            data = response.read(4097)
        if len(data) > 4096:
            raise ValueError()
        receipt = json.loads(data)
        reference = receipt["reference"]
        if (receipt["operation_id"] != operation_id or receipt["status"] != "Delivered" or
                not isinstance(reference, str) or not reference.strip() or len(reference) > 160):
            raise ValueError()
        return reference.strip()
    except (ValueError, TypeError, KeyError, URLError, OSError):
        raise HTTPException(502, "The gateway did not confirm delivery. Check the gateway before retrying the same operation.") from None
