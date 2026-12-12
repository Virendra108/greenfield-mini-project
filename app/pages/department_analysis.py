"""Department analysis: scorecard for one year and comparison over time."""

import streamlit as st

from ui import charts, dashboard_data as data
from ui.auth import require
from ui.components import page_header, table_view

from greenfield.auth import VIEW_DASHBOARDS

require(VIEW_DASHBOARDS)

page_header("Department analysis",
            "How the departments compare on performance, satisfaction, attrition and risk.")

METRICS = {
    "Average rating": ("avg_rating", "{:.2f}", ".2f"),
    "Average review score": ("avg_score", "{:.1f}", ".1f"),
    "High performers (%)": ("high_performer_pct", "{:.1f}%", ".1f"),
    "Job satisfaction (1-4)": ("avg_job_satisfaction", "{:.2f}", ".2f"),
    "Environment satisfaction (1-4)": ("avg_environment_satisfaction", "{:.2f}", ".2f"),
    "Average salary hike (%)": ("avg_salary_hike_pct", "{:.2f}%", ".2f"),
    "Reviews": ("reviews", "{:,.0f}", ",.0f"),
}

options = data.filter_options()
left, right = st.columns(2)
year = left.selectbox("Scorecard year", options["years"][::-1])
metric_label = right.selectbox("Compare departments on", list(METRICS))

# -- scorecard ---------------------------------------------------------------------
st.subheader(f"Scorecard {year}")
st.caption("Overall rank = sum of the five ranks (rating, high performers, job satisfaction, "
           "attrition, high-risk share). Attrition and risk use today's workforce.")
scorecard = data.department_scorecard(year)

cards = st.columns(len(scorecard))
for card, row in zip(cards, scorecard.itertuples()):
    with card.container(border=True):
        st.markdown(f"**#{row.overall_rank} · {row.department_name}**")
        a, b = st.columns(2)
        a.metric("Avg rating", f"{row.avg_rating:.2f}", help=f"Rank {row.rating_rank}")
        b.metric("High performers", f"{row.high_performer_pct:.1f}%", help=f"Rank {row.high_performer_rank}")
        a.metric("Attrition", f"{row.attrition_pct:.1f}%", help=f"Rank {row.attrition_rank}")
        b.metric("High risk", f"{row.high_risk_pct:.1f}%", help=f"Rank {row.risk_rank}")
        st.caption(f"{int(row.active_employees):,} active · {int(row.reviews):,} reviews · "
                   f"avg income {row.avg_monthly_income:,.0f}")

st.dataframe(
    scorecard, hide_index=True,
    column_config={
        "department_name": "Department", "overall_rank": "Overall rank",
        "active_employees": st.column_config.NumberColumn("Active", format="%d"),
        "attrition_pct": st.column_config.NumberColumn("Attrition %", format="%.1f"),
        "reviews": st.column_config.NumberColumn("Reviews", format="%d"),
        "avg_rating": st.column_config.NumberColumn("Avg rating", format="%.2f"),
        "avg_score": st.column_config.NumberColumn("Avg score", format="%.1f"),
        "high_performer_pct": st.column_config.NumberColumn("High performers %", format="%.1f"),
        "avg_job_satisfaction": st.column_config.NumberColumn("Job satisfaction", format="%.2f"),
        "high_risk_pct": st.column_config.NumberColumn("High risk %", format="%.1f"),
        "avg_monthly_income": st.column_config.NumberColumn("Avg income", format="%d"),
        "rating_rank": "Rating rank", "high_performer_rank": "High perf. rank",
        "satisfaction_rank": "Satisfaction rank", "attrition_rank": "Attrition rank", "risk_rank": "Risk rank",
    })

# -- comparison over time --------------------------------------------------------
column, value_format, hover_format = METRICS[metric_label]
st.subheader(f"{metric_label} by year")
trend = data.department_metrics_by_year()
charts.show(charts.line_chart(trend, "review_year", column, series="department_name",
                              colors=charts.DEPARTMENT_COLORS, y_title=metric_label,
                              value_format=value_format, hover_format=hover_format, height=360))
table_view(trend, file_name="department_metrics_by_year.csv")
