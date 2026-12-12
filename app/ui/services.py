"""Shared objects for all pages: the database pool and the manager classes.

st.cache_resource keeps one DatabaseManager for the whole Streamlit server
(every browser tab and every rerun reuses the same pool of 4 connections).
The managers themselves are tiny wrappers, so they are simply created on use.
"""

import sys
from pathlib import Path

# make the greenfield package importable when the app is started with
# "streamlit run app/streamlit_app.py" from the project root
SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import streamlit as st  # noqa: E402

from greenfield.database import DatabaseManager  # noqa: E402
from greenfield.managers import (  # noqa: E402
    AnalyticsManager, EmployeeManager, ProjectManager, ReviewManager, UserManager,
)

# dashboards may show data up to 10 minutes old; saving anything in the app
# clears the cache straight away (see data_changed)
CACHE_TTL_SECONDS = 600


@st.cache_resource(show_spinner="Connecting to MySQL...")
def get_db() -> DatabaseManager:
    return DatabaseManager()


def employees() -> EmployeeManager:
    return EmployeeManager(get_db())


def projects() -> ProjectManager:
    return ProjectManager(get_db())


def reviews() -> ReviewManager:
    return ReviewManager(get_db())


def analytics() -> AnalyticsManager:
    return AnalyticsManager(get_db())


def users() -> UserManager:
    return UserManager(get_db())


@st.cache_data(ttl=30, show_spinner=False)
def has_accounts() -> bool:
    """False until the first admin has been created (scripts/create_user.py)."""
    manager = users()
    return manager.table_exists() and manager.count() > 0


def data_changed() -> None:
    """Call after any save so every page reads fresh numbers."""
    st.cache_data.clear()


# -- cached lookups used by the forms ------------------------------------------

@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def departments() -> list[dict]:
    return employees().departments()


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def job_roles(department_id: int | None = None) -> list[dict]:
    return employees().job_roles(department_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def open_projects() -> list[dict]:
    """Projects people can still join or be reviewed on."""
    return [{"project_id": p.project_id, "project_name": p.project_name, "status": p.status}
            for p in projects().search(limit=1000) if p.status != "Completed"]
