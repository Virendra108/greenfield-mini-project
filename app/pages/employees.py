"""Employees: search, update details, record job changes and leavers, hire."""

from datetime import date

import pandas as pd
import streamlit as st

from ui import services
from ui.auth import allowed, require
from ui.components import page_header, user_feedback

from greenfield.auth import DELETE_DATA, EDIT_DATA
from greenfield.models import BUSINESS_TRAVEL, EDUCATION_LEVELS, GENDERS, MARITAL_STATUSES, Employee

require(EDIT_DATA)
can_delete = allowed(DELETE_DATA)

page_header("Employees", "Find people, update their details, record job changes and leavers, or add a new hire.")

EDUCATION_FIELDS = ["Life Sciences", "Medical", "Marketing", "Technical Degree", "Human Resources", "Other"]
REASONS = {"Work it out for me": None, "Department transfer": "department_transfer",
           "Promotion": "promotion", "Salary revision": "salary_revision"}


def department_and_role(key: str, department_id: int | None = None,
                        job_role_id: int | None = None) -> tuple[int, int]:
    """Department + role pickers. They sit outside forms so the role list
    follows the chosen department straight away."""
    departments = services.departments()
    names = [d["department_name"] for d in departments]
    ids = [d["department_id"] for d in departments]
    left, right = st.columns(2)
    dept_index = ids.index(department_id) if department_id in ids else 0
    picked = left.selectbox("Department", names, index=dept_index, key=f"{key}_dept")
    picked_id = ids[names.index(picked)]

    roles = services.job_roles(picked_id)
    role_ids = [r["job_role_id"] for r in roles]
    role_index = role_ids.index(job_role_id) if job_role_id in role_ids else 0
    role = right.selectbox("Job role", roles, index=role_index, key=f"{key}_role",
                           format_func=lambda r: r["job_role_name"])
    return picked_id, role["job_role_id"]


def show_employee(employee_id: int) -> None:
    try:
        person = services.employees().get(employee_id)
    except Exception as err:          # NotFoundError or a lost connection
        st.warning(str(err))
        return

    st.subheader(f"{person.full_name} · #{person.employee_id}")
    status = "Active" if person.is_active else f"Left {person.exit_date}"
    cols = st.columns(6)
    cols[0].metric("Department", person.department_name)
    cols[1].metric("Job role", person.job_role_name)
    cols[2].metric("Level", person.job_level)
    cols[3].metric("Monthly income", f"{person.monthly_income:,}")
    cols[4].metric("Tenure", f"{person.tenure_years()} yrs")
    cols[5].metric("Status", status)

    details, job, leaving, history = st.tabs(["Details", "Job change", "Leaving", "History"])

    with details:
        with st.form(f"profile_{employee_id}"):
            a, b, c = st.columns(3)
            first = a.text_input("First name", person.first_name)
            last = b.text_input("Last name", person.last_name)
            email = c.text_input("Email", person.email)
            city = a.text_input("City", person.city or "")
            marital = b.selectbox("Marital status", [None, *MARITAL_STATUSES],
                                  index=[None, *MARITAL_STATUSES].index(person.marital_status),
                                  format_func=lambda v: v or "Not given")
            travel = c.selectbox("Business travel", BUSINESS_TRAVEL,
                                 index=BUSINESS_TRAVEL.index(person.business_travel))
            education = a.selectbox("Education", list(EDUCATION_LEVELS), index=person.education - 1,
                                    format_func=EDUCATION_LEVELS.get)
            field_options = [None, *EDUCATION_FIELDS]
            field = b.selectbox("Education field", field_options,
                                index=field_options.index(person.education_field)
                                if person.education_field in field_options else 0,
                                format_func=lambda v: v or "Not given")
            distance = c.number_input("Distance from home (km)", 0, 99, person.distance_from_home or 0)
            over_time = a.checkbox("Works overtime", person.over_time)
            wlb = b.slider("Work-life balance (1-4)", 1, 4, person.work_life_balance)
            training = c.number_input("Trainings last year", 0, 20, person.training_times_last_year)
            submitted = st.form_submit_button("Save details", type="primary")
        if submitted:
            new_values = dict(first_name=first, last_name=last, email=email, city=city or None,
                              marital_status=marital, business_travel=travel, education=education,
                              education_field=field, distance_from_home=distance, over_time=over_time,
                              work_life_balance=wlb, training_times_last_year=training)
            changes = {k: v for k, v in new_values.items() if v != getattr(person, k)}
            if not changes:
                st.info("Nothing changed.")
            else:
                with user_feedback("Details saved", rerun=True):
                    services.employees().update_profile(employee_id, **changes)
                    services.data_changed()

    with job:
        if not person.is_active:
            st.info("This employee has left; their job can't be changed any more.")
        else:
            st.caption("A transfer, promotion or raise closes the current job version and starts a new one "
                       "(SCD Type 2). Reviews from the effective date on count for the new job.")
            dept_id, role_id = department_and_role(f"job_{employee_id}", person.department_id, person.job_role_id)
            with st.form(f"job_{employee_id}"):
                a, b, c, d = st.columns(4)
                level = a.number_input("Job level", 1, 5, person.job_level)
                income = b.number_input("Monthly income", 1, 100_000, person.monthly_income, step=100)
                effective = c.date_input("Effective from", date.today(), max_value=date.today())
                reason = d.selectbox("Reason", list(REASONS))
                submitted = st.form_submit_button("Record job change", type="primary")
            if submitted:
                with user_feedback(rerun=True) as done:
                    updated = services.employees().change_job(
                        employee_id, effective_date=effective, job_role_id=role_id,
                        job_level=level, monthly_income=income, reason=REASONS[reason])
                    services.data_changed()
                    done(f"Job change saved: {updated.job_role_name} in {updated.department_name} "
                         f"from {effective}. A new warehouse version was created (see History).")

    with leaving:
        if person.exit_date is not None:
            st.info(f"{person.full_name} left on {person.exit_date}.")
        else:
            with st.form(f"leave_{employee_id}"):
                exit_on = st.date_input("Last working day", date.today(), min_value=person.hire_date)
                sure = st.checkbox("Yes, record that this employee has left")
                submitted = st.form_submit_button("Record leaver")
            if submitted:
                if not sure:
                    st.warning("Tick the box to confirm.")
                else:
                    with user_feedback(f"{person.full_name} recorded as leaving on {exit_on}. "
                                       "Their open project assignments were ended.", rerun=True):
                        services.employees().deactivate(employee_id, exit_on)
                        services.data_changed()

        if can_delete:
            with st.expander("Delete a record entered by mistake"):
                st.caption("Only possible for employees without reviews or project assignments.")
                if st.button("Delete employee", key=f"delete_{employee_id}"):
                    with user_feedback(f"Employee #{employee_id} deleted", rerun=True):
                        services.employees().delete(employee_id)
                        services.data_changed()
                        st.session_state.pop("open_employee", None)

    with history:
        manager = services.employees()
        st.markdown("**Job history (OLTP)**")
        st.dataframe(manager.job_history(employee_id), hide_index=True)
        st.markdown("**Warehouse versions (`dim_employee`, SCD Type 2)**")
        st.caption("Each job version has its own surrogate key. Only the newest row has is_current = 1.")
        st.dataframe(manager.warehouse_versions(employee_id), hide_index=True)
        st.markdown("**Reviews**")
        reviews = services.reviews().for_employee(employee_id)
        st.dataframe(pd.DataFrame([{
            "review_id": r.review_id, "date": r.review_date, "cycle": r.review_cycle,
            "rating": r.performance_rating, "score": r.review_score,
            "high performer": r.high_performer, "project": r.project_name} for r in reviews]),
            hide_index=True)
        st.markdown("**Project assignments**")
        st.dataframe(services.projects().assignments_for(employee_id), hide_index=True)


find_tab, add_tab = st.tabs(["Find & update", "Add employee"])

with find_tab:
    a, b, c = st.columns([2, 2, 1])
    search = a.text_input("Name or email", placeholder="e.g. Patil or asha.patil@")
    departments = services.departments()
    dept_names = ["All departments", *[d["department_name"] for d in departments]]
    dept = b.selectbox("Department", dept_names)
    active_only = c.toggle("Active only", True)
    dept_id = None if dept == dept_names[0] else departments[dept_names.index(dept) - 1]["department_id"]

    manager = services.employees()
    found = manager.search(search=search or None, department_id=dept_id, active_only=active_only, limit=200)
    total = manager.count(search=search or None, department_id=dept_id, active_only=active_only)
    st.caption(f"{total:,} matching employees" + (" – showing the newest 200" if total > 200 else ""))

    table = pd.DataFrame([{
        "ID": p.employee_id, "Name": p.full_name, "Department": p.department_name,
        "Job role": p.job_role_name, "Level": p.job_level, "Monthly income": p.monthly_income,
        "Hired": p.hire_date, "Left": p.exit_date} for p in found])
    event = st.dataframe(table, hide_index=True, on_select="rerun", selection_mode="single-row",
                         key="employee_table", height=280)
    if event.selection.rows:
        st.session_state["open_employee"] = int(table.iloc[event.selection.rows[0]]["ID"])

    typed = st.number_input("…or open an employee by ID", min_value=0, step=1, value=0)
    if typed:
        st.session_state["open_employee"] = int(typed)

    if "open_employee" in st.session_state:
        st.divider()
        show_employee(st.session_state["open_employee"])

with add_tab:
    st.caption("New hires get their first job version automatically (change reason 'hire').")
    dept_id, role_id = department_and_role("new")
    with st.form("new_employee", clear_on_submit=False):
        a, b, c = st.columns(3)
        first = a.text_input("First name")
        last = b.text_input("Last name")
        email = c.text_input("Email")
        gender = a.selectbox("Gender", GENDERS)
        age = b.number_input("Age", 18, 70, 28)
        hire_date = c.date_input("Hire date", date.today(), max_value=date.today())
        level = a.number_input("Job level", 1, 5, 1)
        income = b.number_input("Monthly income", 1, 100_000, 4000, step=100)
        education = c.selectbox("Education", list(EDUCATION_LEVELS), index=2, format_func=EDUCATION_LEVELS.get)
        field = a.selectbox("Education field", EDUCATION_FIELDS)
        marital = b.selectbox("Marital status", MARITAL_STATUSES)
        city = c.text_input("City")
        travel = a.selectbox("Business travel", BUSINESS_TRAVEL, index=1)
        distance = b.number_input("Distance from home (km)", 0, 99, 5)
        working_years = c.number_input("Total working years", 0, 50, 3)
        submitted = st.form_submit_button("Add employee", type="primary")
    if submitted:
        with user_feedback(rerun=True) as done:
            person = services.employees().create(Employee(
                first_name=first, last_name=last, email=email, gender=gender, age=age,
                job_role_id=role_id, job_level=level, monthly_income=income, hire_date=hire_date,
                education=education, education_field=field, marital_status=marital, city=city or None,
                business_travel=travel, distance_from_home=distance, total_working_years=working_years))
            services.data_changed()
            st.session_state["open_employee"] = person.employee_id
            done(f"{person.full_name} added as employee #{person.employee_id} "
                 f"({person.job_role_name}, {person.department_name}).")
