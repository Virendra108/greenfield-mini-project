"""Opens every Streamlit page against a real MySQL and checks nothing crashes,
and that each role only gets into the pages it may use.

Opt-in like the other DB tests. Nothing is clicked, so your data is not
changed; three test accounts are created and removed again.

    $env:GF_RUN_DB_TESTS = "1"
    python -m pytest tests/integration/test_app_pages.py
"""

import os
import time
import uuid
from pathlib import Path

import pytest

from greenfield.config import DatabaseSettings
from greenfield.database import DatabaseManager
from greenfield.etl import SqlScriptRunner
from greenfield.managers import UserManager
from greenfield.models import AppUser

pytestmark = pytest.mark.skipif(
    os.getenv("GF_RUN_DB_TESTS") != "1",
    reason="set GF_RUN_DB_TESTS=1 to run tests that use MySQL",
)

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
DEFAULT_PAGE_TITLE = "Executive overview"
TAG = uuid.uuid4().hex[:6]

PAGES = sorted(p.name for p in (APP / "pages").glob("*.py"))
DASHBOARDS = {"executive_overview.py", "workforce_insights.py", "department_analysis.py",
              "project_employee_analytics.py", "review_explorer.py"}
DATA_ENTRY = {"employees.py", "projects.py", "reviews.py"}
ADMIN_ONLY = {"data_quality.py", "users.py"}


@pytest.fixture(scope="module")
def accounts():
    DatabaseManager.reset()
    db = DatabaseManager(DatabaseSettings.from_env())
    users = UserManager(db)
    if not users.table_exists():
        SqlScriptRunner(db.settings).run_file(ROOT / "sql" / "oltp" / "11_create_app_users.sql")
    made = {}
    for role in ("admin", "hr", "viewer"):
        user = users.create(AppUser(username=f"test.page.{role}.{TAG}", full_name=f"Test {role}", role=role),
                            "Page-test-2025", must_change_password=False)
        made[role] = user.user_id
    yield made
    db.execute(f"DELETE FROM {db.oltp}.app_users WHERE username LIKE :p", {"p": f"test.page.%.{TAG}"})
    DatabaseManager.reset()


def open_as(path: Path, user_id: int | None):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(path), default_timeout=120)
    if user_id is not None:
        app.session_state["auth_user_id"] = user_id
        app.session_state["auth_last_seen"] = time.time()
    app.run()
    return app


def refused(app) -> bool:
    return any("doesn't have access" in e.value or "sign in" in e.value.lower()
               for e in [*app.error, *app.warning])


@pytest.mark.parametrize("page", PAGES)
def test_page_runs_for_an_admin(accounts, page):
    app = open_as(APP / "pages" / page, accounts["admin"])
    assert not app.exception, app.exception
    assert not refused(app)


@pytest.mark.parametrize("page", sorted(DATA_ENTRY | ADMIN_ONLY))
def test_viewer_is_kept_out_of_data_entry_and_admin_pages(accounts, page):
    app = open_as(APP / "pages" / page, accounts["viewer"])
    assert not app.exception, app.exception
    assert refused(app)


@pytest.mark.parametrize("page", sorted(ADMIN_ONLY))
def test_hr_is_kept_out_of_admin_pages(accounts, page):
    assert refused(open_as(APP / "pages" / page, accounts["hr"]))


def test_hr_can_enter_data_and_see_dashboards(accounts):
    for page in sorted(DATA_ENTRY) + ["executive_overview.py"]:
        app = open_as(APP / "pages" / page, accounts["hr"])
        assert not app.exception and not refused(app), page


def test_pages_refuse_anyone_not_signed_in():
    app = open_as(APP / "pages" / "executive_overview.py", None)
    assert refused(app)


def test_main_app_asks_for_sign_in_first(accounts):
    app = open_as(APP / "streamlit_app.py", None)
    assert not app.exception, app.exception
    assert any(t.value == "Greenfield HR Analytics" for t in app.title)
    assert [t.label for t in app.text_input] == ["Username", "Password"]


def test_main_app_opens_the_default_page_when_signed_in(accounts):
    app = open_as(APP / "streamlit_app.py", accounts["viewer"])
    assert not app.exception, app.exception
    assert any(DEFAULT_PAGE_TITLE in t.value for t in app.title)
