"""Lifecycle management for the loopback Finance API."""
import os
import secrets
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

from .operations import FinanceBridge

FINANCE = Path(__file__).resolve().parents[1] / "finance"


class FinanceStartupError(Exception):
    pass


def finance_enabled(requested=None):
    if requested is not None:
        return requested
    return bool(os.environ.get("OPSTWIN_FINANCE_DATABASE_URL", "").strip())


@contextmanager
def finance_service():
    url = os.environ.get("OPSTWIN_FINANCE_DATABASE_URL", "").strip()
    if not url.startswith(("postgresql://", "postgres://")):
        raise FinanceStartupError("Set OPSTWIN_FINANCE_DATABASE_URL to the finance PostgreSQL connection URI.")
    node = shutil.which("node")
    api = FINANCE / "apps/api/dist/main.js"
    web = FINANCE / "apps/web/out"
    prisma = FINANCE / "node_modules/prisma/build/index.js"
    if not node:
        raise FinanceStartupError("Node.js is required for Finance. Install Node.js 22 or 24 and reopen your terminal.")
    if not prisma.is_file():
        raise FinanceStartupError("Finance dependencies are missing. In the finance folder, run npm ci.")
    if not api.is_file() or not (web / "index.html").is_file():
        raise FinanceStartupError("Finance build files are missing. In the finance folder, run npm run setup.")

    try:
        port = int(os.environ.get("OPSTWIN_FINANCE_PORT", "8311"))
        if not 1 <= port < 65536:
            raise ValueError()
    except ValueError:
        raise FinanceStartupError("Set OPSTWIN_FINANCE_PORT to a valid TCP port.") from None

    secret = secrets.token_urlsafe(48)
    env = {**os.environ, "DATABASE_URL": url, "OPSTWIN_BRIDGE_SECRET": secret, "OPSTWIN_FINANCE_PORT": str(port)}
    try:
        subprocess.run([node, str(prisma), "migrate", "deploy", "--schema", "apps/api/prisma/schema.prisma"],
                       cwd=FINANCE, env=env, check=True, timeout=90)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise FinanceStartupError("Finance database migration failed. Check the PostgreSQL connection and schema.") from None

    bridge = FinanceBridge(port, secret, web)
    process = subprocess.Popen([node, str(api)], cwd=FINANCE, env=env)
    try:
        deadline = time.monotonic() + 25
        while process.poll() is None and time.monotonic() < deadline:
            try:
                status, _, _ = bridge.call("bridge/ready", headers={"X-OpsTwin-Bridge": secret}, timeout=1)
                if status == 204:
                    break
            except HTTPException:
                pass
            time.sleep(0.2)
        else:
            raise FinanceStartupError("The Finance service could not start. Check its log and the local Finance port.")
        yield bridge
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
