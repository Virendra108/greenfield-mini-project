"""Password hashing, role permissions and the AppUser entity (no database needed)."""

from datetime import datetime, timedelta

from greenfield.auth import (
    ADMIN, ADMIN_TOOLS, DELETE_DATA, EDIT_DATA, HR, MANAGE_USERS, ROLES, VIEW_DASHBOARDS, VIEWER, can,
    hash_password, needs_rehash, password_problems, verify_password,
)
from greenfield.models import AppUser


def test_hash_verifies_only_the_right_password():
    stored = hash_password("Correct-horse-1")
    assert stored.startswith("scrypt$")
    assert "Correct-horse-1" not in stored
    assert verify_password("Correct-horse-1", stored)
    assert not verify_password("correct-horse-1", stored)
    assert not verify_password("", stored)


def test_same_password_gets_a_different_salt_each_time():
    assert hash_password("Same-pass-1") != hash_password("Same-pass-1")


def test_broken_or_foreign_hashes_never_verify():
    for stored in ("", "plain-text", "bcrypt$x$y$z$a$b", "scrypt$1$2$3$!!$??"):
        assert not verify_password("anything", stored)


def test_old_cost_settings_ask_for_a_rehash():
    assert not needs_rehash(hash_password("Fresh-pass-1"))
    assert needs_rehash("scrypt$1024$8$1$c2FsdA==$aGFzaA==")
    assert needs_rehash("garbage")


def test_password_rules():
    assert password_problems("Good-pass-9") == []
    assert password_problems("short1")                       # too short
    assert password_problems("onlyletters")                  # letters only
    assert password_problems("1234567890")                   # digits only
    assert password_problems("asha.patil-2025", "asha.patil")  # contains the username


def test_role_permissions():
    assert ROLES == (ADMIN, HR, VIEWER)
    assert all(can(ADMIN, p) for p in (VIEW_DASHBOARDS, EDIT_DATA, DELETE_DATA, ADMIN_TOOLS, MANAGE_USERS))
    assert can(HR, VIEW_DASHBOARDS) and can(HR, EDIT_DATA)
    assert not any(can(HR, p) for p in (DELETE_DATA, ADMIN_TOOLS, MANAGE_USERS))
    assert can(VIEWER, VIEW_DASHBOARDS)
    assert not any(can(VIEWER, p) for p in (EDIT_DATA, DELETE_DATA, ADMIN_TOOLS, MANAGE_USERS))
    assert not can(None, VIEW_DASHBOARDS) and not can("superuser", VIEW_DASHBOARDS)


def test_app_user_cleans_and_validates_input():
    user = AppUser(username="  Asha.Patil ", full_name=" Asha Patil ", role="hr")
    assert user.username == "asha.patil" and user.full_name == "Asha Patil"
    assert user.is_valid and user.role_label == "HR"

    bad = AppUser(username="a b", full_name="", role="boss")
    problems = " ".join(bad.validate())
    assert "Username" in problems and "Full name" in problems and "Role" in problems


def test_lock_is_only_active_until_the_set_time():
    now = datetime(2026, 1, 1, 12, 0)
    user = AppUser(username="hr.user", full_name="HR User", locked_until=now + timedelta(minutes=5))
    assert user.is_locked(now)
    assert not user.is_locked(now + timedelta(minutes=6))
    assert not AppUser(username="hr.user", full_name="HR User").is_locked(now)
