"""Private workspace documents with immutable file versions and review decisions."""
import base64
import binascii
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException, Response
from pydantic import StringConstraints

from .. import crm
from ..models import Form, Name, Notes, timestamp
from .shared import Slice, add, get, member, notice, rows, update
from .workflow import dispatch

FILE_LIMIT = 2 * 1024 * 1024
JSON_LIMIT = 2_850_000
ACCESS = """(d.owner_id = ? OR EXISTS (
    SELECT 1 FROM document_shares s WHERE s.organization_id = d.organization_id AND s.document_id = d.id AND s.user_id = ?
) OR EXISTS (
    SELECT 1 FROM document_versions v WHERE v.organization_id = d.organization_id AND v.document_id = d.id AND v.reviewer_id = ?
))"""


class Upload(Form):
    document_id: UUID | None = None
    title: Name
    filename: Name
    content_base64: Annotated[str, StringConstraints(min_length=4, max_length=2_796_204)]


class Share(Form):
    user_id: UUID


class ReviewRequest(Form):
    reviewer_id: UUID | None = None


class Decision(Form):
    decision: Literal["Approved", "Rejected"]
    reason: Notes


def document(tx, who, key):
    return crm.found(tx.one(
        f"SELECT d.* FROM workspace_documents d WHERE d.organization_id = ? AND d.id = ? AND {ACCESS}",
        (who.organization_id, str(key), who.user_id, who.user_id, who.user_id)), "Document")


def version(tx, who, key, number):
    item = document(tx, who, key)
    current = tx.one("""SELECT * FROM document_versions WHERE organization_id = ? AND document_id = ? AND version = ?""",
                     (who.organization_id, item["id"], number))
    return item, crm.found(current, "Version")


def owned(who, item):
    crm.require(item["owner_id"] == who.user_id, "Only the document owner can make this change.")


def may_read_version(tx, who, item, version_row):
    if who.user_id in {item["owner_id"], version_row["reviewer_id"]}:
        return True
    return tx.one("SELECT user_id FROM document_shares WHERE organization_id = ? AND document_id = ? AND user_id = ?",
                  (who.organization_id, item["id"], who.user_id)) is not None


def mount(api, Auth):
    @api.get("/suite/documents", tags=["Documents"])
    def document_index(auth: Auth, offset: Slice = 0):
        tx, who = auth
        return rows(tx, who, "workspace_documents d", columns="d.*", where=ACCESS,
                    params=(who.user_id, who.user_id, who.user_id), order="d.created_at DESC, d.id", offset=offset)

    @api.post("/suite/documents/content", status_code=201, tags=["Documents"])
    def upload(form: Upload, auth: Auth):
        tx, who = auth
        filename = form.filename
        if filename in {".", ".."} or "/" in filename or "\\" in filename or any(ord(c) < 32 for c in filename):
            raise HTTPException(422, "Use a plain filename.")
        try:
            data = base64.b64decode(form.content_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(422, "The uploaded content could not be decoded.") from None
        if not data or len(data) > FILE_LIMIT:
            raise HTTPException(413, "Select a file between 1 byte and 2 MiB.")
        if form.document_id:
            item = document(tx, who, form.document_id)
            owned(who, item)
            key = item["id"]
            number = tx.scalar("""SELECT COALESCE(MAX(version), 0) + 1 AS next_version FROM document_versions
                                WHERE organization_id = ? AND document_id = ?""", (who.organization_id, key))
        else:
            key = add(tx, who, "workspace_documents", title=form.title, owner_id=who.user_id, created_at=timestamp())
            number = 1
        add(tx, who, "document_versions", document_id=key, version=number, filename=filename,
            content_base64=form.content_base64, size_bytes=len(data), uploader_id=who.user_id,
            created_at=timestamp(), status="Draft", decision_reason="")
        crm.activity(tx, who, "Document version uploaded")
        return {"id": key, "version": number}

    @api.get("/suite/documents/{key}/versions", tags=["Documents"])
    def versions(key: UUID, auth: Auth, offset: Slice = 0):
        tx, who = auth
        item = document(tx, who, key)
        share = tx.one("SELECT user_id FROM document_shares WHERE organization_id = ? AND document_id = ? AND user_id = ?",
                       (who.organization_id, item["id"], who.user_id))
        full_access = item["owner_id"] == who.user_id or bool(share)
        conditions = "document_id = ?" if full_access else "document_id = ? AND reviewer_id = ?"
        params = (item["id"],) if full_access else (item["id"], who.user_id)
        records = rows(tx, who, "document_versions",
                       columns="version, filename, size_bytes, uploader_id, created_at, status, reviewer_id, decision_reason",
                       where=conditions, params=params, order="version DESC", offset=offset)
        shares = []
        if item["owner_id"] == who.user_id:
            shares = tx.all("""SELECT u.id, u.name FROM document_shares s JOIN users u ON u.id = s.user_id
                             WHERE s.organization_id = ? AND s.document_id = ? ORDER BY u.name, u.id LIMIT 100""",
                            (who.organization_id, item["id"]))
        return {**records, "document": item, "shares": shares}

    @api.get("/suite/documents/{key}/versions/{number}/download", tags=["Documents"])
    def download(key: UUID, number: int, auth: Auth):
        tx, who = auth
        item, current = version(tx, who, key, number)
        if not may_read_version(tx, who, item, current):
            raise HTTPException(404, "Version not found in this workspace.")
        data = base64.b64decode(current["content_base64"], validate=True)
        filename = quote(current["filename"], safe="")
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"})

    @api.post("/suite/documents/{key}/shares", tags=["Documents"])
    def share(key: UUID, form: Share, auth: Auth):
        tx, who = auth
        item = document(tx, who, key)
        owned(who, item)
        recipient = member(tx, who, form.user_id)
        crm.require(recipient != who.user_id, "You already own the document.")
        existing = tx.one("SELECT user_id FROM document_shares WHERE organization_id = ? AND document_id = ? AND user_id = ?",
                          (who.organization_id, item["id"], recipient))
        if not existing:
            tx.execute("INSERT INTO document_shares (organization_id, document_id, user_id) VALUES (?, ?, ?)",
                       (who.organization_id, item["id"], recipient))
            crm.activity(tx, who, "Document shared", str(key))
            notice(tx, who, recipient, "Document shared", item["title"], f"documents?document={key}")
        return {"status": "shared"}

    @api.delete("/suite/documents/{key}/shares/{recipient}", status_code=204, tags=["Documents"])
    def revoke_share(key: UUID, recipient: UUID, auth: Auth):
        tx, who = auth
        item = document(tx, who, key)
        owned(who, item)
        result = tx.execute("DELETE FROM document_shares WHERE organization_id = ? AND document_id = ? AND user_id = ?",
                   (who.organization_id, item["id"], str(recipient)))
        if result.rowcount:
            crm.activity(tx, who, "Document share revoked", str(key))

    @api.post("/suite/documents/{key}/versions/{number}/submit", tags=["Documents"])
    def submit(key: UUID, number: int, form: ReviewRequest, auth: Auth):
        tx, who = auth
        item, current = version(tx, who, key, number)
        owned(who, item)
        if current["status"] != "Draft":
            raise HTTPException(409, "Only draft versions can be submitted.")
        explicit = member(tx, who, form.reviewer_id)
        reviewer = dispatch(tx, who, "Document submitted", current["id"], item["title"],
                            f"documents?document={key}") or explicit
        crm.require(reviewer and reviewer != who.user_id, "Select a different member as reviewer, or configure an approval rule.")
        update(tx, who, "document_versions", current["id"], reviewer_id=reviewer, status="In review")
        if reviewer == explicit:
            notice(tx, who, reviewer, "Document review requested", item["title"], f"documents?document={key}")
        crm.activity(tx, who, "Document submitted for review", str(key))
        return {"status": "In review"}

    @api.post("/suite/documents/{key}/versions/{number}/decision", tags=["Documents"])
    def decision(key: UUID, number: int, form: Decision, auth: Auth):
        tx, who = auth
        item, current = version(tx, who, key, number)
        crm.require(current["reviewer_id"] == who.user_id and current["uploader_id"] != who.user_id)
        if current["status"] != "In review":
            raise HTTPException(409, "This version is no longer awaiting review.")
        if not form.reason:
            raise HTTPException(422, "Enter a decision reason.")
        update(tx, who, "document_versions", current["id"], status=form.decision, decision_reason=form.reason)
        notice(tx, who, item["owner_id"], f"Document {form.decision.lower()}", item["title"], f"documents?document={key}")
        crm.activity(tx, who, "Document reviewed", form.decision)
        return {"status": form.decision}
