"""Set the password for the OpsTwin v1.2 or later local workspace owner."""
import getpass
import os
import sys
from pathlib import Path


def main():
    project = Path.cwd()
    if not (project / "opstwin" / "bootstrap.py").is_file():
        raise SystemExit("Open PowerShell in the extracted OpsTwin v1.2 or later project folder and run this again.")

    sys.path.insert(0, str(project))
    from opstwin.bootstrap import ADMIN_EMAIL, BootstrapError, existing_owner
    from opstwin.db import Database
    from opstwin.security import hash_password

    database = os.environ.get("OPSTWIN_DATABASE_URL") or "data/opstwin-live.db"
    if database.startswith(("postgresql://", "postgres://")):
        raise SystemExit("This reset is for the local SQLite workspace. Your terminal is set to use PostgreSQL.")

    path = Path(database).resolve()
    if not path.is_file():
        raise SystemExit("No live database in this folder. Run 'run.py --live' here to set up the owner.")

    db = Database(path)
    try:
        with db.transaction() as tx:
            if not existing_owner(tx):
                raise SystemExit("No owner account in this database. Run 'run.py --live' to set it up.")

        if not sys.stdin.isatty():
            raise SystemExit("Use an interactive PowerShell window to enter the new password.")
        print(f"Reset the local owner {ADMIN_EMAIL} in {path}")
        password = getpass.getpass("New password (12-128 characters): ")
        if not 12 <= len(password) <= 128:
            raise SystemExit("Use 12 to 128 characters. The password was not changed.")
        if password != getpass.getpass("Confirm new password: "):
            raise SystemExit("The passwords did not match. The password was not changed.")

        hashed = hash_password(password)
        with db.transaction(write=True) as tx:
            if not existing_owner(tx):
                raise SystemExit("The owner account could not be found. The password was not changed.")
            owner = tx.one("SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,))
            tx.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hashed, owner["id"]))
            tx.execute("DELETE FROM sessions WHERE user_id = ?", (owner["id"],))
    except BootstrapError as error:
        raise SystemExit(str(error)) from None
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("\nPassword reset canceled.") from None

    print(f"Password updated for {ADMIN_EMAIL}. Sign in with the new password.")


if __name__ == "__main__":
    main()
