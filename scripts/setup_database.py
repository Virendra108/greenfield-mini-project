"""Build the whole Greenfield database on a new MySQL server in one go.

Made for the cloud database (Aiven), but works on any MySQL 8 server:

    python scripts/setup_database.py --check                 # connection + SSL test only
    python scripts/setup_database.py --app-user greenfield_app
    python scripts/setup_database.py --fresh                 # rebuild a database that has data

Steps:
  1. create the schemas gf_staging, gf_oltp, gf_dw (if missing)
  2. create the tables (sql 01-03)            - refuses if data exists, unless --fresh
  3. install the procedures, views, app_users (sql 04-11)
  4. load data/processed/*.csv into staging   (run generate_dataset.py first)
  5. run the ETL and the 11 data quality checks
  6. empty the staging tables to save space   (--keep-staging to skip)
  7. optionally create a limited login for the app (--app-user)

Connection settings come from .env / DB_* environment variables as usual, so
point them at the cloud server (with DB_SSL=true) before running this. Use
the admin login of the server here (Aiven: avnadmin); the app itself should
use the limited login from step 7.
"""

import argparse
import getpass
import os
import re
import sys
import time
from pathlib import Path

# scripts/ is not part of the package, so point Python at src/ to import greenfield
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pymysql import MySQLError  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from greenfield.auth import password_problems  # noqa: E402
from greenfield.config import DatabaseSettings  # noqa: E402
from greenfield.etl import EtlPipeline, SqlScriptRunner  # noqa: E402
from greenfield.ingestion import StagingLoader, StagingLoadError  # noqa: E402

TABLE_SCRIPTS = ("sql/staging/01_create_staging.sql", "sql/oltp/02_create_oltp.sql", "sql/olap/03_create_dw.sql")
EXPECTED_SCHEMAS = ("gf_staging", "gf_oltp", "gf_dw")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create and load the Greenfield database on a MySQL server.")
    parser.add_argument("--check", action="store_true", help="only test the connection and SSL, change nothing")
    parser.add_argument("--fresh", action="store_true",
                        help="drop and recreate the tables even if they hold data")
    parser.add_argument("--keep-staging", action="store_true", help="don't empty the staging tables at the end")
    parser.add_argument("--csv-dir", type=Path, default=None, help="folder with the CSVs (default data/processed)")
    parser.add_argument("--app-user", metavar="NAME", help="also create this limited login for the app")
    parser.add_argument("--app-user-host", default="%",
                        help="host part of the app login (default '%%' = from anywhere, needed for the cloud)")
    parser.add_argument("--app-password-env", metavar="NAME",
                        help="read the app login's password from this environment variable instead of asking")
    return parser.parse_args()


def step(title: str) -> float:
    print(f"\n=== {title}")
    return time.perf_counter()


def done(started: float) -> None:
    print(f"    done in {time.perf_counter() - started:.1f}s")


def check_connection(server) -> None:
    with server.connect() as conn:
        version = conn.execute(text("SELECT VERSION()")).scalar()
        cipher = conn.execute(text("SHOW SESSION STATUS LIKE 'Ssl_cipher'")).fetchone()
        user = conn.execute(text("SELECT CURRENT_USER()")).scalar()
    print(f"    MySQL {version} as {user}")
    print(f"    encryption: {cipher[1] if cipher and cipher[1] else 'NONE (plain text connection)'}")


def has_data(server, oltp: str) -> bool:
    with server.connect() as conn:
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = :s AND table_name = 'employees'"),
            {"s": oltp}).scalar()
        return bool(exists) and bool(conn.execute(text(f"SELECT COUNT(*) FROM {oltp}.employees")).scalar())


def create_app_user(server, settings: DatabaseSettings, name: str, host: str, password: str) -> None:
    # names can't be bound parameters, so they are checked instead
    if not re.fullmatch(r"[A-Za-z0-9_]{1,32}", name) or not re.fullmatch(r"[A-Za-z0-9.%_-]{1,60}", host):
        raise SystemExit("App login: the name may only use letters, digits and '_'; the host also '.', '-', '%'.")
    with server.begin() as conn:
        conn.execute(text(f"CREATE USER IF NOT EXISTS '{name}'@'{host}' IDENTIFIED BY :pw"), {"pw": password})
        conn.execute(text(f"ALTER USER '{name}'@'{host}' IDENTIFIED BY :pw"), {"pw": password})
        # read/write data and run the procedures; no DROP, ALTER or access to staging.
        # The procedures run with the rights of whoever installed them (SQL SECURITY DEFINER),
        # so the refresh still works without giving the app those rights itself.
        for schema in (settings.oltp_schema, settings.dw_schema):
            conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE ON {schema}.* TO '{name}'@'{host}'"))


def schema_sizes(server) -> list[tuple[str, float]]:
    with server.connect() as conn:
        # MySQL caches table sizes for a day; ask for the current numbers
        conn.execute(text("SET SESSION information_schema_stats_expiry = 0"))
        return [(row[0], float(row[1])) for row in conn.execute(text(
            """SELECT table_schema, ROUND(SUM(data_length + index_length) / 1048576, 1)
               FROM information_schema.tables WHERE table_schema LIKE 'gf\\_%' GROUP BY table_schema"""))]


def run(args: argparse.Namespace) -> int:
    settings = DatabaseSettings.from_env()
    if (settings.staging_schema, settings.oltp_schema, settings.dw_schema) != EXPECTED_SCHEMAS:
        print("The SQL scripts use the schema names gf_staging, gf_oltp and gf_dw; keep the defaults.")
        return 1
    server = create_engine(settings.url_for("information_schema"), connect_args=settings.connect_args())

    started = step(f"Connecting to {settings.host}:{settings.port}")
    check_connection(server)
    if args.check:
        return 0

    app_password = None
    if args.app_user:
        # ask up front, so the long load doesn't stop halfway to wait for typing
        app_password = (os.getenv(args.app_password_env, "") if args.app_password_env
                        else getpass.getpass(f"Password for the app login '{args.app_user}': "))
        problems = password_problems(app_password, args.app_user)
        if problems:
            print("App login password: " + "; ".join(problems))
            return 1

    started = step("1. Schemas")
    with server.begin() as conn:
        for schema in EXPECTED_SCHEMAS:
            conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {schema} "
                              "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"))
    done(started)

    if has_data(server, settings.oltp_schema) and not args.fresh:
        print("\ngf_oltp.employees already holds data. Re-run with --fresh to rebuild everything "
              "(this deletes it), or use run_etl.py to refresh.")
        return 1

    runner = SqlScriptRunner(settings)
    pipeline = EtlPipeline(runner)

    started = step("2. Tables (01-03)")
    for script in TABLE_SCRIPTS:
        runner.run_file(ROOT / script)
    done(started)

    started = step("3. Procedures, views and app_users (04-11)")
    pipeline.install_procedures()
    done(started)

    started = step("4. CSV files -> staging")
    for result in StagingLoader(settings, csv_dir=args.csv_dir).load_all():
        print(f"    {result.table:<26}{result.table_rows:>10,} rows  {'OK' if result.ok else 'MISMATCH'}")
        if not result.ok:
            return 1
    done(started)

    started = step("5. ETL: staging -> OLTP -> warehouse")
    report = pipeline.run()
    for item in report.steps:
        print(f"    {item.name:<26}{item.seconds:>8.1f}s")
    problems = int(report.checks["problems"].sum())
    print(f"    data quality checks: {'all passed' if problems == 0 else f'{problems} problem row(s)'}")
    if problems:
        print(report.checks.to_string(index=False))
        return 1

    if not args.keep_staging:
        started = step("6. Emptying staging (the data now lives in gf_oltp and gf_dw)")
        with server.begin() as conn:
            tables = [row[0] for row in conn.execute(text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'gf_staging'"))]
            for table in tables:
                conn.execute(text(f"TRUNCATE TABLE gf_staging.{table}"))
        done(started)

    if args.app_user:
        started = step(f"7. App login '{args.app_user}'@'{args.app_user_host}'")
        create_app_user(server, settings, args.app_user, args.app_user_host, app_password)
        print("    SELECT, INSERT, UPDATE, DELETE, EXECUTE on gf_oltp and gf_dw")
        done(started)

    print("\n=== Size on the server")
    for schema, mb in schema_sizes(server):
        print(f"    {schema:<12}{mb:>8.1f} MB")
    print("\nNext: python scripts/create_user.py --username admin --full-name \"Your Name\" --role admin")
    return 0


def main() -> int:
    try:
        return run(parse_args())
    except (RuntimeError, SQLAlchemyError, MySQLError, StagingLoadError) as err:
        print(f"\nSetup failed: {err}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
