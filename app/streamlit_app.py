"""Greenfield HR analytics – Streamlit entry point.

Run from the project root:
    streamlit run app/streamlit_app.py

This file only sets up the page and the navigation; every page lives in
app/pages/ and talks to MySQL through the manager classes in src/greenfield.
"""

import sys
from pathlib import Path

# pages import "ui.*" (app/) and "greenfield.*" (src/)
APP_DIR = Path(__file__).resolve().parent
for folder in (APP_DIR, APP_DIR.parent / "src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import streamlit as st  # noqa: E402

from ui.components import require_database  # noqa: E402

st.set_page_config(page_title="Greenfield HR Analytics", page_icon=":material/groups:", layout="wide")

require_database()

pages = {
    "Dashboards": [
        st.Page("pages/executive_overview.py", title="Executive overview",
                icon=":material/insights:", default=True),
        st.Page("pages/workforce_insights.py", title="Workforce insights", icon=":material/groups:"),
        st.Page("pages/department_analysis.py", title="Department analysis", icon=":material/apartment:"),
        st.Page("pages/project_employee_analytics.py", title="Projects & employees",
                icon=":material/work_history:"),
        st.Page("pages/review_explorer.py", title="Review explorer", icon=":material/filter_alt:"),
    ],
    "Data entry": [
        st.Page("pages/employees.py", title="Employees", icon=":material/badge:"),
        st.Page("pages/projects.py", title="Projects", icon=":material/folder_open:"),
        st.Page("pages/reviews.py", title="Reviews", icon=":material/rate_review:"),
    ],
    "Admin": [
        st.Page("pages/data_quality.py", title="Data quality & refresh", icon=":material/fact_check:"),
    ],
}

with st.sidebar:
    st.markdown("**Greenfield HR Analytics**")
    st.caption("OLTP: gf_oltp · Warehouse: gf_dw")

st.navigation(pages).run()
