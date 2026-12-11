"""Opens every Streamlit page against a real MySQL and checks nothing crashes.

Opt-in like the other DB tests. Nothing is clicked, so your data is not
changed:

    $env:GF_RUN_DB_TESTS = "1"
    python -m pytest tests/integration/test_app_pages.py
"""

import os
from pathlib import Path

import pytest

from greenfield.database import DatabaseManager

pytestmark = pytest.mark.skipif(
    os.getenv("GF_RUN_DB_TESTS") != "1",
    reason="set GF_RUN_DB_TESTS=1 to run tests that use MySQL",
)

APP = Path(__file__).resolve().parents[2] / "app"
DEFAULT_PAGE_TITLE = "Executive overview"


@pytest.mark.parametrize("page", sorted(p.name for p in (APP / "pages").glob("*.py")))
def test_page_runs_without_errors(page):
    from streamlit.testing.v1 import AppTest

    DatabaseManager.reset()
    app = AppTest.from_file(str(APP / "pages" / page), default_timeout=120)
    app.run()
    assert not app.exception, app.exception


def test_main_app_opens_the_default_page():
    from streamlit.testing.v1 import AppTest

    DatabaseManager.reset()
    app = AppTest.from_file(str(APP / "streamlit_app.py"), default_timeout=120)
    app.run()
    assert not app.exception, app.exception
    assert any(DEFAULT_PAGE_TITLE in t.value for t in app.title)
