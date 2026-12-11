"""PerformanceReview entity (one row of gf_oltp.performance_reviews)."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from greenfield.models.base import Entity, check_range, to_date

REVIEW_CYCLES = ("Mid-Year", "Year-End")

# a "high performer" review: rated 4 or 5 AND a score of at least 75
HIGH_PERFORMER_MIN_RATING = 4
HIGH_PERFORMER_MIN_SCORE = 75

# the warehouse calendar (dim_date) covers these years
FIRST_REVIEW_DATE = date(2015, 1, 1)
LAST_REVIEW_DATE = date(2030, 12, 31)


def cycle_for(review_date: date) -> str:
    """Reviews in January-June belong to the mid-year cycle, the rest to year-end."""
    return "Mid-Year" if review_date.month <= 6 else "Year-End"


@dataclass
class PerformanceReview(Entity):
    employee_id: int
    review_date: date
    performance_rating: int
    review_score: float
    job_satisfaction: int
    environment_satisfaction: int
    review_id: int | None = None            # None until saved
    review_cycle: str | None = None         # worked out from the date if left empty
    salary_hike_pct: float = 0.0
    project_id: int | None = None
    # read-only, filled in when loaded with the employee / project
    employee_name: str | None = field(default=None, compare=False)
    project_name: str | None = field(default=None, compare=False)

    def __post_init__(self):
        self.review_date = to_date(self.review_date)
        # MySQL DECIMAL columns arrive as Decimal; floats are easier to work with
        if isinstance(self.review_score, Decimal):
            self.review_score = float(self.review_score)
        if isinstance(self.salary_hike_pct, Decimal):
            self.salary_hike_pct = float(self.salary_hike_pct)
        if self.review_cycle is None and self.review_date is not None:
            self.review_cycle = cycle_for(self.review_date)

    @property
    def high_performer(self) -> bool:
        return (self.performance_rating is not None
                and self.review_score is not None
                and self.performance_rating >= HIGH_PERFORMER_MIN_RATING
                and self.review_score >= HIGH_PERFORMER_MIN_SCORE)

    @property
    def rating_label(self) -> str:
        labels = {1: "Poor", 2: "Below expectations", 3: "Meets expectations",
                  4: "Exceeds expectations", 5: "Outstanding"}
        return labels.get(self.performance_rating, "Unknown")

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.employee_id is None:
            errors.append("Employee is required")
        if self.review_date is None:
            errors.append("Review date is required")
        else:
            if self.review_date > date.today():
                errors.append("Review date can't be in the future")
            if not FIRST_REVIEW_DATE <= self.review_date <= LAST_REVIEW_DATE:
                errors.append(f"Review date must be between {FIRST_REVIEW_DATE} and {LAST_REVIEW_DATE}")
        if self.review_cycle not in REVIEW_CYCLES:
            errors.append(f"Review cycle must be one of {', '.join(REVIEW_CYCLES)}")
        check_range(errors, "Performance rating", self.performance_rating, 1, 5)
        check_range(errors, "Review score", self.review_score, 0, 100)
        check_range(errors, "Job satisfaction", self.job_satisfaction, 1, 4)
        check_range(errors, "Environment satisfaction", self.environment_satisfaction, 1, 4)
        check_range(errors, "Salary hike %", self.salary_hike_pct, 0, 100)
        return errors
