"""Provision the initial company owner from trusted server-side configuration."""
import argparse
import getpass
import sys

from pydantic import ValidationError

from . import models, platform
from .db import Database, MIGRATION_LOCK

ADMIN_EMAIL = "admin@infiniticodetech.com"
ADMIN_NAME = "Infiniti Administrator"
COMPANY_NAME = "Infiniti Code Technologies"


class BootstrapError(Exception):
    pass


def existing_owner(tx):
    user = tx.one("SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,))
    if not user:
        return False
    if not any(workspace["role"] == "owner" for workspace in platform.memberships(tx, user["id"])):
        raise BootstrapError("This email is already in use by a non-owner account. Review it before setup.")
    return True


def provision_owner(db, password):
    try:
        form = models.Registration(organization=COMPANY_NAME, name=ADMIN_NAME,
                                   email=ADMIN_EMAIL, password=password)
    except ValidationError:
        raise BootstrapError("The administrator password must be 12 to 128 characters long.") from None

    with db.transaction(write=True) as tx:
        if tx.postgres:
            tx.execute("SELECT pg_advisory_xact_lock(?)", (MIGRATION_LOCK,))
        if existing_owner(tx):
            return False

        user_id = platform.create_user(tx, form.name, form.email, form.password)
        platform.create_workspace(tx, user_id, form.organization, form.timezone, form.currency)
        return True


def initialize_owner(db):
    db.migrate()
    with db.transaction() as tx:
        if existing_owner(tx):
            return
    if not sys.stdin.isatty():
        raise BootstrapError("Run administrator setup from an interactive terminal.")
    password = getpass.getpass(f"Password for {ADMIN_EMAIL}: ")
    if password != getpass.getpass("Confirm password: "):
        raise BootstrapError("Passwords did not match.")
    if provision_owner(db, password):
        print(f"Created the company workspace and owner {ADMIN_EMAIL}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        initialize_owner(Database())
    except BootstrapError as error:
        parser.exit(2, f"{error}\n")
    print(f"Administrator setup complete for {ADMIN_EMAIL}.")


if __name__ == "__main__":
    main()
