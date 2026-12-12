"""Runs the ETL steps in order: staging -> OLTP -> warehouse -> checks."""

import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from greenfield.config.settings import PROJECT_ROOT
from greenfield.etl.sql_script_runner import SqlScriptRunner
from greenfield.utils.logger import get_logger

log = get_logger(__name__)

# procedure, view and app_users scripts, in the order they must be installed.
# None of them drop tables, so installing again is always safe.
PROCEDURE_SCRIPTS = (
    "sql/oltp/04_sp_load_oltp_from_staging.sql",
    "sql/olap/05_sp_load_dim_date.sql",
    "sql/olap/06_sp_load_dimensions.sql",
    "sql/olap/07_sp_load_fact_reviews.sql",
    "sql/olap/08_sp_run_warehouse_etl.sql",
    "sql/olap/09_sp_validate_warehouse.sql",
    "sql/olap/10_analytics_views.sql",
    "sql/oltp/11_create_app_users.sql",
)


@dataclass
class StepResult:
    name: str
    seconds: float
    tables: list[pd.DataFrame] = field(default_factory=list)


@dataclass
class EtlReport:
    steps: list[StepResult] = field(default_factory=list)
    checks: pd.DataFrame | None = None

    @property
    def problems(self) -> int:
        if self.checks is None or self.checks.empty:
            return 0
        return int(self.checks["problems"].sum())

    @property
    def ok(self) -> bool:
        return self.checks is not None and self.problems == 0


class EtlPipeline:
    """Calls the stored procedures that do the actual work.

    The heavy lifting stays in SQL (close to the data). Python decides the
    order, times each step and turns the results into DataFrames.
    """

    def __init__(self, runner: SqlScriptRunner):
        self._runner = runner
        self._oltp = runner.settings.oltp_schema
        self._dw = runner.settings.dw_schema

    def install_procedures(self, root: Path = PROJECT_ROOT) -> None:
        for script in PROCEDURE_SCRIPTS:
            self._runner.run_file(root / script)

    def load_oltp(self) -> StepResult:
        return self._timed("staging -> OLTP", f"{self._oltp}.sp_load_oltp_from_staging")

    def reset_warehouse(self) -> StepResult:
        """Empty the warehouse; needed after a full OLTP reload (ids start over)."""
        return self._timed("reset warehouse", f"{self._dw}.sp_reset_warehouse")

    def load_warehouse(self) -> StepResult:
        return self._timed("OLTP -> warehouse", f"{self._dw}.sp_run_warehouse_etl")

    def refresh_employee(self, employee_id: int) -> StepResult:
        """SCD2 refresh for one person, e.g. right after a department change."""
        return self._timed(f"dim_employee {employee_id}", f"{self._dw}.sp_load_dim_employee", employee_id)

    def validate(self) -> pd.DataFrame:
        tables = self._runner.call(f"{self._dw}.sp_validate_warehouse")
        return tables[-1] if tables else pd.DataFrame(columns=["check_name", "problems"])

    def run(self, skip_oltp: bool = False) -> EtlReport:
        report = EtlReport()
        if not skip_oltp:
            # a full OLTP reload hands out new ids, so the warehouse is rebuilt too
            report.steps.append(self.load_oltp())
            report.steps.append(self.reset_warehouse())
        report.steps.append(self.load_warehouse())
        report.checks = self.validate()
        return report

    def _timed(self, name: str, procedure: str, *args) -> StepResult:
        log.info("Starting %s", name)
        started = time.perf_counter()
        tables = self._runner.call(procedure, *args)
        result = StepResult(name, time.perf_counter() - started, tables)
        log.info("Finished %s in %.1fs", name, result.seconds)
        return result
