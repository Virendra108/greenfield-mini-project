"""Run the ETL: gf_staging -> gf_oltp -> gf_dw, then the data quality checks.

Usage (from the project root, after load_staging.py and run_sql.py --install):
    python scripts/run_etl.py               # full run: reload OLTP, rebuild the warehouse
    python scripts/run_etl.py --skip-oltp   # only refresh the warehouse from OLTP (incremental)
    python scripts/run_etl.py --check-only  # only run the checks
"""

import argparse
import sys
from pathlib import Path

# scripts/ is not part of the package, so point Python at src/ to import greenfield
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from pymysql import MySQLError  # noqa: E402

from greenfield.config import DatabaseSettings  # noqa: E402
from greenfield.etl import EtlPipeline, SqlScriptRunner  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Greenfield ETL.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--skip-oltp", action="store_true",
                       help="don't reload OLTP from staging, only refresh the warehouse")
    group.add_argument("--check-only", action="store_true", help="only run the data quality checks")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        pipeline = EtlPipeline(SqlScriptRunner(DatabaseSettings.from_env()))
        if args.check_only:
            checks = pipeline.validate()
        else:
            report = pipeline.run(skip_oltp=args.skip_oltp)
            for step in report.steps:
                print(f"\n=== {step.name}  ({step.seconds:.1f}s)")
                # the last table of each step is its summary
                if step.tables:
                    print(step.tables[-1].to_string(index=False))
            checks = report.checks
    except (RuntimeError, SQLAlchemyError, MySQLError) as err:
        print(f"\nETL failed: {err}")
        return 1

    print("\n=== data quality checks (all should be 0)")
    print(checks.to_string(index=False))
    problems = int(checks["problems"].sum())
    print(f"\n{'All checks passed.' if problems == 0 else f'{problems} problem row(s) found.'}")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
