"""Run .sql files against MySQL without opening Workbench.

Usage (from the project root):
    python scripts/run_sql.py --install                      # procedures, views, app_users (04-11)
    python scripts/run_sql.py sql/olap/10_analytics_views.sql
    python scripts/run_sql.py sql/oltp/02_create_oltp.sql --allow-drop

Scripts that drop or truncate tables (01-03) need --allow-drop, so data is
never wiped by accident. 00_setup_database.sql must be run as root in Workbench.
"""

import argparse
import sys
from pathlib import Path

# scripts/ is not part of the package, so point Python at src/ to import greenfield
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from pymysql import MySQLError  # noqa: E402

from greenfield.config import DatabaseSettings  # noqa: E402
from greenfield.etl import PROCEDURE_SCRIPTS, SqlScriptRunner  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run SQL scripts against the Greenfield MySQL schemas.")
    parser.add_argument("files", nargs="*", type=Path, help="SQL files to run, in order")
    parser.add_argument("--install", action="store_true",
                        help="install every stored procedure and view, and the app_users table (sql 04-11)")
    parser.add_argument("--allow-drop", action="store_true",
                        help="allow scripts that DROP or TRUNCATE tables")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    files = [ROOT / f for f in PROCEDURE_SCRIPTS] if args.install else list(args.files)
    if not files:
        print("Nothing to run. Pass SQL files or --install.")
        return 1

    try:
        runner = SqlScriptRunner(DatabaseSettings.from_env())
        for path in files:
            if not path.exists():
                print(f"File not found: {path}")
                return 1
            if SqlScriptRunner.is_destructive(path.read_text(encoding="utf-8")) and not args.allow_drop:
                print(f"{path.name} drops or empties tables. Re-run with --allow-drop if that is intended.")
                return 1
            for table in runner.run_file(path):
                print(table.to_string(index=False), end="\n\n")
    except (RuntimeError, SQLAlchemyError, MySQLError) as err:
        print(f"\nSQL run failed: {err}")
        return 1

    print(f"Done: {len(files)} file(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
