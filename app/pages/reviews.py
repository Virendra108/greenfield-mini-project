"""Performance reviews: enter, correct or remove reviews."""

from datetime import date

import streamlit as st

from ui import services
from ui.auth import allowed, require
from ui.components import page_header, user_feedback

from greenfield.auth import DELETE_DATA, EDIT_DATA
from greenfield.models import REVIEW_CYCLES, PerformanceReview, cycle_for

require(EDIT_DATA)
can_delete = allowed(DELETE_DATA)

page_header("Reviews", "Enter performance reviews. Each saved review goes straight into the warehouse fact table.")

new, recent, edit = st.tabs(["New review", "Recent reviews",
                             "Correct or delete" if can_delete else "Correct a review"])

with new:
    employee_id = st.number_input("Employee ID", min_value=0, step=1, value=0, key="review_employee")
    person = None
    if employee_id:
        try:
            person = services.employees().get(int(employee_id))
        except Exception as err:
            st.warning(str(err))

    if person is not None:
        history = services.reviews().for_employee(person.employee_id)
        last = f"last review {history[0].review_date} (rating {history[0].performance_rating})" if history \
            else "no reviews yet"
        st.info(f"**{person.full_name}** – {person.job_role_name}, {person.department_name}, {last}.")

        # projects this person has worked on come first in the list
        assignments = services.projects().assignments_for(person.employee_id)
        options = [None] + [{"project_id": int(r.project_id), "project_name": r.project_name}
                            for r in assignments.drop_duplicates("project_id").itertuples()]

        with st.form("new_review"):
            a, b, c = st.columns(3)
            review_date = a.date_input("Review date", date.today(), max_value=date.today(),
                                       min_value=person.hire_date)
            cycle = b.selectbox("Review cycle", ["From the date", *REVIEW_CYCLES])
            project = c.selectbox("Project", options,
                                  format_func=lambda p: "No project" if p is None else p["project_name"])
            rating = a.slider("Performance rating (1-5)", 1, 5, 3)
            score = b.number_input("Review score (0-100)", 0.0, 100.0, 60.0, step=0.5)
            hike = c.number_input("Salary hike %", 0.0, 100.0, 12.0, step=0.5)
            job_sat = a.slider("Job satisfaction (1-4)", 1, 4, 3)
            env_sat = b.slider("Environment satisfaction (1-4)", 1, 4, 3)
            submitted = st.form_submit_button("Save review", type="primary")
        if submitted:
            with user_feedback(rerun=True) as done:
                saved = services.reviews().create(PerformanceReview(
                    employee_id=person.employee_id, review_date=review_date,
                    review_cycle=None if cycle == "From the date" else cycle,
                    performance_rating=rating, review_score=score, job_satisfaction=job_sat,
                    environment_satisfaction=env_sat, salary_hike_pct=hike,
                    project_id=None if project is None else project["project_id"]))
                services.data_changed()
                done(f"Review #{saved.review_id} saved for {person.full_name} ({saved.review_cycle} "
                     f"{saved.review_date.year})" + (" – high performer!" if saved.high_performer else "."))
    else:
        st.caption(f"Pick an employee by ID (see the Employees page). Reviews in January–June count "
                   f"as Mid-Year, the rest as Year-End: today is {cycle_for(date.today())}.")

with recent:
    st.dataframe(services.reviews().recent(50), hide_index=True,
                 column_order=["review_id", "review_date", "review_cycle", "employee_id", "employee_name",
                               "project_name", "performance_rating", "review_score",
                               "job_satisfaction", "environment_satisfaction", "salary_hike_pct"])

with edit:
    review_id = st.number_input("Review ID", min_value=0, step=1, value=0)
    if review_id:
        try:
            review = services.reviews().get(int(review_id))
        except Exception as err:
            st.warning(str(err))
            review = None
        if review is not None:
            st.info(f"Review of **{review.employee_name}** on {review.review_date} ({review.review_cycle}). "
                    "Employee and date can't change – delete the review and enter it again instead.")
            with st.form(f"edit_review_{review.review_id}"):
                a, b, c = st.columns(3)
                rating = a.slider("Performance rating", 1, 5, review.performance_rating)
                score = b.number_input("Review score", 0.0, 100.0, float(review.review_score), step=0.5)
                hike = c.number_input("Salary hike %", 0.0, 100.0, float(review.salary_hike_pct), step=0.5)
                job_sat = a.slider("Job satisfaction", 1, 4, review.job_satisfaction)
                env_sat = b.slider("Environment satisfaction", 1, 4, review.environment_satisfaction)
                submitted = st.form_submit_button("Save changes", type="primary")
            if submitted:
                changes = {k: v for k, v in dict(performance_rating=rating, review_score=score,
                                                 salary_hike_pct=hike, job_satisfaction=job_sat,
                                                 environment_satisfaction=env_sat).items()
                           if v != getattr(review, k)}
                if not changes:
                    st.info("Nothing changed.")
                else:
                    with user_feedback(f"Review #{review.review_id} updated", rerun=True):
                        services.reviews().update(review.review_id, **changes)
                        services.data_changed()

            if can_delete:
                with st.expander("Delete this review"):
                    if st.button("Delete review", key=f"delete_review_{review.review_id}"):
                        with user_feedback(f"Review #{review.review_id} deleted", rerun=True):
                            services.reviews().delete(review.review_id)
                            services.data_changed()
