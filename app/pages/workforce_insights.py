"""Workforce insights: who might leave, and how each hiring year has held up."""

import streamlit as st

from ui import charts, dashboard_data as data
from ui.auth import require
from ui.components import download_csv, page_header, table_view

from greenfield.auth import VIEW_DASHBOARDS

require(VIEW_DASHBOARDS)

page_header("Workforce insights",
            "Attrition risk of the people still here, and how each hiring cohort has developed.")

options = data.filter_options()
department = st.selectbox("Department", ["All departments", *options["departments"]])
dept_filter = None if department == "All departments" else department

# -- employee risk --------------------------------------------------------------
st.subheader("Employee risk")
st.caption("Risk points come from each active employee's latest review: low job or environment "
           "satisfaction, a salary hike under 13%, a rating of 2 or less, and job level 1. "
           "3+ points = High, 2 = Medium.")

summary = data.risk_summary()
if dept_filter:
    summary = summary[summary["department_name"] == dept_filter]
counts = summary.groupby("risk_level")["employees"].sum()
tiles = st.columns(3)
for tile, level in zip(tiles, ["High", "Medium", "Low"]):
    total = counts.sum()
    share = 100 * counts.get(level, 0) / total if total else 0
    tile.metric(f"{level} risk", f"{int(counts.get(level, 0)):,}", border=True,
                help=f"{share:.1f}% of active employees with a review")

share = st.segmented_control("Show", ["Share", "Headcount"], default="Share", key="risk_mode")
charts.show(charts.stacked_bar(summary, "department_name", "risk_level", "employees",
                               colors=charts.RISK_COLORS, order=["High", "Medium", "Low"],
                               share=share != "Headcount",
                               value_title=None if share != "Headcount" else "Employees"))

level = st.pills("Risk level of the list below", ["High", "Medium", "Low"], default="High", key="risk_list")
people = data.attrition_risk(level, dept_filter)
st.markdown(f"**{level or 'All'} risk employees** ({len(people):,} shown, highest risk first)")
st.dataframe(people[["employee_id", "full_name", "department_name", "job_role", "job_level", "monthly_income",
                     "last_review_date", "performance_rating", "job_satisfaction",
                     "environment_satisfaction", "salary_hike_pct", "risk_points", "risk_level"]],
             hide_index=True, height=320,
             column_config={"employee_id": "ID", "full_name": "Name", "department_name": "Department",
                            "job_role": "Job role", "job_level": "Level", "monthly_income": "Monthly income",
                            "last_review_date": "Last review", "performance_rating": "Rating",
                            "job_satisfaction": "Job sat.", "environment_satisfaction": "Env. sat.",
                            "salary_hike_pct": "Hike %", "risk_points": "Risk points", "risk_level": "Risk"})
download_csv(people, f"attrition_risk_{(level or 'all').lower()}.csv")

# -- hiring cohorts -------------------------------------------------------------
st.subheader("Hiring cohorts")
st.caption("Everyone hired in the same year is one cohort. Retention = share still employed today.")
from_year = st.slider("Hired from", 1990, max(options["years"]) + 1, 2005)
cohorts = data.hiring_cohorts(from_year)

left, right = st.columns(2)
with left:
    st.markdown("**Retention by hiring year (%)**")
    charts.show(charts.line_chart(cohorts, "hire_year", "retention_pct", y_title="% still employed",
                                  value_format="{:.1f}%", hover_format=".1f"))
with right:
    st.markdown("**People hired per year**")
    charts.show(charts.bar_chart(cohorts, "hire_year", "hires", horizontal=False, value_format="{:,.0f}",
                                 height=320))
table_view(cohorts, file_name="hiring_cohorts.csv")
