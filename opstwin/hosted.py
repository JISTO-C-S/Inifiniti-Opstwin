"""Launch the invite-only OpsTwin web service behind a managed HTTPS proxy."""
import os
import signal
import sys
from contextlib import nullcontext
from urllib.parse import urlsplit

import uvicorn

from .app import create_app
from .bootstrap import BootstrapError, existing_owner, provision_owner
from .db import Database
from .finance_runtime import FinanceStartupError, finance_enabled, finance_service


def create_hosted_app(finance=None):
    database_url = os.environ.get("OPSTWIN_DATABASE_URL", "")
    if not database_url.startswith(("postgresql://", "postgres://")):
        raise BootstrapError("Set OPSTWIN_DATABASE_URL to the server's PostgreSQL connection URI.")

    origin = (os.environ.get("OPSTWIN_ORIGIN") or os.environ.get("RENDER_EXTERNAL_URL", "")).rstrip("/")
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.path or parsed.query or parsed.fragment):
        raise BootstrapError("Set OPSTWIN_ORIGIN to the app's HTTPS origin.")

    db = Database(database_url)
    db.migrate()
    password = os.environ.pop("OPSTWIN_BOOTSTRAP_PASSWORD", None)
    with db.transaction() as tx:
        configured = existing_owner(tx)
    if not configured:
        if not password:
            raise BootstrapError("Set OPSTWIN_BOOTSTRAP_PASSWORD for the initial owner setup.")
        provision_owner(db, password)

    return create_app(database_url, demo=False, allow_registration=False, origin=origin, secure_cookie=True, finance=finance)


def main():
    use_finance = finance_enabled()
    try:
        if use_finance:
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        with finance_service() if use_finance else nullcontext() as finance:
            app = create_hosted_app(finance)
            uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
    except (BootstrapError, FinanceStartupError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
