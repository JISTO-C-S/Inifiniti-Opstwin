"""Local launcher for Infiniti OpsTwin."""
import argparse
import os
import signal
import sys
from contextlib import nullcontext

import uvicorn

from opstwin.app import create_app
from opstwin.bootstrap import BootstrapError, initialize_owner
from opstwin.db import Database
from opstwin.finance_runtime import FinanceStartupError, finance_enabled, finance_service


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", default=None, help="Enable the sample workspace button.")
    mode.add_argument("--live", action="store_true", help="Start a real workspace with an administrator account.")
    finance_mode = parser.add_mutually_exclusive_group()
    finance_mode.add_argument("--finance", dest="finance", action="store_true",
                              help="Require Finance & Approvals at startup.")
    finance_mode.add_argument("--no-finance", dest="finance", action="store_false",
                              help="Start Core only for this run.")
    parser.set_defaults(finance=None)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    options = {"demo": args.demo}
    if args.live:
        database_url = os.environ.get("OPSTWIN_DATABASE_URL") or "data/opstwin-live.db"
        try:
            initialize_owner(Database(database_url))
        except (BootstrapError, EOFError, KeyboardInterrupt) as error:
            parser.exit(2, f"Administrator setup stopped. {error}\n")
        options.update(database_url=database_url, demo=False, allow_registration=False, secure_cookie=False)

    use_finance = finance_enabled(args.finance)
    try:
        if use_finance:
            # Let Uvicorn shut down first, then unwind the Finance child process.
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        with finance_service() if use_finance else nullcontext() as finance:
            app = create_app(**options, finance=finance)
            uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    except FinanceStartupError as error:
        parser.exit(2, f"{error}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
