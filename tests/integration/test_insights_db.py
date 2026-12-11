"""InsightsManager queries against a real MySQL.

Opt-in like the other DB tests (read-only, your data is not changed):

    $env:GF_RUN_DB_TESTS = "1"
    python -m pytest tests/integration/test_insights_db.py

Needs the ETL to have run once.
"""

import os

import pytest

from greenfield.config import DatabaseSettings
from greenfield.database import DatabaseManager
from greenfield.managers.insights_manager import InsightsManager, ReviewFilter

pytestmark = pytest.mark.skipif(
    os.getenv("GF_RUN_DB_TESTS") != "1",
    reason="set GF_RUN_DB_TESTS=1 to run tests that use MySQL",
)


@pytest.fixture(scope="module")
def insights():
    DatabaseManager.reset()
    yield InsightsManager(DatabaseManager(DatabaseSettings.from_env()))
    DatabaseManager.reset()


def test_scorecard_has_one_ranked_row_per_department(insights):
    options = insights.filter_options()
    scorecard = insights.department_scorecard(max(options["years"]))
    assert sorted(scorecard["department_name"]) == options["departments"]
    assert scorecard["overall_rank"].min() == 1


def test_explorer_groups_add_up_to_the_same_total(insights):
    by_year = insights.explore_reviews(ReviewFilter(), "Year")["reviews"].sum()
    by_department = insights.explore_reviews(ReviewFilter(), "Department")["reviews"].sum()
    assert by_year == by_department > 0


def test_explorer_filters_narrow_the_result(insights):
    options = insights.filter_options()
    everything = insights.explore_reviews(ReviewFilter(), "Department")["reviews"].sum()
    one_dept = insights.explore_reviews(ReviewFilter(departments=[options["departments"][0]]), "Department")
    assert list(one_dept["group_value"]) == [options["departments"][0]]
    assert one_dept["reviews"].sum() < everything
    high = insights.explore_reviews(ReviewFilter(high_performers_only=True), "Rating")
    assert set(high["group_value"]) <= {4, 5}
    rows = insights.review_rows(ReviewFilter(min_rating=5, max_rating=5), limit=20)
    assert len(rows) <= 20 and set(rows["performance_rating"]) <= {5}


def test_other_dashboard_queries_return_data(insights):
    for frame in (insights.department_metrics_by_year(), insights.hiring_cohorts(2000),
                  insights.project_portfolio(), insights.workload(), insights.job_changes_by_year(),
                  insights.transfer_flows(), insights.salary_trend("department"),
                  insights.salary_trend("job_role")):
        assert not frame.empty
    portfolio = insights.project_portfolio()
    assert set(portfolio["health"]) <= {"Healthy", "Watch", "At risk", "No reviews yet"}
