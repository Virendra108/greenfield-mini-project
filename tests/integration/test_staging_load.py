"""End-to-end staging load against a real MySQL server.

These tests EMPTY the gf_staging tables, so they only run when asked:

    $env:GF_RUN_DB_TESTS = "1"
    python -m pytest tests/integration

Needs: .env filled in, sql/00 and sql/staging/01 already run.
"""

import os

import pytest
from sqlalchemy import text

from greenfield.config import DatabaseSettings
from greenfield.ingestion import StagingLoader
from greenfield.synthesis import DataSynthesizer, SynthesisConfig

pytestmark = pytest.mark.skipif(
    os.getenv("GF_RUN_DB_TESTS") != "1",
    reason="set GF_RUN_DB_TESTS=1 to run tests that write to MySQL",
)


@pytest.fixture(scope="module")
def small_dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("processed")
    synthesizer = DataSynthesizer(SynthesisConfig(target_rows=500, seed=5, output_dir=out))
    data = synthesizer.run()
    synthesizer.save(data)
    return out, data


@pytest.fixture(scope="module")
def loaded(small_dataset):
    out, data = small_dataset
    loader = StagingLoader(DatabaseSettings.from_env(), csv_dir=out)
    return loader, loader.load_all(), data


def test_row_counts_match_csv(loaded):
    _, results, data = loaded
    assert all(r.ok for r in results)
    counts = {r.table: r.table_rows for r in results}
    assert counts["stg_employees"] == len(data["employees"])
    assert counts["stg_performance_reviews"] == len(data["performance_reviews"])


def test_reload_does_not_double_rows(loaded):
    loader, first, _ = loaded
    second = loader.load_all(only=["projects.csv"])
    assert second[0].table_rows == next(r for r in first if r.table == "stg_projects").table_rows


def test_raw_values_arrive_unchanged(loaded):
    loader, _, data = loaded
    with loader._engine.connect() as conn:
        # NoiseInjector upper-cases some departments and adds a trailing space
        messy_depts = conn.execute(text(
            "SELECT COUNT(*) FROM stg_employees WHERE department <> TRIM(department)"
        )).scalar_one()
        duplicates = conn.execute(text(
            "SELECT COUNT(*) - COUNT(DISTINCT employee_id) FROM stg_employees"
        )).scalar_one()
        blank_exits = conn.execute(text(
            "SELECT COUNT(*) FROM stg_employees WHERE exit_date IS NULL"
        )).scalar_one()

    expected_messy = (data["employees"]["department"].str.strip() != data["employees"]["department"]).sum()
    assert messy_depts == expected_messy
    assert duplicates == data["employees"]["employee_id"].duplicated().sum()
    assert blank_exits == data["employees"]["exit_date"].isna().sum()
