"""Managers against a real MySQL: CRUD, SCD2 job change, fact refresh, analytics.

Opt-in like the other DB tests:

    $env:GF_RUN_DB_TESTS = "1"
    python -m pytest tests/integration/test_managers_db.py

Needs the ETL to have run once (any dataset). Unlike the ETL tests this one
does NOT wipe your data: it adds its own test employee / project / reviews
and deletes them again at the end.
"""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from greenfield.config import DatabaseSettings
from greenfield.database import DatabaseManager
from greenfield.managers import (
    AnalyticsManager, BusinessRuleError, EmployeeManager, ProjectManager, ReviewManager,
)
from greenfield.models import Employee, PerformanceReview, Project

pytestmark = pytest.mark.skipif(
    os.getenv("GF_RUN_DB_TESTS") != "1",
    reason="set GF_RUN_DB_TESTS=1 to run tests that write to MySQL",
)

TODAY = date.today()
TAG = uuid.uuid4().hex[:8]          # keeps test rows unique and easy to spot


@pytest.fixture(scope="module")
def db():
    DatabaseManager.reset()
    yield DatabaseManager(DatabaseSettings.from_env())
    DatabaseManager.reset()


@pytest.fixture(scope="module")
def managers(db):
    return EmployeeManager(db), ProjectManager(db), ReviewManager(db), AnalyticsManager(db)


def role_id(employees: EmployeeManager, department: str, role: str) -> int:
    return next(r["job_role_id"] for r in employees.job_roles()
                if r["department_name"] == department and r["job_role_name"] == role)


def test_pool_never_uses_more_than_four_connections(db):
    # 8 queries at once, each holding its connection for 0.3 s
    def connection_id(_):
        with db.transaction() as conn:
            conn.execute(text("SELECT SLEEP(0.3)"))
            return conn.execute(text("SELECT CONNECTION_ID()")).scalar()

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = set(pool.map(connection_id, range(8)))
    assert 1 <= len(ids) <= DatabaseManager.POOL_SIZE


def test_failed_transaction_leaves_nothing_behind(db):
    name = f"ZZ Rollback {TAG}"
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute(text("INSERT INTO departments (department_name) VALUES (:n)"), {"n": name})
            raise RuntimeError("stop")
    assert db.fetch_value("SELECT COUNT(*) FROM departments WHERE department_name = :n", {"n": name}) == 0


def test_employee_lifecycle_with_scd2(managers, db):
    employees, projects, reviews, analytics = managers
    sales_exec = role_id(employees, "Sales", "Sales Executive")
    scientist = role_id(employees, "Research & Development", "Research Scientist")
    sales_id = next(d["department_id"] for d in employees.departments() if d["department_name"] == "Sales")

    created = {"reviews": [], "project": None, "employee": None}
    try:
        # -- hire ---------------------------------------------------------------
        hire = Employee(first_name="Test", last_name=f"Person {TAG}", email=f"test.{TAG}@greenfield.test",
                        gender="Female", age=31, job_role_id=sales_exec, job_level=2,
                        monthly_income=5000, hire_date=TODAY - timedelta(days=400))
        person = employees.create(hire)
        created["employee"] = person.employee_id
        assert person.department_name == "Sales" and person.is_active

        versions = employees.warehouse_versions(person.employee_id)
        assert len(versions) == 1 and versions.iloc[0]["is_current"] == 1

        with pytest.raises(BusinessRuleError, match="already used"):
            employees.create(hire)                        # same email again

        # -- project + allocation rule ---------------------------------------------
        project = projects.create(Project(project_name=f"ZZ Test Project {TAG}", department_id=sales_id,
                                          start_date=TODAY - timedelta(days=380)))
        created["project"] = project.project_id
        projects.assign(person.employee_id, project.project_id, "Analyst", 60,
                        start_date=TODAY - timedelta(days=370))
        with pytest.raises(BusinessRuleError, match="over 100%"):
            projects.assign(person.employee_id, project.project_id, "Tester", 50,
                            start_date=TODAY - timedelta(days=300))
        assert projects.allocation(person.employee_id, TODAY) == 60

        # -- two reviews, then a back-dated transfer between them ---------------
        early = reviews.create(PerformanceReview(
            employee_id=person.employee_id, review_date=TODAY - timedelta(days=200), performance_rating=3,
            review_score=64, job_satisfaction=3, environment_satisfaction=3, project_id=project.project_id))
        late = reviews.create(PerformanceReview(
            employee_id=person.employee_id, review_date=TODAY - timedelta(days=60), performance_rating=4,
            review_score=82, job_satisfaction=4, environment_satisfaction=3))
        created["reviews"] += [early.review_id, late.review_id]
        assert late.high_performer and not early.high_performer

        moved = employees.change_job(person.employee_id, effective_date=TODAY - timedelta(days=100),
                                     job_role_id=scientist, monthly_income=5600)
        assert moved.department_name == "Research & Development"

        history = employees.job_history(person.employee_id)
        assert list(history["change_reason"]) == ["hire", "department_transfer"]

        versions = employees.warehouse_versions(person.employee_id)
        old, new = versions.iloc[0], versions.iloc[1]
        assert old["is_current"] == 0 and str(old["end_date"]) == str(TODAY - timedelta(days=101))
        assert new["is_current"] == 1 and new["employee_key"] != old["employee_key"]

        # the early review stays with Sales, the later one moved to the new version
        timeline = analytics.employee_timeline(person.employee_id)
        assert list(timeline["department_name"]) == ["Sales", "Research & Development"]
        assert list(timeline["employee_key"]) == [old["employee_key"], new["employee_key"]]

        # -- Type 1 change: rewritten on every version ------------------------------
        employees.update_profile(person.employee_id, last_name=f"Renamed {TAG}", city="Pune")
        names = db.fetch_all("SELECT DISTINCT full_name FROM gf_dw.dim_employee WHERE employee_id = :id",
                             {"id": person.employee_id})
        assert names == [{"full_name": f"Test Renamed {TAG}"}]

        # -- review edit is pushed to the fact table ----------------------------
        reviews.update(early.review_id, review_score=70.5)
        score = db.fetch_value("SELECT review_score FROM gf_dw.fact_performance_reviews WHERE review_id = :id",
                               {"id": early.review_id})
        assert float(score) == 70.5

        # -- leaving ------------------------------------------------------------------
        with pytest.raises(BusinessRuleError, match="deactivate"):
            employees.delete(person.employee_id)
        gone = employees.deactivate(person.employee_id, exit_date=TODAY)
        assert not gone.is_active or gone.exit_date == TODAY
        assert projects.allocation(person.employee_id, TODAY + timedelta(days=1)) == 0
        with pytest.raises(BusinessRuleError, match="left"):
            employees.change_job(person.employee_id, job_level=3)

        assert analytics.validate()["problems"].sum() == 0
    finally:
        # remove everything this test added, children first
        for review_id in created["reviews"]:
            reviews.delete(review_id)
        if created["employee"]:
            db.execute("DELETE FROM project_assignments WHERE employee_id = :id", {"id": created["employee"]})
            employees.delete(created["employee"])
        if created["project"]:
            projects.delete(created["project"])

    assert analytics.validate()["problems"].sum() == 0


def test_analytics_queries_return_data(managers):
    analytics = managers[3]
    kpis = analytics.kpis()
    assert kpis["employees"] > 0 and kpis["reviews"] > 0
    assert 0 <= kpis["attrition_pct"] <= 100

    for frame in (analytics.performance_yoy(), analytics.department_yoy(), analytics.top_performers(top_n=3),
                  analytics.attrition_by_department(), analytics.salary_band_attrition(),
                  analytics.attrition_risk(limit=20), analytics.risk_summary(),
                  analytics.project_performance(limit=5)):
        assert not frame.empty
    assert set(analytics.attrition_risk(risk_level="High", limit=50)["risk_level"]) <= {"High"}
