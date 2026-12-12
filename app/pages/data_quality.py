"""Admin: refresh the warehouse and run the data quality checks."""

import streamlit as st

from ui import services
from ui.auth import require
from ui.components import page_header, user_feedback

from greenfield.auth import ADMIN_TOOLS

require(ADMIN_TOOLS)

page_header("Data quality & refresh",
            "Everything saved in the app reaches the warehouse immediately. Use this page to double-check "
            "or to pick up changes made directly in MySQL.")

left, right = st.columns(2)

with left:
    st.subheader("Data quality checks")
    st.caption("11 checks on OLTP, the SCD2 dimension and the fact table. Every number should be 0.")
    if st.button("Run checks", type="primary", icon=":material/fact_check:"):
        with st.spinner("Checking (takes a few seconds)…"):
            with user_feedback():
                checks = services.analytics().validate()
                problems = int(checks["problems"].sum())
                if problems == 0:
                    st.success("All checks passed.")
                else:
                    st.error(f"{problems} problem row(s) found.")
                st.dataframe(checks, hide_index=True)

with right:
    st.subheader("Refresh the warehouse")
    st.caption("Runs gf_dw.sp_run_warehouse_etl(): adds or updates only what changed in OLTP.")
    if st.button("Refresh now", icon=":material/sync:"):
        with st.spinner("Refreshing…"):
            with user_feedback("Warehouse refreshed"):
                summary = services.analytics().refresh_warehouse()
                services.data_changed()
                st.dataframe(summary, hide_index=True)

    st.subheader("Dashboard cache")
    st.caption(f"Dashboards keep results for {services.CACHE_TTL_SECONDS // 60} minutes. "
               "Saving data in the app clears this automatically.")
    if st.button("Clear cached results", icon=":material/delete_sweep:"):
        services.data_changed()
        st.success("Cache cleared.")

st.subheader("Connection pool")
pool = services.get_db().engine.pool
st.caption(f"One shared pool for all users: {pool.status()}")
