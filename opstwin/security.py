"""Password, session and workspace permission rules."""
import hashlib
import hmac
import secrets
from dataclasses import dataclass

PERMISSIONS = {
    "owner": {"team.read", "team.manage", "workspace.manage", "audit.read", "crm.all", "crm.write",
              "lead.assign", "project.all"},
    "admin": {"team.read", "team.manage", "audit.read", "crm.all", "crm.write", "lead.assign", "project.all"},
    "sales_manager": {"crm.all", "crm.write", "lead.assign", "project.all"},
    "sales": {"crm.assigned", "crm.write", "project.own"},
    "project_manager": {"project.assigned"},
    "finance_user": set(),
    "department_manager": set(),
    "hr_manager": set(),
    "inventory_manager": set(),
    "it_manager": set(),
    "employee": set(),
}
SALES_ROLES = ("owner", "admin", "sales_manager", "sales")
PROJECT_ROLES = ("owner", "admin", "project_manager")
ASSIGNABLE_ROLES = {
    "owner": {"admin", "sales_manager", "sales", "project_manager", "finance_user", "department_manager", "hr_manager", "inventory_manager", "it_manager", "employee"},
    "admin": {"sales_manager", "sales", "project_manager", "finance_user", "department_manager", "hr_manager", "inventory_manager", "it_manager", "employee"},
}


@dataclass(frozen=True)
class Identity:
    user_id: str
    organization_id: str
    role: str

    def can(self, permission):
        return permission in PERMISSIONS[self.role]


def hash_password(password):
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2)
    return f"scrypt:{salt.hex()}:{key.hex()}"


def verify_password(password, stored):
    if stored is None:
        # Equalize the work for an unknown email.
        stored = "scrypt:" + "0" * 32 + ":" + "0" * 128
    _, salt, expected = stored.split(":")
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=64 * 1024**2)
    return hmac.compare_digest(key.hex(), expected)


def token():
    return secrets.token_urlsafe(32)


def token_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()
