"""Interactive exploration: filter the reviews any way you like and group the result."""

import streamlit as st

from ui import charts, dashboard_data as data
from ui.auth import require
from ui.components import download_csv, page_header

from greenfield.auth import VIEW_DASHBOARDS
from greenfield.managers.insights_manager import GROUP_BY_OPTIONS

require(VIEW_DASHBOARDS)

page_header("Review explorer",
            "Filter all performance reviews by department, year, project, cycle, role and rating, "
            "then group the result.")

options = data.filter_options()
years = options["years"]
projects = {p["project_id"]: p["project_name"] for p in options["projects"]}

# -- one filter row for everything below -------------------------------------------
with st.container(border=True):
    a, b, c, d = st.columns(4)
    departments = a.multiselect("Departments", options["departments"], placeholder="All")
    year_range = b.select_slider("Years", options=years, value=(years[0], years[-1]))
    cycles = c.multiselect("Review cycle", ["Mid-Year", "Year-End"], placeholder="Both")
    roles = d.multiselect("Job roles (at review time)", options["job_roles"], placeholder="All")
    a, b, c, d = st.columns(4)
    project_ids = a.multiselect("Projects", list(projects), format_func=projects.get, placeholder="All")
    ratings = b.select_slider("Rating", options=[1, 2, 3, 4, 5], value=(1, 5))
    group_by = c.selectbox("Group by", list(GROUP_BY_OPTIONS), index=1)
    high_only = d.toggle("High performers only", help="Rating 4+ and score 75+")

filter_args = (tuple(departments), tuple(year_range), tuple(project_ids), tuple(cycles), tuple(roles),
               tuple(ratings), high_only)
summary = data.explore(filter_args, group_by)

if summary.empty:
    st.info("No reviews match these filters.")
    st.stop()

# -- totals for the slice ------------------------------------------------------------
reviews = summary["reviews"].sum()
weighted = lambda column: (summary[column] * summary["reviews"]).sum() / reviews  # noqa: E731
tiles = st.columns(4)
tiles[0].metric("Reviews", f"{reviews:,}", border=True)
tiles[1].metric("Avg rating", f"{weighted('avg_rating'):.2f}", border=True)
tiles[2].metric("Avg score", f"{weighted('avg_score'):.1f}", border=True)
tiles[3].metric("High performers", f"{weighted('high_performer_pct'):.1f}%", border=True)

# -- chart of one measure by the chosen group ------------------------------------------
measures = {"Average rating": ("avg_rating", "{:.2f}"), "Average score": ("avg_score", "{:.1f}"),
            "High performers (%)": ("high_performer_pct", "{:.1f}%"), "Reviews": ("reviews", "{:,.0f}"),
            "Job satisfaction": ("avg_job_satisfaction", "{:.2f}"),
            "Salary hike (%)": ("avg_salary_hike_pct", "{:.2f}%")}
measure = st.segmented_control("Measure", list(measures), default="Average rating", key="explore_measure") \
    or "Average rating"
column, value_format = measures[measure]
plot = summary.copy()
if group_by != "Year":
    plot["group_value"] = plot["group_value"].fillna("–").astype(str)

st.markdown(f"**{measure} by {group_by.lower()}**")
if group_by == "Year":
    charts.show(charts.line_chart(plot, "group_value", column, y_title=measure, value_format=value_format,
                                  hover_format=".2f"))
else:
    ordered = plot if group_by in ("Rating", "Job level") else plot.sort_values(column, ascending=False)
    if len(ordered) > 25:
        st.caption(f"Showing the top 25 of {len(ordered)} groups; all are in the table below.")
        ordered = ordered.head(25)
    charts.show(charts.bar_chart(ordered, "group_value", column, value_format=value_format))

st.dataframe(summary.rename(columns={"group_value": group_by}), hide_index=True,
             column_config={"reviews": "Reviews", "employees": "Employees",
                            "avg_rating": st.column_config.NumberColumn("Avg rating", format="%.2f"),
                            "avg_score": st.column_config.NumberColumn("Avg score", format="%.1f"),
                            "high_performer_pct": st.column_config.NumberColumn("High performers %", format="%.1f"),
                            "avg_job_satisfaction": st.column_config.NumberColumn("Job satisfaction",
                                                                                  format="%.2f"),
                            "avg_salary_hike_pct": st.column_config.NumberColumn("Salary hike %", format="%.2f")})
download_csv(summary, "review_summary.csv", "Download summary")

# -- the reviews themselves -------------------------------------------------------------
with st.expander("Individual reviews (newest 500)"):
    rows = data.review_rows(filter_args)
    st.dataframe(rows, hide_index=True)
    download_csv(rows, "reviews.csv", "Download these reviews")
