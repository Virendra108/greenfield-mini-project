"""Create an app login, or reset a password, from the command line.

Usage (from the project root):
    python scripts/create_user.py --username admin --full-name "Asha Patil" --role admin
    python scripts/create_user.py --username admin --reset-password
    python scripts/create_user.py --list

The password is typed in (not shown) and never passed on the command line,
so it doesn't end up in the shell history. For an unattended setup, put it
in an environment variable and pass --password-env NAME instead.

The first admin has to be made this way; after that, admins manage accounts
on the Users page of the app. Works against any database the .env (or
DB_* environment variables) points at, the cloud one included.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

# scripts/ is not part of the package, so point Python at src/ to import greenfield
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from greenfield.auth import ROLES  # noqa: E402
from greenfield.database import DatabaseError, DatabaseManager  # noqa: E402
from greenfield.etl import SqlScriptRunner  # noqa: E402
from greenfield.managers import BusinessRuleError, UserManager  # noqa: E402
from greenfield.models import AppUser, ValidationError  # noqa: E402

USERS_SQL = ROOT / "sql" / "oltp" / "11_create_app_users.sql"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a Greenfield app user or reset a password.")
    parser.add_argument("--username", help="login name: lower-case letters, digits, '.', '_' or '-'")
    parser.add_argument("--full-name", help="shown in the app (needed for a new user)")
    parser.add_argument("--role", choices=ROLES, default="viewer", help="default: %(default)s")
    parser.add_argument("--reset-password", action="store_true",
                        help="set a new password for an existing user (also unlocks the account)")
    parser.add_argument("--password-env", metavar="NAME",
                        help="read the password from this environment variable instead of asking")
    parser.add_argument("--list", action="store_true", help="list the existing users")
    return parser.parse_args()


def read_password(env_name: str | None) -> str:
    if env_name:
        value = os.getenv(env_name)
        if not value:
            raise SystemExit(f"Environment variable {env_name} is empty.")
        return value
    first = getpass.getpass("Password: ")
    if getpass.getpass("Repeat password: ") != first:
        raise SystemExit("The passwords don't match.")
    return first


def run(args: argparse.Namespace) -> int:
    db = DatabaseManager()
    users = UserManager(db)

    if not users.table_exists():
        print("Creating the app_users table...")
        SqlScriptRunner(db.settings).run_file(USERS_SQL)

    if args.list:
        for user in users.list_users():
            state = "active" if user.is_active else "inactive"
            print(f"#{user.user_id:<4} {user.username:<20} {user.role:<7} {state:<9} {user.full_name}")
        return 0

    if not args.username:
        print("--username is required (or use --list).")
        return 1

    try:
        if args.reset_password:
            user = users.get_by_username(args.username)
            if user is None:
                print(f"No user called '{args.username}'.")
                return 1
            # a password set by an admin for someone else should be changed by them;
            # the admin's own (first) password can stay
            users.reset_password(user.user_id, read_password(args.password_env),
                                 must_change_password=user.role != "admin")
            print(f"Password reset for {user.username}; the account is unlocked.")
        else:
            if not args.full_name:
                print("--full-name is required for a new user.")
                return 1
            new_user = AppUser(username=args.username, full_name=args.full_name, role=args.role).check()
            # the first admin chooses their own password here, so no forced change
            user = users.create(new_user, read_password(args.password_env),
                                must_change_password=args.role != "admin")
            print(f"Created #{user.user_id} {user.username} ({user.role_label}).")
    except (ValidationError, BusinessRuleError) as err:
        problems = err.errors if isinstance(err, ValidationError) else [str(err)]
        print("Not saved:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    return 0


def main() -> int:
    try:
        return run(parse_args())
    except (DatabaseError, RuntimeError) as err:
        print(f"Database problem: {err}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
