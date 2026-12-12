"""Signing in and out, and the role check every page makes.

Only the user's id is kept in the browser session. The account is read
again from MySQL on each page load, so when an admin changes someone's role
or deactivates them it takes effect on that person's next click, not at
their next sign-in.
"""

import time

import streamlit as st

from ui import services

from greenfield.auth import can
from greenfield.database import DatabaseError
from greenfield.managers import AuthenticationError, NotFoundError
from greenfield.models import AppUser

SESSION_KEY = "auth_user_id"
LAST_SEEN_KEY = "auth_last_seen"
MESSAGE_KEY = "auth_message"
IDLE_MINUTES = 30


def sign_in(user: AppUser) -> None:
    st.session_state[SESSION_KEY] = user.user_id
    st.session_state[LAST_SEEN_KEY] = time.time()


def sign_out(message: str | None = None) -> None:
    # drop everything the pages kept (open employee, form values, ...) as well
    st.session_state.clear()
    if message:
        st.session_state[MESSAGE_KEY] = message


def current_user() -> AppUser | None:
    """The signed-in user, or None. Applies the idle timeout and picks up
    role changes and deactivation straight away."""
    user_id = st.session_state.get(SESSION_KEY)
    if user_id is None:
        return None

    last_seen = st.session_state.get(LAST_SEEN_KEY, 0)
    if time.time() - last_seen > IDLE_MINUTES * 60:
        sign_out(f"You were signed out after {IDLE_MINUTES} minutes without activity.")
        return None

    try:
        user = services.users().get(user_id)
    except NotFoundError:
        sign_out()
        return None
    if not user.is_active:
        sign_out("Your account has been deactivated. Contact an administrator.")
        return None

    st.session_state[LAST_SEEN_KEY] = time.time()
    return user


def allowed(permission: str) -> bool:
    """For hiding buttons, e.g. delete, from roles that may not use them."""
    user = current_user()
    return user is not None and can(user.role, permission)


def require(permission: str | None = None) -> AppUser:
    """First line of every page: stop unless the user is signed in and their
    role has the permission. The menu already hides pages a role can't use;
    this also covers someone typing a page address directly."""
    user = current_user()
    if user is None:
        st.warning("Please sign in first.")
        st.stop()
    if permission and not can(user.role, permission):
        st.error(f"Your role ({user.role_label}) doesn't have access to this page.")
        st.stop()
    return user


def login_page() -> None:
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        st.title("Greenfield HR Analytics")
        st.caption("Sign in with the account your administrator gave you.")
        message = st.session_state.pop(MESSAGE_KEY, None)
        if message:
            st.info(message)

        with st.form("sign_in"):
            username = st.text_input("Username", autocomplete="username")
            password = st.text_input("Password", type="password", autocomplete="current-password")
            submitted = st.form_submit_button("Sign in", type="primary", width="stretch")

        if submitted:
            if not username or not password:
                st.error("Enter your username and password.")
                return
            try:
                user = services.users().authenticate(username, password)
            except AuthenticationError as err:
                st.error(str(err))
            except DatabaseError as err:
                st.error(f"The database reported a problem: {err}")
            else:
                sign_in(user)
                st.rerun()
