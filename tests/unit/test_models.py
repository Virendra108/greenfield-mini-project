"""Entity tests: validation rules and calculated fields (no database needed)."""

import dataclasses
from datetime import date, timedelta
from decimal import Decimal

import pytest

from greenfield.models import Employee, PerformanceReview, Project, ValidationError, cycle_for


def make_employee(**overrides) -> Employee:
    values = dict(first_name=" Asha ", last_name="Patil", email="Asha.Patil@Example.com",
                  gender="Female", age=29, job_role_id=10, job_level=2, monthly_income=5200,
                  hire_date=date(2021, 4, 1))
    values.update(overrides)
    return Employee(**values)


def make_review(**overrides) -> PerformanceReview:
    values = dict(employee_id=1, review_date=date(2025, 6, 15), performance_rating=4,
                  review_score=81.5, job_satisfaction=3, environment_satisfaction=3)
    values.update(overrides)
    return PerformanceReview(**values)


# -- Employee --------------------------------------------------------------

def test_employee_input_is_tidied_and_valid():
    employee = make_employee()
    assert employee.first_name == "Asha"
    assert employee.email == "asha.patil@example.com"
    assert employee.full_name == "Asha Patil"
    assert employee.is_valid


def test_employee_is_active_until_exit_date():
    assert make_employee().is_active
    assert not make_employee(exit_date=date(2024, 1, 31)).is_active
    assert make_employee(exit_date=date.today() + timedelta(days=30)).is_active   # notice period


def test_employee_rules_are_all_reported():
    employee = make_employee(email="not-an-email", age=15, job_level=7, monthly_income=0,
                             gender="X", exit_date=date(2020, 1, 1))
    with pytest.raises(ValidationError) as info:
        employee.check()
    text = " | ".join(info.value.errors)
    for expected in ("Email", "Age", "Job level", "Monthly income", "Gender", "Exit date"):
        assert expected in text
    assert len(info.value.errors) == 6


def test_employee_hire_date_cannot_be_in_the_future():
    assert "Hire date can't be in the future" in make_employee(hire_date=date.today() + timedelta(days=1)).validate()


def test_employee_from_row_ignores_extra_columns_and_converts_values():
    row = {**dataclasses.asdict(make_employee()), "employee_id": 7, "created_at": "2026-01-01",
           "over_time": 1, "hire_date": "2021-04-01"}
    employee = Employee.from_row(row)
    assert employee.employee_id == 7
    assert employee.over_time is True
    assert employee.hire_date == date(2021, 4, 1)


def test_tenure_in_years():
    assert make_employee(hire_date=date(2020, 1, 1)).tenure_years(on=date(2025, 1, 1)) == 5.0


# -- Project ---------------------------------------------------------------

def test_project_rules():
    project = Project(project_name="Atlas Upgrade", department_id=1, start_date="2025-01-01")
    assert project.is_valid and project.is_active
    assert "A completed project needs an end date" in \
        Project(project_name="X", department_id=1, start_date=date(2025, 1, 1), status="Completed").validate()
    assert "End date can't be before the start date" in \
        Project(project_name="X", department_id=1, start_date=date(2025, 1, 1),
                end_date=date(2024, 1, 1)).validate()
    assert any("Status" in e for e in
               Project(project_name="X", department_id=1, start_date=date(2025, 1, 1), status="Done").validate())


def test_project_duration():
    project = Project(project_name="X", department_id=1, start_date=date(2025, 1, 1), end_date=date(2025, 1, 31))
    assert project.duration_days == 30


# -- PerformanceReview -----------------------------------------------------

def test_review_cycle_follows_the_date():
    assert make_review().review_cycle == "Mid-Year"
    assert make_review(review_date=date(2025, 12, 20)).review_cycle == "Year-End"
    assert cycle_for(date(2024, 7, 1)) == "Year-End"


def test_high_performer_needs_good_rating_and_score():
    assert make_review(performance_rating=4, review_score=75).high_performer
    assert not make_review(performance_rating=4, review_score=74.9).high_performer
    assert not make_review(performance_rating=3, review_score=90).high_performer


def test_review_rules():
    review = make_review(performance_rating=6, review_score=120, job_satisfaction=0,
                         review_date=date.today() + timedelta(days=5))
    errors = review.validate()
    assert any("Performance rating" in e for e in errors)
    assert any("Review score" in e for e in errors)
    assert any("Job satisfaction" in e for e in errors)
    assert "Review date can't be in the future" in errors


def test_review_decimals_from_mysql_become_floats():
    review = make_review(review_score=Decimal("81.5"), salary_hike_pct=Decimal("12.50"))
    assert review.review_score == 81.5 and isinstance(review.salary_hike_pct, float)
