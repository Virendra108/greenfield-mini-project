"""Project & employee analytics: workload, top performers and career history."""

import pandas as pd
import streamlit as st

from ui import charts, dashboard_data as data, services
from ui.auth import require
from ui.components import page_header, table_view

from greenfield.auth import VIEW_DASHBOARDS

require(VIEW_DASHBOARDS)

page_header("Projects & employees",
            "Who is booked on what, who performs best, and how people moved between departments, "
            "roles and pay over the years.")

options = data.filter_options()
workload_tab, top_tab, history_tab, person_tab = st.tabs(
    ["Workload", "Top performers", "Career moves & salary", "Employee lookup"])

# -- workload ---------------------------------------------------------------------
with workload_tab:
    st.caption("Allocation = sum of today's project assignments per active employee.")
    bands = ["0% (bench)", "1-50%", "51-99%", "100%"]
    workload = data.workload()
    mode = st.segmented_control("Show", ["Share", "Headcount"], default="Share", key="workload_mode")
    charts.show(charts.stacked_bar(workload, "department_name", "allocation_band", "employees",
                                   colors=dict(zip(bands, charts.ORDINAL_BLUES)), order=bands,
                                   share=mode != "Headcount",
                                   value_title=None if mode != "Headcount" else "Employees"))
    table_view(workload.pivot(index="department_name", columns="allocation_band", values="employees")
               .reindex(columns=bands).reset_index(), file_name="workload.csv")

    portfolio = data.project_portfolio()
    busiest = portfolio[portfolio["status"] != "Completed"].nlargest(10, "team_fte")
    st.markdown("**Running projects with the most people (full-time equivalents)**")
    charts.show(charts.bar_chart(busiest, "project_name", "team_fte", value_format="{:.1f}"))
    table_view(busiest[["project_name", "department_name", "status", "team_size", "team_fte", "avg_score",
                        "health"]])

# -- top performers ----------------------------------------------------------------
with top_tab:
    left, right = st.columns([2, 1])
    department = left.selectbox("Department", ["All departments", *options["departments"]], key="top_dept")
    top_n = right.slider("Top N per department", 3, 10, 5)
    top = data.top_performers(None if department == "All departments" else department, top_n)
    st.caption("Ranked by average review score over all their reviews (at least 3). "
               "Department = where they were when reviewed; ties share a rank.")
    st.dataframe(top, hide_index=True, height=420,
                 column_config={"avg_rating": st.column_config.NumberColumn("Avg rating", format="%.2f"),
                                "avg_score": st.column_config.ProgressColumn(
                                    "Avg score", min_value=0, max_value=100, format="%.1f")})

# -- career moves & salary ---------------------------------------------------------
with history_tab:
    changes = data.job_changes_by_year()
    st.markdown("**Job changes per year** (from the SCD Type 2 versions in `dim_employee`)")
    charts.show(charts.grouped_bar(changes, "change_year",
                                   {"transfers": "Department transfers", "promotions": "Promotions",
                                    "pay_rises": "Pay rises"}, y_title="Changes"))
    table_view(changes, file_name="job_changes_by_year.csv")

    years = sorted(changes["change_year"].astype(int).tolist())
    start, end = st.select_slider("Transfers between", options=years, value=(years[0], years[-1]))
    flows = data.transfer_flows(start, end)
    flows["move"] = flows["from_department"] + " → " + flows["to_department"]
    st.markdown(f"**Department transfers {start}–{end}**")
    charts.show(charts.bar_chart(flows, "move", "transfers"))

    st.markdown("**Average monthly income at review time**")
    by = st.segmented_control("By", ["Department", "Job role"], default="Department", key="salary_by")
    if by == "Job role":
        trend = data.salary_trend("job_role")
        charts.show(charts.small_multiples(trend, "review_year", "avg_monthly_income", "group_name",
                                           y_title="Monthly income"))
    else:
        trend = data.salary_trend("department")
        charts.show(charts.line_chart(trend, "review_year", "avg_monthly_income", series="group_name",
                                      colors=charts.DEPARTMENT_COLORS, y_title="Monthly income",
                                      value_format="{:,.0f}", hover_format=",.0f"))
    table_view(trend, file_name="salary_trend.csv")

# -- one employee --------------------------------------------------------------------
with person_tab:
    query = st.text_input("Search an employee by name", placeholder="e.g. Smith")
    if query:
        matches = services.employees().search(search=query, limit=25)
        if not matches:
            st.info("No employee found.")
        else:
            person = st.selectbox("Employee", matches,
                                  format_func=lambda p: f"#{p.employee_id} {p.full_name} – "
                                                        f"{p.job_role_name}, {p.department_name}")
            cols = st.columns(4)
            cols[0].metric("Department", person.department_name)
            cols[1].metric("Job role", person.job_role_name)
            cols[2].metric("Tenure", f"{person.tenure_years()} yrs")
            cols[3].metric("Status", "Active" if person.is_active else f"Left {person.exit_date}")

            st.markdown("**Job versions (SCD Type 2)**")
            st.dataframe(services.employees().warehouse_versions(person.employee_id), hide_index=True)

            timeline = services.analytics().employee_timeline(person.employee_id)
            if timeline.empty:
                st.info("No reviews yet.")
            else:
                timeline["review_score"] = pd.to_numeric(timeline["review_score"])
                st.markdown("**Review scores over time** (dot color = department at the time)")
                fig = charts.line_chart(timeline.assign(series="Review score"), "review_date", "review_score",
                                        y_title="Review score", value_format="{:.1f}", hover_format=".1f")
                fig.data[0].update(line=dict(color=charts.AXIS, width=2),
                                   marker=dict(color=[charts.department_color(d)
                                                      for d in timeline["department_name"]], size=10,
                                               line=dict(width=2, color=charts.SURFACE)))
                fig.update_xaxes(type="date", dtick=None)
                for name in timeline["department_name"].unique():
                    fig.add_scatter(x=[None], y=[None], mode="markers", name=name,
                                    marker=dict(size=10, color=charts.department_color(name)))
                fig.update_layout(showlegend=True)
                fig.data[0].showlegend = False
                charts.show(fig)
                table_view(timeline)
