"""Loads the synthesized CSV files into the gf_staging schema."""

import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from pymysql import MySQLError
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from greenfield.config.settings import PROJECT_ROOT, DatabaseSettings
from greenfield.utils.logger import get_logger

log = get_logger(__name__)


class StagingLoadError(Exception):
    """Raised when a file cannot be loaded into staging."""


@dataclass
class LoadResult:
    table: str
    csv_rows: int
    table_rows: int
    seconds: float

    @property
    def ok(self) -> bool:
        return self.csv_rows == self.table_rows


class StagingLoader:
    """Copies each CSV into its stg_* table without changing any value.

    Values are read as plain text and handed to MySQL as they are, so
    duplicates, blanks and odd spellings reach staging untouched. Cleaning
    happens later, on the way into gf_oltp.

    Each table is emptied first, so running the loader twice does not double
    the data. TRUNCATE commits immediately in MySQL, so if an insert fails
    halfway the table is left partly filled. Just fix the problem and run
    the loader again.
    """

    # CSV file -> staging table
    FILE_TABLE_MAP = {
        "employees.csv": "stg_employees",
        "employee_history.csv": "stg_employee_history",
        "projects.csv": "stg_projects",
        "project_assignments.csv": "stg_project_assignments",
        "performance_reviews.csv": "stg_performance_reviews",
    }
    # filled in by MySQL, not present in the CSV files
    AUDIT_COLUMNS = {"stg_row_id", "loaded_at"}

    def __init__(
        self,
        settings: DatabaseSettings,
        csv_dir: Path | None = None,
        chunk_size: int = 5000,
        engine: Engine | None = None,
    ):
        self._settings = settings
        self._csv_dir = Path(csv_dir or PROJECT_ROOT / "data" / "processed")
        self._chunk_size = chunk_size
        self._engine = engine or create_engine(
            settings.url_for(settings.staging_schema),
            connect_args=settings.connect_args(),
            pool_pre_ping=True,
        )

    def check_connection(self) -> None:
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except OperationalError as err:
            raise StagingLoadError(
                f"Cannot connect to MySQL at {self._settings.host}:{self._settings.port} "
                f"as {self._settings.user!r}. Is the server running and is .env correct? ({err.orig})"
            ) from err

    def load_all(self, only: list[str] | None = None) -> list[LoadResult]:
        self.check_connection()
        files = only or list(self.FILE_TABLE_MAP)
        return [self.load_file(name) for name in files]

    def load_file(self, csv_name: str) -> LoadResult:
        if csv_name not in self.FILE_TABLE_MAP:
            raise StagingLoadError(f"Unknown file {csv_name!r}. Expected one of {list(self.FILE_TABLE_MAP)}")

        path = self._csv_dir / csv_name
        if not path.exists():
            raise StagingLoadError(f"{path} not found. Run scripts/generate_dataset.py first.")

        table = self.FILE_TABLE_MAP[csv_name]
        started = time.perf_counter()
        csv_columns = list(pd.read_csv(path, nrows=0).columns)
        self._check_columns(table, csv_columns)

        try:
            with self._engine.begin() as conn:
                conn.execute(text(f"TRUNCATE TABLE {table}"))

            csv_rows = self._insert_csv(path, table, csv_columns)

            with self._engine.connect() as conn:
                table_rows = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
        except (SQLAlchemyError, MySQLError) as err:
            raise StagingLoadError(f"Loading {csv_name} into {table} failed: {err}") from err

        result = LoadResult(table, csv_rows, table_rows, time.perf_counter() - started)
        log.info("%-26s %9s rows in %5.1fs %s", table, f"{table_rows:,}", result.seconds,
                 "" if result.ok else f"(CSV had {csv_rows:,}!)")
        return result

    def _insert_csv(self, path: Path, table: str, columns: list[str]) -> int:
        """Stream the CSV into the table chunk by chunk, all in one transaction."""
        column_list = ", ".join(f"`{c}`" for c in columns)
        placeholders = ", ".join(["%s"] * len(columns))
        insert_sql = f"INSERT INTO {table} ({column_list}) VALUES ({placeholders})"

        rows_sent = 0
        # raw driver connection: PyMySQL turns executemany() on an INSERT into
        # big multi-row statements, which is several times faster than to_sql()
        raw = self._engine.raw_connection()
        try:
            with raw.cursor() as cursor:
                # dtype=str + only "" as NULL: "NA" or "None" in a name stays a name
                chunks = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""],
                                     chunksize=self._chunk_size)
                for chunk in chunks:
                    rows = chunk.astype(object).where(chunk.notna(), None).values.tolist()
                    cursor.executemany(insert_sql, rows)
                    rows_sent += len(rows)
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()
        return rows_sent

    def _check_columns(self, table: str, csv_columns: list[str]) -> None:
        """Make sure the CSV header and the staging table still agree."""
        inspector = inspect(self._engine)
        if not inspector.has_table(table):
            raise StagingLoadError(
                f"Table {self._settings.staging_schema}.{table} does not exist. "
                "Run sql/staging/01_create_staging.sql first."
            )

        table_columns = {col["name"] for col in inspector.get_columns(table)} - self.AUDIT_COLUMNS
        missing_in_table = set(csv_columns) - table_columns
        missing_in_csv = table_columns - set(csv_columns)
        if missing_in_table or missing_in_csv:
            raise StagingLoadError(
                f"{table} does not match the CSV. "
                f"Only in CSV: {sorted(missing_in_table)}; only in table: {sorted(missing_in_csv)}"
            )
