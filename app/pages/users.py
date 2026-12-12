"""Admin: create accounts, change roles, deactivate people and reset passwords."""

import pandas as pd
import streamlit as st

from ui import services
from ui.auth import require
from ui.components import page_header, user_feedback

from greenfield.auth import MANAGE_USERS, PERMISSIONS, ROLE_LABELS, ROLES
from greenfield.models import AppUser

admin = require(MANAGE_USERS)

page_header("Users & roles", "Who can sign in and what each role may do.")

PERMISSION_NAMES = {
    "view_dashboards": "View dashboards",
    "edit_data": "Add and update employees, projects, reviews",
    "delete_data": "Delete records entered by mistake",
    "admin_tools": "Data quality checks and warehouse refresh",
    "manage_users": "Manage user accounts",
}


def role_label(role: str) -> str:
    return ROLE_LABELS[role]


accounts, new_user, roles_tab = st.tabs(["Accounts", "New user", "What each role can do"])

with accounts:
    people = services.users().list_users()
    table = pd.DataFrame([{
        "ID": u.user_id, "Username": u.username, "Name": u.full_name, "Role": u.role_label,
        "Active": u.is_active, "Locked": u.is_locked(), "Must change password": u.must_change_password,
        "Last sign-in": u.last_login_at,
    } for u in people])
    st.dataframe(table, hide_index=True,
                 column_config={"Last sign-in": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm")})

    by_id = {u.user_id: u for u in people}
    chosen = st.selectbox("Change an account", list(by_id), index=None, placeholder="Pick a user",
                          format_func=lambda i: f"{by_id[i].username} – {by_id[i].full_name}")
    if chosen is not None:
        person = by_id[chosen]
        is_me = person.user_id == admin.user_id
        left, right = st.columns(2)

        with left.form(f"edit_user_{person.user_id}"):
            st.markdown("**Details and role**")
            full_name = st.text_input("Full name", person.full_name)
            role = st.selectbox("Role", ROLES, index=ROLES.index(person.role), format_func=role_label,
                                disabled=is_me, help="You can't change your own role." if is_me else None)
            active = st.toggle("Can sign in", person.is_active, disabled=is_me)
            if st.form_submit_button("Save", type="primary"):
                with user_feedback(f"{person.username} updated", rerun=True):
                    services.users().update(person.user_id, admin.user_id,
                                            full_name=full_name, role=role, is_active=active)

        with right.form(f"reset_password_{person.user_id}", clear_on_submit=True):
            st.markdown("**Reset password**")
            st.caption("Also unlocks the account. They must choose their own password at the next sign-in."
                       if not is_me else "To change your own password, use My account.")
            new_password = st.text_input("New password", type="password", disabled=is_me,
                                         autocomplete="new-password")
            if st.form_submit_button("Reset password", disabled=is_me):
                with user_feedback(f"Password reset for {person.username}", rerun=True):
                    services.users().reset_password(person.user_id, new_password)

with new_user:
    with st.form("new_user", clear_on_submit=True):
        a, b = st.columns(2)
        username = a.text_input("Username", placeholder="e.g. asha.patil",
                                help="Lower-case letters, digits, '.', '_' or '-'")
        full_name = b.text_input("Full name")
        role = a.selectbox("Role", ROLES, index=ROLES.index("hr"), format_func=role_label)
        password = b.text_input("First password", type="password", autocomplete="new-password",
                                help="Give it to the person directly; they choose their own at first sign-in.")
        if st.form_submit_button("Create user", type="primary"):
            with user_feedback(rerun=True) as done:
                created = services.users().create(AppUser(username=username, full_name=full_name, role=role),
                                                  password)
                done(f"Created {created.username} ({created.role_label})")

with roles_tab:
    matrix = pd.DataFrame({ROLE_LABELS[r]: [p in PERMISSIONS[r] for p in PERMISSION_NAMES] for r in ROLES},
                          index=list(PERMISSION_NAMES.values()))
    st.dataframe(matrix, column_config={label: st.column_config.CheckboxColumn() for label in matrix.columns})
    st.caption("Accounts are deactivated rather than deleted. There is always at least one active administrator.")
