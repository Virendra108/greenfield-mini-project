"""Executive HR analytics: workforce performance, attrition and project health at a glance."""

import streamlit as st

from ui import charts, dashboard_data as data
from ui.auth import require
from ui.components import compact_number, page_header, table_view

from greenfield.auth import VIEW_DASHBOARDS

require(VIEW_DASHBOARDS)

page_header("Executive overview",
            "Workforce performance, attrition and project health in one place. "
            "Departments are counted as they were at the time of each review.")

kpis = data.kpis()
by_year = data.performance_by_year().sort_values("review_year")
latest, previous = by_year.iloc[-1], by_year.iloc[-2] if len(by_year) > 1 else None
portfolio = data.project_portfolio()
running = portfolio[portfolio["status"] != "Completed"]
needs_attention = running[running["health"].isin(["Watch", "At risk"])]

# -- headline numbers -----------------------------------------------------------
tiles = st.columns(6)
tiles[0].metric("Active staff", compact_number(kpis["active_employees"]), border=True,
                help=f"{kpis['employees']:,} people in total, including leavers")
tiles[1].metric("Attrition", f"{kpis['attrition_pct']:.1f}%", border=True,
                help="Share of all employees who have left")
tiles[2].metric(f"Avg rating {int(latest['review_year'])}", f"{latest['avg_rating']:.2f}",
                None if previous is None else f"{latest['avg_rating'] - previous['avg_rating']:+.2f} vs "
                                              f"{int(previous['review_year'])}", border=True)
tiles[3].metric("High performers", f"{latest['high_performer_pct']:.1f}%",
                None if previous is None else f"{latest['high_performer_pct'] - previous['high_performer_pct']:+.1f} pts",
                border=True, help=f"Share of {int(latest['review_year'])} reviews rated 4 or 5 with a score of at least 75")
tiles[4].metric("Live projects", f"{len(running):,}", border=True,
                help="Active or on hold")
tiles[5].metric("Need attention", f"{len(needs_attention):,}", border=True,
                help="Running projects whose average review score is in the Watch or At risk band")

# -- workforce performance ------------------------------------------------------
st.subheader("Workforce performance")
left, right = st.columns(2)
with left:
    st.markdown("**Average performance rating per year**")
    charts.show(charts.line_chart(by_year, "review_year", "avg_rating", y_title="Avg rating (1-5)"))
with right:
    st.markdown("**High performers per year (% of reviews)**")
    charts.show(charts.line_chart(by_year, "review_year", "high_performer_pct", y_title="% of reviews",
                                  value_format="{:.1f}%", hover_format=".1f"))
table_view(by_year.rename(columns={"review_year": "year"}), file_name="performance_by_year.csv")

# -- attrition ------------------------------------------------------------------
st.subheader("Attrition")
left, right = st.columns(2)
attrition = data.attrition_by_department()
bands = data.salary_band_attrition()
bands["salary_band_label"] = [f"Band {int(b)}: {int(lo):,}–{int(hi):,}"
                              for b, lo, hi in zip(bands["salary_band"], bands["income_from"], bands["income_to"])]
with left:
    st.markdown("**Attrition by department (%)**")
    charts.show(charts.bar_chart(attrition, "department_name", "attrition_pct", value_format="{:.1f}%"))
with right:
    st.markdown("**Attrition by monthly income band (%)** – band 1 is the lowest paid fifth")
    charts.show(charts.bar_chart(bands, "salary_band_label", "attrition_pct", value_format="{:.1f}%"))
table_view(attrition, "Show attrition tables", file_name="attrition_by_department.csv")

# -- project health -------------------------------------------------------------
st.subheader("Project health")
st.caption(f"Health band from the average review score of people on the project: Healthy ≥ 62, "
           f"Watch 55–62, At risk < 55.")
left, right = st.columns([2, 3])
with left:
    order = ["Healthy", "Watch", "At risk", "No reviews yet"]
    health = (running.groupby("health").size().reindex(order, fill_value=0)
              .rename("projects").reset_index())
    st.markdown("**Running projects by health**")
    charts.show(charts.bar_chart(health, "health", "projects", colors=charts.HEALTH_COLORS))
with right:
    st.markdown("**Running projects that need attention** (lowest score first)")
    st.dataframe(
        needs_attention.sort_values("avg_score")[
            ["project_name", "department_name", "status", "team_size", "team_fte", "avg_score",
             "avg_job_satisfaction", "health"]],
        hide_index=True, height=300,
        column_config={"project_name": "Project", "department_name": "Department", "status": "Status",
                       "team_size": st.column_config.NumberColumn("People", format="%d"),
                       "team_fte": st.column_config.NumberColumn("Team FTE", format="%.1f"),
                       "avg_score": st.column_config.NumberColumn("Avg score", format="%.1f"),
                       "avg_job_satisfaction": st.column_config.NumberColumn("Job satisfaction", format="%.2f"),
                       "health": "Health"})
table_view(portfolio, "Show all projects", file_name="project_portfolio.csv")
