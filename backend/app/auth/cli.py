"""Account recovery from the command line (works even when nobody can sign in).

  python -m app.auth.cli create-user ada --role admin
  python -m app.auth.cli reset-password ada
  python -m app.auth.cli reset-mfa ada
  python -m app.auth.cli unlock ada
  python -m app.auth.cli list

Run it from the backend folder with the same .env as the API. Anyone who can run this already controls the machine, so it is audited as 'cli'."""
from __future__ import annotations

import argparse
import getpass
import sys

from app.auth import service
from app.auth.service import AuthError
from app.db.session import init_db


def _password() -> str:
    a = getpass.getpass("Password: ")
    if a != getpass.getpass("Repeat: "):
        raise AuthError(422, "The two passwords differ.")
    return a


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.auth.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-user")
    c.add_argument("username")
    c.add_argument("--role", default="admin", choices=service.ROLES)
    c.add_argument("--name", default="")
    for name in ("reset-password", "reset-mfa", "unlock"):
        sub.add_parser(name).add_argument("username")
    sub.add_parser("list")
    a = ap.parse_args(argv)
    from app.db.session import init_db
    init_db()
    try:
        if a.cmd == "create-user":
            u = service.create_user(a.username, _password(), a.name, role=a.role, created_by="cli")
            print(f"Created {u['username']} ({u['role']}). They will be asked to set up MFA at first sign-in.")
        elif a.cmd == "reset-password":
            out = service.admin_reset_password("cli", a.username)
            print(f"Temporary password for {out['username']}: {out['temporary_password']}  (they must change it at next sign-in)")
        elif a.cmd == "reset-mfa":
            service.admin_reset_mfa("cli", a.username)
            print(f"MFA cleared for {a.username}. They enrol a new phone at next sign-in.")
        elif a.cmd == "unlock":
            service.admin_unlock("cli", a.username)
            print(f"{a.username} unlocked.")
        else:
            for u in service.list_users():
                print(f"{u['username']:20} {u['role']:7} mfa={'on' if u['mfa_enabled'] else 'off':3} {'DISABLED' if u['disabled'] else ''}{' LOCKED' if u['locked'] else ''}")
    except AuthError as e:
        print("Error:", e.message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
