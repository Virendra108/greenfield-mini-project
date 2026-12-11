"""Cached data loaders for the dashboard pages.

Warehouse queries over 200k reviews take 0.2-4 s, so their results are kept
for CACHE_TTL_SECONDS (st.cache_data). Every save in the app clears the
cache (services.data_changed), so the dashboards never show stale numbers
for longer than that.

Arguments must be hashable (str, int, tuples) for the cache key, which is
why the explorer filters are passed as tuples.
"""

import functools
from decimal import Decimal

import pandas as pd
import streamlit as st

from ui.services import CACHE_TTL_SECONDS, analytics, get_db

from greenfield.managers.insights_manager import InsightsManager, ReviewFilter


def insights() -> InsightsManager:
    return InsightsManager(get_db())


def numbers_as_floats(frame: pd.DataFrame) -> pd.DataFrame:
    """MySQL returns AVG/SUM as Decimal; charts and formatting want plain numbers."""
    frame = frame.copy()
    for column in frame.columns:
        values = frame[column].dropna()
        if frame[column].dtype == object and len(values) and values.map(lambda v: isinstance(v, Decimal)).all():
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def _cached(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        return numbers_as_floats(result) if isinstance(result, pd.DataFrame) else result

    return st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading data…")(wrapper)


@_cached
def filter_options() -> dict:
    return insights().filter_options()


@_cached
def kpis() -> dict:
    return analytics().kpis()


@_cached
def performance_by_year() -> pd.DataFrame:
    return insights().explore_reviews(ReviewFilter(), "Year").rename(columns={"group_value": "review_year"})


@_cached
def attrition_by_department() -> pd.DataFrame:
    return analytics().attrition_by_department()


@_cached
def salary_band_attrition() -> pd.DataFrame:
    return analytics().salary_band_attrition()


@_cached
def project_portfolio() -> pd.DataFrame:
    return insights().project_portfolio()


@_cached
def attrition_risk(risk_level: str | None, department: str | None, limit: int = 500) -> pd.DataFrame:
    return analytics().attrition_risk(risk_level=risk_level, department=department, limit=limit)


@_cached
def risk_summary() -> pd.DataFrame:
    return analytics().risk_summary()


@_cached
def hiring_cohorts(from_year: int) -> pd.DataFrame:
    return insights().hiring_cohorts(from_year)


@_cached
def department_scorecard(year: int) -> pd.DataFrame:
    return insights().department_scorecard(year)


@_cached
def department_metrics_by_year() -> pd.DataFrame:
    return insights().department_metrics_by_year()


@_cached
def workload() -> pd.DataFrame:
    return insights().workload()


@_cached
def top_performers(department: str | None, top_n: int) -> pd.DataFrame:
    return analytics().top_performers(department=department, top_n=top_n)


@_cached
def job_changes_by_year() -> pd.DataFrame:
    return insights().job_changes_by_year()


@_cached
def transfer_flows(year_from: int, year_to: int) -> pd.DataFrame:
    return insights().transfer_flows(year_from, year_to)


@_cached
def salary_trend(by: str) -> pd.DataFrame:
    return insights().salary_trend(by)


def make_filter(departments: tuple, years: tuple, project_ids: tuple, cycles: tuple, roles: tuple,
                ratings: tuple, high_only: bool) -> ReviewFilter:
    return ReviewFilter(departments=list(departments), year_from=years[0], year_to=years[1],
                        project_ids=list(project_ids), review_cycles=list(cycles), job_roles=list(roles),
                        min_rating=ratings[0], max_rating=ratings[1], high_performers_only=high_only)


@_cached
def explore(filter_args: tuple, group_by: str) -> pd.DataFrame:
    return insights().explore_reviews(make_filter(*filter_args), group_by)


@_cached
def review_rows(filter_args: tuple, limit: int = 500) -> pd.DataFrame:
    return insights().review_rows(make_filter(*filter_args), limit)
