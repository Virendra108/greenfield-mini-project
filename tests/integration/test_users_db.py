"""UserManager against a real MySQL: sign-in, lockout and the account rules.

Opt-in like the other DB tests. It creates its own test accounts (names
starting with "test.") and deletes them again; real accounts are untouched.

    $env:GF_RUN_DB_TESTS = "1"
    python -m pytest tests/integration/test_users_db.py
"""

import os
import uuid
from pathlib import Path

import pytest

from greenfield.config import DatabaseSettings
from greenfield.database import DatabaseManager
from greenfield.etl import SqlScriptRunner
from greenfield.managers import AuthenticationError, BusinessRuleError, UserManager
from greenfield.managers.user_manager import MAX_FAILED_LOGINS
from greenfield.models import AppUser, ValidationError

pytestmark = pytest.mark.skipif(
    os.getenv("GF_RUN_DB_TESTS") != "1",
    reason="set GF_RUN_DB_TESTS=1 to run tests that use MySQL",
)

USERS_SQL = Path(__file__).resolve().parents[2] / "sql" / "oltp" / "11_create_app_users.sql"
TAG = uuid.uuid4().hex[:6]
PASSWORD = "Test-pass-2025"


@pytest.fixture(scope="module")
def users():
    DatabaseManager.reset()
    db = DatabaseManager(DatabaseSettings.from_env())
    manager = UserManager(db)
    if not manager.table_exists():
        SqlScriptRunner(db.settings).run_file(USERS_SQL)
    yield manager
    db.execute(f"DELETE FROM {db.oltp}.app_users WHERE username LIKE :p", {"p": f"test.%.{TAG}"})
    DatabaseManager.reset()


def make(users: UserManager, name: str, role: str) -> AppUser:
    return users.create(AppUser(username=f"test.{name}.{TAG}", full_name=f"Test {name}", role=role), PASSWORD)


def test_sign_in_with_the_right_password_only(users):
    user = make(users, "signin", "hr")
    assert user.must_change_password
    signed_in = users.authenticate(user.username.upper(), PASSWORD)   # usernames are case-insensitive
    assert signed_in.user_id == user.user_id and signed_in.last_login_at is not None
    with pytest.raises(AuthenticationError, match="Wrong username or password"):
        users.authenticate(user.username, "Wrong-pass-1")
    with pytest.raises(AuthenticationError, match="Wrong username or password"):
        users.authenticate(f"test.nobody.{TAG}", PASSWORD)


def test_account_locks_after_too_many_wrong_passwords(users):
    user = make(users, "lock", "viewer")
    for _ in range(MAX_FAILED_LOGINS):
        with pytest.raises(AuthenticationError):
            users.authenticate(user.username, "Wrong-pass-1")
    with pytest.raises(AuthenticationError, match="Too many wrong passwords"):
        users.authenticate(user.username, PASSWORD)          # even the right one is refused now
    users.reset_password(user.user_id, "Fresh-pass-2025")    # an admin reset unlocks
    assert users.authenticate(user.username, "Fresh-pass-2025").user_id == user.user_id


def test_inactive_accounts_cannot_sign_in(users):
    admin = make(users, "boss", "admin")
    user = make(users, "leaver", "hr")
    users.update(user.user_id, admin.user_id, is_active=False)
    with pytest.raises(AuthenticationError):
        users.authenticate(user.username, PASSWORD)


def test_duplicate_username_and_weak_password_are_refused(users):
    user = make(users, "dup", "viewer")
    with pytest.raises(BusinessRuleError, match="already taken"):
        users.create(AppUser(username=user.username, full_name="Other", role="viewer"), PASSWORD)
    with pytest.raises(ValidationError):
        users.create(AppUser(username=f"test.weak.{TAG}", full_name="Weak", role="viewer"), "short")


def test_users_cannot_change_their_own_role_or_deactivate_themselves(users):
    admin = make(users, "self", "admin")
    with pytest.raises(BusinessRuleError, match="own role"):
        users.update(admin.user_id, admin.user_id, role="viewer")
    with pytest.raises(BusinessRuleError, match="own account"):
        users.update(admin.user_id, admin.user_id, is_active=False)
    assert users.update(admin.user_id, admin.user_id, full_name="Renamed Admin").full_name == "Renamed Admin"


def test_the_last_active_admin_is_protected(users):
    # with two admins one may be demoted; the rule only bites for the last one,
    # which is only true here if the database has no real admin accounts
    first, second = make(users, "a1", "admin"), make(users, "a2", "admin")
    users.update(second.user_id, first.user_id, role="hr")
    # admins made by the other tests in this file step aside first
    for user in users.list_users():
        if user.role == "admin" and user.is_active and user.username.endswith(TAG) and user.user_id != first.user_id:
            users.update(user.user_id, first.user_id, is_active=False)
    others = [u for u in users.list_users() if u.role == "admin" and u.is_active and u.user_id != first.user_id]
    if others:
        pytest.skip("other active admins exist in this database")
    with pytest.raises(BusinessRuleError, match="last active administrator"):
        users.update(first.user_id, None, role="viewer")


def test_change_own_password_needs_the_current_one(users):
    user = make(users, "pw", "hr")
    with pytest.raises(AuthenticationError):
        users.change_password(user.user_id, "Wrong-pass-1", "Brand-new-pass-1")
    users.change_password(user.user_id, PASSWORD, "Brand-new-pass-1")
    assert not users.get(user.user_id).must_change_password
    assert users.authenticate(user.username, "Brand-new-pass-1")
