"""Checks on the synthetic dataset, run on a small sample so they stay fast."""

import pandas as pd
import pytest

from greenfield.synthesis import DataSynthesizer, SynthesisConfig
from greenfield.synthesis.base_loader import BaseDatasetLoader

ROWS = 3000


@pytest.fixture(scope="module")
def synth():
    synthesizer = DataSynthesizer(SynthesisConfig(target_rows=ROWS, seed=11))
    data = synthesizer.run()
    return synthesizer, data


@pytest.fixture(scope="module")
def employees(synth):
    return synth[0].clean_employees


@pytest.fixture(scope="module")
def history(synth):
    return synth[1]["employee_history"]


def test_column_names_are_snake_case():
    assert BaseDatasetLoader._to_snake_case("YearsAtCompany") == "years_at_company"
    assert BaseDatasetLoader._to_snake_case("Over18") == "over18"


def test_config_rejects_bad_values():
    with pytest.raises(ValueError):
        SynthesisConfig(target_rows=0)
    with pytest.raises(ValueError):
        SynthesisConfig(history_share=1.5)


def test_employee_count_and_unique_keys(employees):
    assert len(employees) == ROWS
    assert employees["employee_id"].is_unique
    assert employees["email"].is_unique


def test_employee_dates_make_sense(employees):
    leavers = employees["attrition"] == "Yes"
    assert employees.loc[leavers, "exit_date"].notna().all()
    assert employees.loc[~leavers, "exit_date"].isna().all()
    assert (employees["hire_date"] < employees["exit_date"].fillna(pd.Timestamp.max)).all()


def test_income_inside_level_band(employees):
    bands = employees.groupby("job_level")["monthly_income"].agg(["min", "max"])
    # IBM bands: level 1 tops out under 5k, level 5 starts above 18k
    assert bands.loc[1, "max"] < 5000
    assert bands.loc[5, "min"] > 18000


def test_noisy_file_has_duplicates(synth, employees):
    messy = synth[1]["employees"]
    assert len(messy) > len(employees)
    assert messy["employee_id"].duplicated().any()


def test_every_employee_has_exactly_one_open_version(history, employees):
    assert set(history["employee_id"]) == set(employees["employee_id"])
    open_rows = history[history["valid_to"].isna()]
    assert open_rows["employee_id"].is_unique
    assert len(open_rows) == len(employees)


def test_some_employees_have_scd2_history(history):
    versions = history.groupby("employee_id").size()
    changed_share = (versions > 1).mean()
    assert 0.10 < changed_share < 0.25
    assert versions.max() <= 4


def test_versions_are_back_to_back(history):
    h = history.sort_values(["employee_id", "valid_from"])
    next_start = h.groupby("employee_id")["valid_from"].shift(-1)
    closed = h["valid_to"].notna()
    # each closed version ends the day before the next one starts: no gaps, no overlap
    assert (h.loc[closed, "valid_to"] == next_start[closed] - pd.Timedelta(days=1)).all()
    assert (h["valid_to"].isna() | (h["valid_to"] >= h["valid_from"])).all()


def test_latest_version_matches_current_snapshot(history, employees):
    latest = history[history["valid_to"].isna()].set_index("employee_id")
    current = employees.set_index("employee_id").loc[latest.index]
    for col in ("department", "job_role", "job_level", "monthly_income"):
        assert (latest[col] == current[col]).all(), col


def test_first_version_starts_on_hire_date(history, employees):
    first = history.sort_values("valid_from").groupby("employee_id").first()
    hired = employees.set_index("employee_id")["hire_date"]
    assert (first["valid_from"] == hired.loc[first.index]).all()
    assert (first["change_reason"] == "hire").all()


def test_roles_always_belong_to_department(history, synth):
    base = BaseDatasetLoader(synth[0].config.raw_csv).load()
    valid_pairs = set(zip(base["department"], base["job_role"]))
    assert set(zip(history["department"], history["job_role"])) <= valid_pairs


def test_allocation_never_exceeds_100(synth):
    assignments = synth[1]["project_assignments"]
    assert assignments["allocation_pct"].between(1, 100).all()
    assert assignments.groupby("employee_id")["allocation_pct"].sum().max() <= 100
    has_end = assignments["end_date"].notna()
    assert (assignments.loc[has_end, "start_date"] <= assignments.loc[has_end, "end_date"]).all()


def test_projects_have_unique_names(synth):
    assert synth[1]["projects"]["project_name"].is_unique


def test_reviews_fall_inside_employment(synth, employees):
    reviews = synth[1]["performance_reviews"].merge(
        employees[["employee_id", "hire_date", "exit_date"]], on="employee_id"
    )
    last_day = reviews["exit_date"].fillna(pd.Timestamp(synth[0].config.snapshot_date))
    assert (reviews["review_date"] > reviews["hire_date"]).all()
    assert (reviews["review_date"] <= last_day).all()
    assert reviews["performance_rating"].between(1, 5).all()
    assert reviews["review_score"].between(0, 100).all()


def test_review_projects_belong_to_the_employee(synth):
    reviews = synth[1]["performance_reviews"].dropna(subset=["project_id"])
    pairs = set(zip(synth[1]["project_assignments"]["employee_id"], synth[1]["project_assignments"]["project_id"]))
    assert all((e, p) in pairs for e, p in zip(reviews["employee_id"], reviews["project_id"]))
