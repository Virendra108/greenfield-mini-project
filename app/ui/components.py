"""Small building blocks the pages share: headers, error messages, tables."""

from contextlib import contextmanager
from typing import Callable, Iterator

import pandas as pd
import streamlit as st

from ui.services import get_db

from greenfield.database import DatabaseError
from greenfield.managers import BusinessRuleError, NotFoundError
from greenfield.models import ValidationError


def page_header(title: str, caption: str) -> None:
    st.title(title)
    st.caption(caption)
    # message left by the previous run (see user_feedback)
    message = st.session_state.pop("flash_message", None)
    if message:
        st.success(message, icon=":material/check_circle:")


def require_database() -> None:
    """Stop the page with a clear message when MySQL can't be reached."""
    try:
        ok = get_db().ping()
    except (DatabaseError, RuntimeError) as err:
        ok, detail = False, str(err)
    else:
        detail = "MySQL did not answer."
    if not ok:
        st.error(
            "Can't connect to the database. Check that MySQL is running and that "
            "`.env` (or the Streamlit secrets) has the right DB_HOST, DB_PORT, DB_USER and DB_PASSWORD.\n\n"
            f"Details: {detail}")
        st.stop()


@contextmanager
def user_feedback(success: str | None = None, rerun: bool = False) -> Iterator[Callable[[str], None]]:
    """Show problems from the managers as friendly messages instead of tracebacks.

    with user_feedback("Employee saved", rerun=True) as done:
        person = employees().create(...)
        done(f"Employee #{person.employee_id} saved")   # optional, replaces the default text

    rerun=True reloads the page after a successful save (so tables and
    headers show the new values) and shows the success message at the top.
    """
    messages: list[str] = []
    try:
        yield messages.append
    except ValidationError as err:
        st.error("Please fix the following:\n" + "\n".join(f"- {e}" for e in err.errors))
    except (BusinessRuleError, NotFoundError) as err:
        st.warning(str(err))
    except DatabaseError as err:
        st.error(f"The database reported a problem: {err}")
    else:
        text = messages[-1] if messages else success
        if text and rerun:
            st.session_state["flash_message"] = text
            st.rerun()
        elif text:
            st.success(text)


def table_view(frame: pd.DataFrame, label: str = "Show data table", file_name: str | None = None) -> None:
    """The table twin of a chart: every value readable without hovering."""
    with st.expander(label):
        st.dataframe(frame, hide_index=True)
        if file_name:
            download_csv(frame, file_name)


def download_csv(frame: pd.DataFrame, file_name: str, label: str = "Download CSV") -> None:
    st.download_button(label, frame.to_csv(index=False).encode("utf-8"),
                       file_name=file_name, mime="text/csv", icon=":material/download:")


def compact_number(value: float | int | None) -> str:
    """1284 -> 1,284 ; 12900 -> 12.9K ; 4200000 -> 4.2M."""
    if value is None or pd.isna(value):
        return "–"
    value = float(value)
    for limit, suffix in ((1_000_000, "M"), (10_000, "K")):
        if abs(value) >= limit:
            return f"{value / (limit if suffix == 'M' else 1000):.1f}{suffix}"
    return f"{value:,.0f}" if value.is_integer() else f"{value:,.2f}"
