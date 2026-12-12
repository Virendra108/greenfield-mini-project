"""My account: everyone can see their own details and change their password."""

import streamlit as st

from ui import services
from ui.auth import require
from ui.components import page_header, user_feedback

from greenfield.managers import AuthenticationError

user = require()

page_header("My account", "Your login details and password.")

if user.must_change_password:
    st.warning("Your password was set by an administrator. Choose your own password to continue.",
               icon=":material/key:")

cols = st.columns(3)
cols[0].metric("Username", user.username)
cols[1].metric("Role", user.role_label)
cols[2].metric("Last sign-in", f"{user.last_login_at:%d %b %Y %H:%M}" if user.last_login_at else "–")

st.subheader("Change password")
st.caption("At least 8 characters, mixing letters with numbers or symbols, and not containing your username.")
with st.form("change_password", clear_on_submit=True):
    current = st.text_input("Current password", type="password", autocomplete="current-password")
    new = st.text_input("New password", type="password", autocomplete="new-password")
    repeat = st.text_input("Repeat new password", type="password", autocomplete="new-password")
    submitted = st.form_submit_button("Change password", type="primary")

if submitted:
    if new != repeat:
        st.error("The new passwords don't match.")
    else:
        try:
            with user_feedback("Password changed", rerun=True):
                services.users().change_password(user.user_id, current, new)
        except AuthenticationError as err:
            st.error(str(err))
