"""ReviewFilter turns the explorer's filter row into safe SQL (no database needed)."""

import pytest

from greenfield.managers.insights_manager import GROUP_BY_OPTIONS, InsightsManager, ReviewFilter


class NoDatabase:
    oltp, dw = "gf_oltp", "gf_dw"

    def __getattr__(self, name):
        raise AssertionError(f"database was used: {name}")


def test_empty_filter_selects_everything():
    where, params = ReviewFilter().to_sql()
    assert where.strip() == "WHERE 1 = 1"
    assert params == {}


def test_lists_become_bound_parameters():
    where, params = ReviewFilter(departments=["Sales", "Human Resources"], project_ids=[7],
                                 review_cycles=["Year-End"], year_from=2023, year_to=2025).to_sql()
    assert "dep.department_name IN (:dept0, :dept1)" in where
    assert "p.project_id IN (:proj0)" in where
    assert "dt.year_number >= :year_from" in where and "dt.year_number <= :year_to" in where
    assert params == {"dept0": "Sales", "dept1": "Human Resources", "proj0": 7,
                      "cycle0": "Year-End", "year_from": 2023, "year_to": 2025}


def test_values_never_end_up_in_the_sql_text():
    sneaky = "Sales') OR 1=1 --"
    where, params = ReviewFilter(departments=[sneaky], job_roles=[sneaky]).to_sql()
    assert sneaky not in where
    assert params["dept0"] == sneaky and params["role0"] == sneaky


def test_rating_range_and_high_performers():
    where, params = ReviewFilter(min_rating=4, max_rating=5, high_performers_only=True).to_sql()
    assert "f.performance_rating BETWEEN :min_rating AND :max_rating" in where
    assert "f.review_score >= 75" in where
    assert (params["min_rating"], params["max_rating"]) == (4, 5)
    # the full 1-5 range adds no condition
    assert "BETWEEN" not in ReviewFilter(min_rating=1, max_rating=5).to_sql()[0]


def test_unknown_group_is_refused_before_querying():
    with pytest.raises(ValueError, match="group_by"):
        InsightsManager(db=NoDatabase()).explore_reviews(ReviewFilter(), "employee_id; DROP TABLE x")
    assert "Department" in GROUP_BY_OPTIONS and "Year" in GROUP_BY_OPTIONS
