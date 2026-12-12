"""Projects: browse and edit projects, create new ones, assign people."""

from datetime import date

import pandas as pd
import streamlit as st

from ui import services
from ui.auth import allowed, require
from ui.components import page_header, user_feedback

from greenfield.auth import DELETE_DATA, EDIT_DATA
from greenfield.models import PROJECT_ROLES, PROJECT_STATUSES, Project

require(EDIT_DATA)
can_delete = allowed(DELETE_DATA)

page_header("Projects", "Keep projects up to date and decide who works on what (never more than 100% per person).")


def show_project(project_id: int) -> None:
    try:
        project = services.projects().get(project_id)
    except Exception as err:
        st.warning(str(err))
        return

    st.subheader(f"{project.project_name} · #{project.project_id}")
    cols = st.columns(5)
    cols[0].metric("Status", project.status)
    cols[1].metric("Department", project.department_name)
    cols[2].metric("Started", str(project.start_date))
    cols[3].metric("Ended", str(project.end_date) if project.end_date else "Open")
    cols[4].metric("Duration", f"{project.duration_days:,} days")

    edit, team = st.tabs(["Edit", "Team"])
    with edit:
        with st.form(f"project_{project_id}"):
            a, b = st.columns(2)
            name = a.text_input("Project name", project.project_name)
            status = b.selectbox("Status", PROJECT_STATUSES, index=PROJECT_STATUSES.index(project.status))
            start = a.date_input("Start date", project.start_date)
            has_end = b.checkbox("Has an end date", project.end_date is not None)
            end = b.date_input("End date", project.end_date or date.today())
            submitted = st.form_submit_button("Save project", type="primary")
        if submitted:
            changes = {k: v for k, v in dict(project_name=name, status=status, start_date=start,
                                             end_date=end if has_end else None).items()
                       if v != getattr(project, k)}
            if not changes:
                st.info("Nothing changed.")
            else:
                with user_feedback("Project saved", rerun=True):
                    services.projects().update(project_id, **changes)
                    services.data_changed()

        if can_delete:
            with st.expander("Delete a project created by mistake"):
                st.caption("Only possible while nobody is assigned and it has no reviews.")
                if st.button("Delete project", key=f"delete_project_{project_id}"):
                    with user_feedback(f"Project #{project_id} deleted", rerun=True):
                        services.projects().delete(project_id)
                        services.data_changed()
                        st.session_state.pop("open_project", None)

    with team:
        current_only = st.toggle("Current team only", True, key=f"current_{project_id}")
        members = services.projects().team(project_id, current_only=current_only)
        st.dataframe(members, hide_index=True)
        open_rows = members[members["end_date"].isna()] if not members.empty else members
        if not open_rows.empty:
            with st.form(f"end_assignment_{project_id}"):
                a, b = st.columns(2)
                pick = a.selectbox("End the assignment of", open_rows.to_dict("records"),
                                   format_func=lambda r: f"{r['employee_name']} ({r['project_role']}, "
                                                         f"{r['allocation_pct']}%)")
                end_on = b.date_input("Last day on the project", date.today())
                submitted = st.form_submit_button("End assignment")
            if submitted:
                with user_feedback("Assignment ended", rerun=True):
                    services.projects().end_assignment(int(pick["assignment_id"]), end_on)
                    services.data_changed()


browse, new, assign = st.tabs(["Browse", "New project", "Assign people"])

with browse:
    a, b, c = st.columns([2, 1, 1])
    search = a.text_input("Project name contains")
    status = b.selectbox("Status", ["All", *PROJECT_STATUSES])
    departments = services.departments()
    dept_names = ["All departments", *[d["department_name"] for d in departments]]
    dept = c.selectbox("Department", dept_names, key="project_dept")
    dept_id = None if dept == dept_names[0] else departments[dept_names.index(dept) - 1]["department_id"]

    found = services.projects().search(search=search or None, status=None if status == "All" else status,
                                       department_id=dept_id, limit=600)
    table = pd.DataFrame([{"ID": p.project_id, "Project": p.project_name, "Department": p.department_name,
                           "Status": p.status, "Start": p.start_date, "End": p.end_date} for p in found])
    st.caption(f"{len(table):,} projects")
    event = st.dataframe(table, hide_index=True, on_select="rerun", selection_mode="single-row",
                         key="project_table", height=280)
    if event.selection.rows:
        st.session_state["open_project"] = int(table.iloc[event.selection.rows[0]]["ID"])
    if "open_project" in st.session_state:
        st.divider()
        show_project(st.session_state["open_project"])

with new:
    departments = services.departments()
    with st.form("new_project"):
        a, b = st.columns(2)
        name = a.text_input("Project name")
        dept = b.selectbox("Owning department", departments, format_func=lambda d: d["department_name"])
        start = a.date_input("Start date", date.today())
        status = b.selectbox("Status", ["Active", "On Hold"])
        submitted = st.form_submit_button("Create project", type="primary")
    if submitted:
        with user_feedback(rerun=True) as done:
            project = services.projects().create(Project(project_name=name, department_id=dept["department_id"],
                                                         start_date=start, status=status))
            services.data_changed()
            st.session_state["open_project"] = project.project_id
            done(f"Project '{project.project_name}' created (#{project.project_id}).")

with assign:
    employee_id = st.number_input("Employee ID", min_value=0, step=1, value=0, key="assign_employee")
    person = None
    if employee_id:
        try:
            person = services.employees().get(int(employee_id))
        except Exception as err:
            st.warning(str(err))
    if person is not None:
        booked = services.projects().allocation(person.employee_id, date.today())
        st.info(f"**{person.full_name}** – {person.job_role_name}, {person.department_name}. "
                f"Booked today: **{booked}%**, free: **{max(0, 100 - booked)}%**."
                + ("" if person.is_active else " This employee has left."))
        choices = services.open_projects()
        if not choices:
            st.warning("There are no active or on-hold projects to join.")
        else:
            with st.form("assign_form"):
                a, b = st.columns(2)
                project = a.selectbox("Project", choices, format_func=lambda p: f"{p['project_name']} ({p['status']})")
                role = b.selectbox("Project role", PROJECT_ROLES)
                allocation = a.slider("Allocation %", 5, 100, min(50, max(5, 100 - booked)), step=5)
                start = b.date_input("Start date", date.today())
                has_end = a.checkbox("Planned end date")
                end = b.date_input("End date", date.today())
                submitted = st.form_submit_button("Assign", type="primary")
            if submitted:
                with user_feedback(f"{person.full_name} joined {project['project_name']} at {allocation}%",
                                   rerun=True):
                    services.projects().assign(person.employee_id, project["project_id"], role, allocation,
                                               start_date=start, end_date=end if has_end else None)
                    services.data_changed()
