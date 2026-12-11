"""Common parts of all entity classes."""

import dataclasses
from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Any, Mapping, TypeVar

E = TypeVar("E", bound="Entity")


class ValidationError(ValueError):
    """Raised when an entity breaks one or more rules. .errors lists all of them."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class Entity(ABC):
    """Base class for Employee, Project and PerformanceReview.

    Subclasses are dataclasses. They describe one row of the OLTP database
    plus a few calculated properties, and know how to check themselves.
    The database rules (CHECK constraints) are repeated here on purpose:
    the app can show a clear message before anything is sent to MySQL.
    """

    @abstractmethod
    def validate(self) -> list[str]:
        """Return a list of problems; an empty list means the entity is valid."""

    def check(self: E) -> E:
        """Raise ValidationError if validate() found anything, else return self."""
        errors = self.validate()
        if errors:
            raise ValidationError(errors)
        return self

    @property
    def is_valid(self) -> bool:
        return not self.validate()

    @classmethod
    def from_row(cls: type[E], row: Mapping[str, Any]) -> E:
        """Build an entity from a database row, ignoring columns it doesn't know."""
        names = {f.name for f in dataclasses.fields(cls)}
        return cls(**{key: value for key, value in row.items() if key in names})

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


# small checks shared by the entities ------------------------------------------

def check_range(errors: list[str], label: str, value: Any, low: float, high: float) -> None:
    if value is None or not low <= value <= high:
        errors.append(f"{label} must be between {low} and {high} (got {value})")


def check_required(errors: list[str], label: str, value: Any) -> None:
    if value is None or (isinstance(value, str) and not value.strip()):
        errors.append(f"{label} is required")


def to_date(value: Any) -> date | None:
    """Accept a date, a datetime or an ISO string ('2025-06-30')."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])
