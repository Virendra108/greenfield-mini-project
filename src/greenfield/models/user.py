"""AppUser: one login account for the Streamlit app."""

import re
from dataclasses import dataclass
from datetime import datetime

from greenfield.auth.roles import ROLE_LABELS, ROLES
from greenfield.models.base import Entity, check_required

USERNAME_PATTERN = re.compile(r"^[a-z0-9._-]{3,50}$")


@dataclass
class AppUser(Entity):
    """An app account. The password hash is deliberately not part of it:
    it stays inside UserManager and never reaches a page or a log line."""

    username: str
    full_name: str
    role: str = "viewer"
    user_id: int | None = None
    is_active: bool = True
    must_change_password: bool = True
    failed_logins: int = 0
    locked_until: datetime | None = None
    last_login_at: datetime | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        self.username = (self.username or "").strip().lower()
        self.full_name = (self.full_name or "").strip()
        self.is_active = bool(self.is_active)
        self.must_change_password = bool(self.must_change_password)

    def validate(self) -> list[str]:
        errors: list[str] = []
        check_required(errors, "Username", self.username)
        if self.username and not USERNAME_PATTERN.match(self.username):
            errors.append("Username must be 3-50 characters: lower-case letters, digits, '.', '_' or '-'")
        check_required(errors, "Full name", self.full_name)
        if len(self.full_name) > 100:
            errors.append("Full name must be at most 100 characters")
        if self.role not in ROLES:
            errors.append(f"Role must be one of {', '.join(ROLES)} (got {self.role})")
        return errors

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    def is_locked(self, now: datetime | None = None) -> bool:
        return self.locked_until is not None and self.locked_until > (now or datetime.now())
