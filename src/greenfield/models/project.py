"""Project entity (one row of gf_oltp.projects)."""

from dataclasses import dataclass, field
from datetime import date

from greenfield.models.base import Entity, check_required, to_date

PROJECT_STATUSES = ("Active", "On Hold", "Completed")
PROJECT_ROLES = ("Developer", "Analyst", "Tester", "Consultant", "Coordinator", "Team Lead")


@dataclass
class Project(Entity):
    project_name: str
    department_id: int
    start_date: date
    project_id: int | None = None           # None until saved
    status: str = "Active"
    end_date: date | None = None
    department_name: str | None = field(default=None, compare=False)

    def __post_init__(self):
        self.project_name = (self.project_name or "").strip()
        self.start_date = to_date(self.start_date)
        self.end_date = to_date(self.end_date)

    @property
    def is_active(self) -> bool:
        return self.status == "Active"

    @property
    def duration_days(self) -> int | None:
        """Days from start to end (or to today while still open)."""
        if self.start_date is None:
            return None
        return ((self.end_date or date.today()) - self.start_date).days

    def validate(self) -> list[str]:
        errors: list[str] = []
        check_required(errors, "Project name", self.project_name)
        if len(self.project_name) > 120:
            errors.append("Project name can be at most 120 characters")
        if self.department_id is None:
            errors.append("Department is required")
        if self.status not in PROJECT_STATUSES:
            errors.append(f"Status must be one of {', '.join(PROJECT_STATUSES)}")
        if self.start_date is None:
            errors.append("Start date is required")
        elif self.end_date is not None and self.end_date < self.start_date:
            errors.append("End date can't be before the start date")
        if self.status == "Completed" and self.end_date is None:
            errors.append("A completed project needs an end date")
        return errors
