"""Employee entity (one row of gf_oltp.employees)."""

import re
from dataclasses import dataclass, field
from datetime import date

from greenfield.models.base import Entity, check_range, check_required, to_date

GENDERS = ("Male", "Female")
MARITAL_STATUSES = ("Single", "Married", "Divorced")
BUSINESS_TRAVEL = ("Non-Travel", "Travel_Rarely", "Travel_Frequently")
EDUCATION_LEVELS = {1: "Below College", 2: "College", 3: "Bachelor", 4: "Master", 5: "Doctor"}

# job fields: changing one of these creates a new version (SCD Type 2)
JOB_FIELDS = ("job_role_id", "job_level", "monthly_income")

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.IGNORECASE)


@dataclass
class Employee(Entity):
    first_name: str
    last_name: str
    email: str
    gender: str
    age: int
    job_role_id: int
    job_level: int
    monthly_income: int
    hire_date: date
    employee_id: int | None = None          # None until saved
    education: int = 3
    education_field: str | None = None
    marital_status: str | None = None
    city: str | None = None
    business_travel: str = "Travel_Rarely"
    distance_from_home: int | None = None
    over_time: bool = False
    stock_option_level: int = 0
    job_involvement: int = 3
    relationship_satisfaction: int = 3
    work_life_balance: int = 3
    num_companies_worked: int = 0
    total_working_years: int = 0
    training_times_last_year: int = 0
    exit_date: date | None = None
    # read-only, filled in when loaded together with the role and department
    job_role_name: str | None = field(default=None, compare=False)
    department_id: int | None = field(default=None, compare=False)
    department_name: str | None = field(default=None, compare=False)

    def __post_init__(self):
        # values coming from forms or MySQL are tidied up once, here
        self.first_name = (self.first_name or "").strip()
        self.last_name = (self.last_name or "").strip()
        self.email = (self.email or "").strip().lower()
        self.hire_date = to_date(self.hire_date)
        self.exit_date = to_date(self.exit_date)
        self.over_time = bool(self.over_time)

    # -- calculated fields ------------------------------------------------

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def is_active(self) -> bool:
        """Still employed: no exit date, or one that is still in the future."""
        return self.exit_date is None or self.exit_date > date.today()

    def tenure_years(self, on: date | None = None) -> float:
        end = on or self.exit_date or date.today()
        return round((end - self.hire_date).days / 365.25, 1) if self.hire_date else 0.0

    @property
    def education_label(self) -> str:
        return EDUCATION_LEVELS.get(self.education, "Unknown")

    # -- rules ------------------------------------------------------------

    def validate(self) -> list[str]:
        errors: list[str] = []
        check_required(errors, "First name", self.first_name)
        check_required(errors, "Last name", self.last_name)
        if not _EMAIL.match(self.email or ""):
            errors.append(f"Email '{self.email}' is not a valid address")
        if self.gender not in GENDERS:
            errors.append(f"Gender must be one of {', '.join(GENDERS)}")
        check_range(errors, "Age", self.age, 18, 70)
        check_range(errors, "Education", self.education, 1, 5)
        check_range(errors, "Job level", self.job_level, 1, 5)
        if self.monthly_income is None or self.monthly_income <= 0:
            errors.append("Monthly income must be greater than 0")
        check_range(errors, "Stock option level", self.stock_option_level, 0, 3)
        for label, value in (("Job involvement", self.job_involvement),
                             ("Relationship satisfaction", self.relationship_satisfaction),
                             ("Work-life balance", self.work_life_balance)):
            check_range(errors, label, value, 1, 4)
        if self.marital_status is not None and self.marital_status not in MARITAL_STATUSES:
            errors.append(f"Marital status must be one of {', '.join(MARITAL_STATUSES)}")
        if self.business_travel not in BUSINESS_TRAVEL:
            errors.append(f"Business travel must be one of {', '.join(BUSINESS_TRAVEL)}")
        if self.job_role_id is None:
            errors.append("Job role is required")

        if self.hire_date is None:
            errors.append("Hire date is required")
        else:
            if self.hire_date > date.today():
                errors.append("Hire date can't be in the future")
            if self.exit_date is not None and self.exit_date < self.hire_date:
                errors.append("Exit date can't be before the hire date")
        return errors
