"""Shared plumbing for the manager classes."""

from contextlib import contextmanager
from datetime import date
from typing import Iterator

from greenfield.database import DatabaseManager, IntegrityViolation
from greenfield.utils.logger import get_logger


class NotFoundError(LookupError):
    """The requested employee / project / review id doesn't exist."""


class BusinessRuleError(ValueError):
    """The change is valid on its own but not allowed in the current state,
    e.g. a duplicate email or booking someone for more than 100%."""


class BaseManager:
    """Gives every manager the shared database client and error handling.

    Errors the app should show to the user come out as ValidationError
    (bad input), NotFoundError or BusinessRuleError. Anything else
    (MySQL down, ...) comes out as DatabaseError.
    """

    def __init__(self, db: DatabaseManager | None = None):
        self.db = db or DatabaseManager()
        self.log = get_logger(type(self).__name__)

    @property
    def oltp(self) -> str:
        return self.db.oltp

    @property
    def dw(self) -> str:
        return self.db.dw

    @contextmanager
    def _friendly_errors(self, duplicate: str | None = None, missing_link: str | None = None) -> Iterator[None]:
        """Turn constraint errors from MySQL into messages a user understands."""
        try:
            yield
        except IntegrityViolation as err:
            if err.is_duplicate and duplicate:
                raise BusinessRuleError(duplicate) from err
            if err.is_foreign_key and missing_link:
                raise BusinessRuleError(missing_link) from err
            raise BusinessRuleError(f"The database rejected the change: {err}") from err

    @staticmethod
    def _date_key(value: date) -> int:
        """dim_date key for a date, e.g. 2025-06-30 -> 20250630."""
        return value.year * 10000 + value.month * 100 + value.day

    def _refresh_employee_in_warehouse(self, employee_id: int, facts_from: date | None = None) -> None:
        """Bring one employee's SCD2 rows (and, if needed, their facts) up to date.

        facts_from: reviews on or after this date may now belong to another
        version (back-dated job change), so their fact rows are rebuilt.
        """
        self.db.call_procedure(f"{self.dw}.sp_load_dim_employee", (employee_id,))
        if facts_from is not None:
            self.db.execute(
                f"""DELETE f FROM {self.dw}.fact_performance_reviews f
                    JOIN {self.dw}.dim_employee e ON e.employee_key = f.employee_key
                    WHERE e.employee_id = :id AND f.review_date_key >= :from_key""",
                {"id": employee_id, "from_key": self._date_key(facts_from)},
            )
            self._load_new_facts()

    def _load_new_facts(self) -> None:
        self.db.call_procedure(f"{self.dw}.sp_load_fact_performance_reviews")
