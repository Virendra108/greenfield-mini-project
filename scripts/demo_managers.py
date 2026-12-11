"""Walk through the Python application layer from the command line.

Usage (from the project root, after run_etl.py):
    python scripts/demo_managers.py              # read-only: KPIs, lookups, analytics
    python scripts/demo_managers.py --scd2-demo  # also hire, transfer and remove a demo employee

The SCD2 demo deletes everything it creates, so your data is unchanged afterwards.
"""

import argparse
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

# scripts/ is not part of the package, so point Python at src/ to import greenfield
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from greenfield.database import DatabaseError, DatabaseManager  # noqa: E402
from greenfield.managers import (  # noqa: E402
    AnalyticsManager, BusinessRuleError, EmployeeManager, NotFoundError, ReviewManager,
)
from greenfield.models import Employee, PerformanceReview, ValidationError  # noqa: E402


def show(title: str, frame) -> None:
    print(f"\n=== {title}")
    print(frame.to_string(index=False) if len(frame) else "(no rows)")


def read_only_tour(employees: EmployeeManager, analytics: AnalyticsManager) -> None:
    print("\n=== KPIs")
    for key, value in analytics.kpis().items():
        print(f"  {key:<24} {value}")

    print(f"\n=== Employees: {employees.count():,} in total, {employees.count(active_only=True):,} active")
    for person in employees.search(search="smith", active_only=True, limit=3):
        print(f"  #{person.employee_id} {person.full_name:<22} {person.department_name:<24} "
              f"{person.job_role_name:<25} level {person.job_level}, {person.tenure_years()} yrs")

    show("Attrition by department", analytics.attrition_by_department())
    show("Top 3 performers per department", analytics.top_performers(top_n=3))
    show("Weakest 5 projects", analytics.project_performance(limit=5))


def scd2_demo(employees: EmployeeManager, reviews: ReviewManager, analytics: AnalyticsManager) -> None:
    roles = {(r["department_name"], r["job_role_name"]): r["job_role_id"] for r in employees.job_roles()}
    tag = uuid.uuid4().hex[:6]
    today = date.today()

    person = employees.create(Employee(
        first_name="Demo", last_name=f"Employee {tag}", email=f"demo.{tag}@greenfield.test",
        gender="Male", age=30, job_role_id=roles[("Sales", "Sales Executive")], job_level=2,
        monthly_income=5200, hire_date=today - timedelta(days=365)))
    print(f"\n=== Hired #{person.employee_id} {person.full_name} into {person.department_name}")
    review_ids = []
    try:
        review_ids.append(reviews.create(PerformanceReview(
            employee_id=person.employee_id, review_date=today - timedelta(days=150), performance_rating=3,
            review_score=66, job_satisfaction=3, environment_satisfaction=3)).review_id)

        employees.change_job(person.employee_id, effective_date=today - timedelta(days=90),
                             job_role_id=roles[("Research & Development", "Research Scientist")],
                             monthly_income=5800)
        review_ids.append(reviews.create(PerformanceReview(
            employee_id=person.employee_id, review_date=today - timedelta(days=30), performance_rating=4,
            review_score=84, job_satisfaction=4, environment_satisfaction=4)).review_id)

        show("OLTP job history", employees.job_history(person.employee_id))
        show("dim_employee versions (SCD Type 2)", employees.warehouse_versions(person.employee_id))
        show("Reviews with the version valid on each date", analytics.employee_timeline(person.employee_id))
    finally:
        for review_id in review_ids:
            reviews.delete(review_id)
        employees.delete(person.employee_id)
        print(f"\nDemo employee #{person.employee_id} and their reviews removed again.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Demo of the Greenfield manager classes.")
    parser.add_argument("--scd2-demo", action="store_true", help="hire, transfer and remove a demo employee")
    args = parser.parse_args()

    try:
        db = DatabaseManager()
        employees, reviews, analytics = EmployeeManager(db), ReviewManager(db), AnalyticsManager(db)
        read_only_tour(employees, analytics)
        if args.scd2_demo:
            scd2_demo(employees, reviews, analytics)
        checks = analytics.validate()
        print(f"\nData quality: {int(checks['problems'].sum())} problem row(s) in {len(checks)} checks")
    except (ValidationError, BusinessRuleError, NotFoundError) as err:
        print(f"\nNot allowed: {err}")
        return 1
    except (DatabaseError, RuntimeError) as err:
        print(f"\nDatabase problem: {err}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
