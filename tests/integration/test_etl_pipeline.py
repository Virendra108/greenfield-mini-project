"""End-to-end ETL test, including a real SCD Type 2 change.

These tests EMPTY gf_staging, gf_oltp and gf_dw tables, so they only run when asked:

    $env:GF_RUN_DB_TESTS = "1"
    python -m pytest tests/integration

Needs: .env filled in and sql 00-03 already run. Reload your own data
afterwards (load_staging.py + run_etl.py).
"""

import os

import pytest

from greenfield.config import DatabaseSettings
from greenfield.etl import EtlPipeline, SqlScriptRunner
from greenfield.ingestion import StagingLoader
from greenfield.synthesis import DataSynthesizer, SynthesisConfig

pytestmark = pytest.mark.skipif(
    os.getenv("GF_RUN_DB_TESTS") != "1",
    reason="set GF_RUN_DB_TESTS=1 to run tests that write to MySQL",
)

TRANSFER_DATE = "2026-02-01"


@pytest.fixture(scope="module")
def runner():
    return SqlScriptRunner(DatabaseSettings.from_env())


@pytest.fixture(scope="module")
def pipeline(runner, tmp_path_factory):
    out = tmp_path_factory.mktemp("processed")
    synthesizer = DataSynthesizer(SynthesisConfig(target_rows=800, seed=9, output_dir=out))
    synthesizer.save(synthesizer.run())
    StagingLoader(runner.settings, csv_dir=out).load_all()

    etl = EtlPipeline(runner)
    etl.install_procedures()
    return etl


def query(runner, sql):
    return runner.run_statements([sql])[-1]


def test_full_run_passes_all_checks(pipeline):
    # run() reloads OLTP and rebuilds the warehouse, so whatever was in the
    # tables before (e.g. the full 100k load) must not leak into the result
    report = pipeline.run()
    assert report.ok, report.checks


def test_second_run_adds_nothing(pipeline, runner):
    before = query(runner, "SELECT COUNT(*) AS n FROM gf_dw.dim_employee")["n"][0]
    report = pipeline.run(skip_oltp=True)
    after = query(runner, "SELECT COUNT(*) AS n FROM gf_dw.dim_employee")["n"][0]
    assert report.ok
    assert before == after


def test_department_transfer_creates_new_scd2_version(pipeline, runner):
    # someone still employed whose current job started before the transfer date
    person = query(runner, f"""
        SELECT e.employee_id, h.history_id, r.department_id
        FROM gf_oltp.employees e
        JOIN gf_oltp.employee_role_history h ON h.employee_id = e.employee_id AND h.valid_to IS NULL
        JOIN gf_oltp.job_roles r ON r.job_role_id = e.job_role_id
        WHERE e.exit_date IS NULL AND h.valid_from < '{TRANSFER_DATE}'
        ORDER BY e.employee_id LIMIT 1
    """).iloc[0]
    emp_id = int(person["employee_id"])
    new_role = query(runner, f"""
        SELECT job_role_id, department_id FROM gf_oltp.job_roles
        WHERE department_id <> {int(person['department_id'])} AND job_role_name <> 'Manager'
        ORDER BY job_role_id LIMIT 1
    """).iloc[0]
    old_row = query(runner, f"""
        SELECT employee_key, department_name FROM gf_dw.dim_employee
        WHERE employee_id = {emp_id} AND is_current = 1
    """).iloc[0]

    # what the app will do on a transfer: close the old job, open the new one
    runner.run_statements([
        f"UPDATE gf_oltp.employee_role_history SET valid_to = DATE '{TRANSFER_DATE}' - INTERVAL 1 DAY "
        f"WHERE history_id = {int(person['history_id'])}",
        f"INSERT INTO gf_oltp.employee_role_history "
        f"(employee_id, job_role_id, job_level, monthly_income, valid_from, change_reason) "
        f"SELECT employee_id, {int(new_role['job_role_id'])}, job_level, monthly_income, "
        f"DATE '{TRANSFER_DATE}', 'department_transfer' FROM gf_oltp.employees WHERE employee_id = {emp_id}",
        f"UPDATE gf_oltp.employees SET job_role_id = {int(new_role['job_role_id'])} WHERE employee_id = {emp_id}",
    ])
    result = pipeline.refresh_employee(emp_id).tables[-1].iloc[0]
    assert result["versions_closed"] == 1
    assert result["versions_added"] == 1

    versions = query(runner, f"""
        SELECT employee_key, department_name, start_date, end_date, is_current
        FROM gf_dw.dim_employee WHERE employee_id = {emp_id} ORDER BY start_date
    """)
    old, new = versions.iloc[-2], versions.iloc[-1]
    assert old["employee_key"] == old_row["employee_key"]
    assert str(old["end_date"]) == "2026-01-31" and old["is_current"] == 0
    assert str(new["start_date"]) == TRANSFER_DATE and new["is_current"] == 1
    assert new["employee_key"] != old["employee_key"]
    assert new["department_name"] != old_row["department_name"]

    # a review after the transfer lands on the new version and department;
    # older reviews keep pointing at the old one
    runner.run_statements([
        f"INSERT INTO gf_oltp.performance_reviews (employee_id, review_date, review_cycle, "
        f"performance_rating, review_score, job_satisfaction, environment_satisfaction) "
        f"VALUES ({emp_id}, '2026-03-15', 'Mid-Year', 4, 80, 3, 3)",
    ])
    runner.call("gf_dw.sp_load_fact_performance_reviews")
    facts = query(runner, f"""
        SELECT f.employee_key, d.department_name, dt.full_date
        FROM gf_dw.fact_performance_reviews f
        JOIN gf_dw.dim_employee e ON e.employee_key = f.employee_key
        JOIN gf_dw.dim_department d ON d.department_key = f.department_key
        JOIN gf_dw.dim_date dt ON dt.date_key = f.review_date_key
        WHERE e.employee_id = {emp_id} ORDER BY dt.full_date
    """)
    latest = facts.iloc[-1]
    assert latest["employee_key"] == new["employee_key"]
    assert latest["department_name"] == new["department_name"]
    assert (facts.iloc[:-1]["employee_key"] != new["employee_key"]).all()

    assert pipeline.validate()["problems"].sum() == 0
