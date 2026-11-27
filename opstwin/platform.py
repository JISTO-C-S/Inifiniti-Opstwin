"""Workspace registration, memberships, invitations and session lifecycle."""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from .crm import activity, escaped_search, found, record_id, require
from .models import timestamp
from .security import ASSIGNABLE_ROLES, PERMISSIONS, PROJECT_ROLES, SALES_ROLES, Identity
from .security import hash_password, token, token_hash, verify_password

SESSION_HOURS = 12
COOKIE = "opstwin_session"


def create_user(tx, name, email, password):
    key = record_id()
    tx.execute(
        "INSERT INTO users (id, name, email, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
        (key, name, email, hash_password(password), timestamp()),
    )
    return key


def credentials(tx, email, password):
    user = tx.one("SELECT id, password_hash FROM users WHERE email = ?", (email,))
    if not verify_password(password, user["password_hash"] if user else None):
        raise HTTPException(401, "Email or password is incorrect.")
    return user["id"]


def create_workspace(tx, user_id, name, zone, currency):
    key, now = record_id(), timestamp()
    tx.execute("INSERT INTO organizations VALUES (?, ?, ?, ?, ?)", (key, name, zone, currency, now))
    tx.execute("INSERT INTO memberships VALUES (?, ?, 'owner', 1, ?)", (key, user_id, now))
    tx.tenant(key)
    owner = Identity(user_id, key, "owner")
    activity(tx, owner, "Workspace created", name)
    return owner


def memberships(tx, user_id):
    return tx.all(
        """SELECT o.id, o.name, m.role FROM memberships m JOIN organizations o ON o.id = m.organization_id
           WHERE m.user_id = ? AND m.active = 1 ORDER BY m.created_at DESC, o.id""", (user_id,),
    )


def read_session(tx, value):
    if not value or len(value) != 43:
        raise HTTPException(401, "Sign in to continue.")
    row = tx.one(
        """SELECT s.user_id, s.organization_id, m.role FROM sessions s
           JOIN memberships m ON m.organization_id = s.organization_id AND m.user_id = s.user_id
           WHERE s.token_hash = ? AND s.expires_at > ? AND m.active = 1""",
        (token_hash(value), timestamp()),
    )
    if row is None:
        raise HTTPException(401, "Your session has ended. Sign in to continue.")
    return Identity(**row)


def close_session(tx, value):
    if value and len(value) == 43:
        tx.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(value),))


def new_session(tx, who):
    value = token()
    now = datetime.now(timezone.utc)
    tx.execute("DELETE FROM sessions WHERE user_id = ? AND expires_at <= ?", (who.user_id, timestamp(now)))
    tx.execute(
        "INSERT INTO sessions VALUES (?, ?, ?, ?)",
        (token_hash(value), who.user_id, who.organization_id, timestamp(now + timedelta(hours=SESSION_HOURS))),
    )
    return value


def organization(tx, who):
    return tx.one("SELECT id, name, timezone, currency, created_at FROM organizations WHERE id = ?",
                  (who.organization_id,))


def profile(tx, who):
    user = tx.one("SELECT id, name, email FROM users WHERE id = ?", (who.user_id,))
    return {"user": user, "workspace": organization(tx, who), "role": who.role,
            "permissions": sorted(PERMISSIONS[who.role]), "workspaces": memberships(tx, who.user_id)}


def role_options(who):
    return sorted(ASSIGNABLE_ROLES.get(who.role, ()))


def issue_invite(tx, who, form):
    require(form.role in role_options(who), "You cannot invite this role.")
    existing = tx.one(
        """SELECT m.role, m.active FROM memberships m JOIN users u ON u.id = m.user_id
           WHERE m.organization_id = ? AND u.email = ?""",
        (who.organization_id, form.email),
    )
    if existing:
        raise HTTPException(409, "This person is already on the team. Use Team members to manage access.")
    now = datetime.now(timezone.utc)
    key, value = record_id(), token()
    due = timestamp(now + timedelta(days=7))
    tx.execute(
        """UPDATE invitations SET revoked_at = ? WHERE organization_id = ? AND email = ?
           AND accepted_at IS NULL AND revoked_at IS NULL""",
        (timestamp(now), who.organization_id, form.email),
    )
    tx.execute(
        """INSERT INTO invitations (id, organization_id, email, role, token_hash, invited_by, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (key, who.organization_id, form.email, form.role, token_hash(value), who.user_id, timestamp(now), due),
    )
    activity(tx, who, "Invitation created", f"{form.email} · {form.role.replace('_', ' ')}")
    return {"id": key, "email": form.email, "role": form.role, "expires_at": due,
            "join_path": f"/#invite={value}"}


def invite_by_token(tx, value):
    invite = tx.one(
        """SELECT i.id, i.organization_id, o.name AS organization, i.email, i.role FROM invitations i
           JOIN organizations o ON o.id = i.organization_id WHERE i.token_hash = ? AND i.expires_at > ?
           AND i.accepted_at IS NULL AND i.revoked_at IS NULL""",
        (token_hash(value), timestamp()),
    )
    if invite is None:
        raise HTTPException(404, "This invitation is invalid, expired, or already used.")
    return invite


def accept_invite(tx, form):
    invite = invite_by_token(tx, form.token)
    tx.tenant(invite["organization_id"], lock=True)
    invite = invite_by_token(tx, form.token)
    user = tx.one("SELECT id FROM users WHERE email = ?", (invite["email"],))
    if user:
        user_id = credentials(tx, invite["email"], form.password)
    else:
        if not form.name or len(form.password) < 12:
            raise HTTPException(422, "Enter your name and a password with at least 12 characters.")
        user_id = create_user(tx, form.name, invite["email"], form.password)
    who = Identity(user_id, invite["organization_id"], invite["role"])
    if tx.one("SELECT user_id FROM memberships WHERE organization_id = ? AND user_id = ?",
              (who.organization_id, who.user_id)):
        raise HTTPException(409, "You already have a membership in this workspace.")
    now = timestamp()
    tx.execute("INSERT INTO memberships VALUES (?, ?, ?, 1, ?)",
               (who.organization_id, who.user_id, who.role, now))
    tx.execute("UPDATE invitations SET accepted_at = ? WHERE id = ? AND organization_id = ?",
               (now, invite["id"], who.organization_id))
    activity(tx, who, "Invitation accepted", invite["email"])
    return who


def revoke_invite(tx, who, invite_id):
    invite = found(tx.one("SELECT role FROM invitations WHERE organization_id = ? AND id = ?",
                          (who.organization_id, str(invite_id))), "Invitation")
    require(invite["role"] in role_options(who), "You cannot revoke an invitation for this role.")
    result = tx.execute(
        """UPDATE invitations SET revoked_at = ? WHERE organization_id = ? AND id = ?
           AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at > ?""",
        (timestamp(), who.organization_id, str(invite_id), timestamp()),
    )
    if not result.rowcount:
        raise HTTPException(404, "Pending invitation not found.")
    activity(tx, who, "Invitation revoked")


def team(tx, who, limit, offset):
    people = tx.all(
        """SELECT u.id, u.name, u.email, m.role, m.active, m.created_at FROM memberships m
           JOIN users u ON u.id = m.user_id WHERE m.organization_id = ?
           ORDER BY m.created_at, u.id LIMIT ? OFFSET ?""", (who.organization_id, limit, offset),
    )
    invitations = tx.all(
        """SELECT id, email, role, created_at, expires_at, accepted_at, revoked_at
           FROM invitations WHERE organization_id = ? ORDER BY created_at DESC, id LIMIT ? OFFSET ?""",
        (who.organization_id, limit, offset),
    )
    total = tx.scalar("SELECT COUNT(*) FROM memberships WHERE organization_id = ?", (who.organization_id,))
    invitations_total = tx.scalar("SELECT COUNT(*) FROM invitations WHERE organization_id = ?",
                                  (who.organization_id,))
    return {"members": people, "invitations": invitations, "role_options": role_options(who),
            "total": total, "invitations_total": invitations_total, "limit": limit, "offset": offset}


def assignment_choices(tx, who, purpose, search="", current_id=None):
    allowed = SALES_ROLES if purpose == "sales" else PROJECT_ROLES
    params = (who.organization_id, *allowed)
    conditions = "m.organization_id = ? AND m.active = 1 AND m.role IN (" + ",".join("?" for _ in allowed) + ")"
    if not who.can("lead.assign"):
        if purpose == "project":
            return []
        conditions += " AND u.id = ?"
        params += (who.user_id,)
    if current_id:
        conditions += " AND u.id = ?"
        params += (str(current_id),)
    if search:
        conditions += " AND LOWER(u.name) LIKE ? ESCAPE '!'"
        params += (escaped_search(search),)
    return tx.all(
        f"""SELECT u.id, u.name FROM memberships m JOIN users u ON u.id = m.user_id
           WHERE {conditions} ORDER BY u.name, u.id LIMIT 50""", params,
    )


def change_member(tx, who, user_id, form):
    key = str(user_id)
    member = found(tx.one(
        """SELECT m.user_id, m.role, m.active, u.name FROM memberships m JOIN users u ON u.id = m.user_id
           WHERE m.organization_id = ? AND m.user_id = ?""", (who.organization_id, key),
    ), "Team member")
    options = role_options(who)
    require(key != who.user_id and member["role"] in options and form.role in options,
            "You cannot change this team member's access.")
    if member["role"] == form.role and bool(member["active"]) == form.active:
        return
    tx.execute(
        "UPDATE memberships SET role = ?, active = ? WHERE organization_id = ? AND user_id = ?",
        (form.role, int(form.active), who.organization_id, key),
    )
    if not form.active:
        tx.execute("DELETE FROM sessions WHERE organization_id = ? AND user_id = ?", (who.organization_id, key))
    if not form.active or form.role not in SALES_ROLES:
        leads = tx.all(
            """SELECT id, customer_id FROM leads WHERE organization_id = ? AND assigned_to = ?
               AND archived_at IS NULL""", (who.organization_id, key),
        )
        tx.execute(
            """UPDATE leads SET assigned_to = NULL, updated_at = ?, updated_by = ?
               WHERE organization_id = ? AND assigned_to = ? AND archived_at IS NULL""",
            (timestamp(), who.user_id, who.organization_id, key),
        )
        for lead in leads:
            activity(tx, who, "Lead unassigned", "Team access changed", lead["customer_id"], lead["id"])
    if not form.active or form.role not in PROJECT_ROLES:
        tx.execute("UPDATE projects SET manager_id = NULL WHERE organization_id = ? AND manager_id = ?",
                   (who.organization_id, key))
    state = "active" if form.active else "deactivated"
    activity(tx, who, "Team access updated", f"{member['name']} · {form.role.replace('_', ' ')} · {state}")
