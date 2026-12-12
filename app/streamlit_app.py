"""Greenfield HR analytics – Streamlit entry point.

Run from the project root:
    streamlit run app/streamlit_app.py

This file sets up the page, signs the user in and builds the menu for their
role; every page lives in app/pages/ and talks to MySQL through the manager
classes in src/greenfield. Each page checks the role again itself
(ui.auth.require), so a hidden page can't be opened by typing its address.
"""

import sys
from pathlib import Path

# pages import "ui.*" (app/) and "greenfield.*" (src/)
APP_DIR = Path(__file__).resolve().parent
for folder in (APP_DIR, APP_DIR.parent / "src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import streamlit as st  # noqa: E402

from ui import services  # noqa: E402
from ui.auth import current_user, login_page, sign_out  # noqa: E402
from ui.components import require_database  # noqa: E402

from greenfield.auth import ADMIN_TOOLS, EDIT_DATA, MANAGE_USERS, VIEW_DASHBOARDS, can  # noqa: E402

st.set_page_config(page_title="Greenfield HR Analytics", page_icon=":material/groups:", layout="wide")

require_database()

if not services.has_accounts():
    st.title("Greenfield HR Analytics")
    st.info("No user accounts yet. Create the first administrator from the project folder:\n\n"
            "```\npython scripts/create_user.py --username admin --full-name \"Your Name\" --role admin\n```\n\n"
            "then reload this page.")
    st.stop()

user = current_user()
if user is None:
    st.navigation([st.Page(login_page, title="Sign in", icon=":material/login:")], position="hidden").run()
    st.stop()

with st.sidebar:
    st.markdown("**Greenfield HR Analytics**")
    st.caption(f"Signed in as **{user.full_name}** · {user.role_label}")
    if st.button("Sign out", icon=":material/logout:"):
        sign_out("You have been signed out.")
        st.rerun()

account = st.Page("pages/account.py", title="My account", icon=":material/manage_accounts:")

if user.must_change_password:
    # a password chosen by an admin has to be replaced before anything else
    st.navigation([account], position="hidden").run()
    st.stop()

SECTIONS = {
    "Dashboards": (VIEW_DASHBOARDS, [
        st.Page("pages/executive_overview.py", title="Executive overview",
                icon=":material/insights:", default=True),
        st.Page("pages/workforce_insights.py", title="Workforce insights", icon=":material/groups:"),
        st.Page("pages/department_analysis.py", title="Department analysis", icon=":material/apartment:"),
        st.Page("pages/project_employee_analytics.py", title="Projects & employees",
                icon=":material/work_history:"),
        st.Page("pages/review_explorer.py", title="Review explorer", icon=":material/filter_alt:"),
    ]),
    "Data entry": (EDIT_DATA, [
        st.Page("pages/employees.py", title="Employees", icon=":material/badge:"),
        st.Page("pages/projects.py", title="Projects", icon=":material/folder_open:"),
        st.Page("pages/reviews.py", title="Reviews", icon=":material/rate_review:"),
    ]),
    "Admin": (ADMIN_TOOLS, [
        st.Page("pages/data_quality.py", title="Data quality & refresh", icon=":material/fact_check:"),
    ]),
}

pages = {section: entries for section, (permission, entries) in SECTIONS.items() if can(user.role, permission)}
if can(user.role, MANAGE_USERS):
    pages["Admin"] = [*pages.get("Admin", []),
                      st.Page("pages/users.py", title="Users & roles", icon=":material/admin_panel_settings:")]
pages["Account"] = [account]

st.navigation(pages).run()
