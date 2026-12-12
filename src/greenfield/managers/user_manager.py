"""UserManager: app accounts, sign-in and the rules around them."""

from sqlalchemy import text

from greenfield.auth import ADMIN, hash_password, needs_rehash, password_problems, verify_password
from greenfield.auth.passwords import DUMMY_HASH
from greenfield.managers.base_manager import BaseManager, BusinessRuleError, NotFoundError
from greenfield.models.base import ValidationError
from greenfield.models.user import AppUser

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15

USER_COLUMNS = ("user_id, username, full_name, role, is_active, must_change_password, failed_logins, "
                "locked_until, last_login_at, created_at")


class AuthenticationError(Exception):
    """Sign-in refused. The message is safe to show: it never says whether
    the username or the password was wrong."""


class UserManager(BaseManager):
    """Create and maintain app accounts and check passwords.

    Rules:
      * 5 wrong passwords in a row lock the account for 15 minutes
      * there is always at least one active admin (the last one can't be
        demoted or deactivated)
      * nobody can change their own role or deactivate themselves
      * accounts are deactivated, not deleted, so history stays readable
    """

    # -- reading -----------------------------------------------------------

    def get(self, user_id: int) -> AppUser:
        row = self.db.fetch_one(f"SELECT {USER_COLUMNS} FROM {self.oltp}.app_users WHERE user_id = :id",
                                {"id": user_id})
        if row is None:
            raise NotFoundError(f"User #{user_id} doesn't exist")
        return AppUser.from_row(row)

    def get_by_username(self, username: str) -> AppUser | None:
        row = self.db.fetch_one(f"SELECT {USER_COLUMNS} FROM {self.oltp}.app_users WHERE username = :u",
                                {"u": (username or "").strip().lower()})
        return AppUser.from_row(row) if row else None

    def list_users(self) -> list[AppUser]:
        rows = self.db.fetch_all(f"SELECT {USER_COLUMNS} FROM {self.oltp}.app_users "
                                 f"ORDER BY is_active DESC, role, username")
        return [AppUser.from_row(row) for row in rows]

    def count(self) -> int:
        return int(self.db.fetch_value(f"SELECT COUNT(*) FROM {self.oltp}.app_users"))

    def table_exists(self) -> bool:
        return bool(self.db.fetch_value(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = :s AND table_name = 'app_users'",
            {"s": self.oltp}))

    # -- signing in -----------------------------------------------------------

    def authenticate(self, username: str, password: str) -> AppUser:
        """Return the user if the password is right, else raise AuthenticationError."""
        row = self.db.fetch_one(
            f"""SELECT {USER_COLUMNS}, password_hash,
                       COALESCE(locked_until > NOW(), 0)                   AS locked_now,
                       GREATEST(TIMESTAMPDIFF(MINUTE, NOW(), locked_until) + 1, 1) AS minutes_left
                FROM {self.oltp}.app_users WHERE username = :u""",
            {"u": (username or "").strip().lower()})

        if row is None or not row["is_active"]:
            verify_password(password or "", DUMMY_HASH)   # same work as a real check
            raise AuthenticationError("Wrong username or password.")
        if row["locked_now"]:
            raise AuthenticationError(
                f"Too many wrong passwords. Try again in {row['minutes_left']} minute(s) "
                "or ask an administrator to reset your password.")

        if not verify_password(password or "", row["password_hash"]):
            self._record_failure(row["user_id"])
            self.log.warning("Failed sign-in for user #%s", row["user_id"])
            raise AuthenticationError("Wrong username or password.")

        new_hash = hash_password(password) if needs_rehash(row["password_hash"]) else None
        self.db.execute(
            f"""UPDATE {self.oltp}.app_users
                SET failed_logins = 0, locked_until = NULL, last_login_at = NOW()
                    {', password_hash = :h' if new_hash else ''}
                WHERE user_id = :id""",
            {"id": row["user_id"], "h": new_hash})
        self.log.info("User #%s signed in", row["user_id"])
        return self.get(row["user_id"])

    def _record_failure(self, user_id: int) -> None:
        # locked_until is set first, while failed_logins still has the old value
        self.db.execute(
            f"""UPDATE {self.oltp}.app_users
                SET locked_until  = IF(failed_logins + 1 >= :max, NOW() + INTERVAL :mins MINUTE, locked_until),
                    failed_logins = IF(failed_logins + 1 >= :max, 0, failed_logins + 1)
                WHERE user_id = :id""",
            {"id": user_id, "max": MAX_FAILED_LOGINS, "mins": LOCK_MINUTES})

    # -- changing accounts -----------------------------------------------------

    def create(self, user: AppUser, password: str, must_change_password: bool = True) -> AppUser:
        user.check()
        self._check_password(password, user.username)
        with self._friendly_errors(duplicate=f"The username '{user.username}' is already taken"):
            with self.db.transaction() as conn:
                new_id = conn.execute(text(
                    f"""INSERT INTO {self.oltp}.app_users
                            (username, full_name, role, password_hash, is_active, must_change_password)
                        VALUES (:username, :full_name, :role, :hash, :active, :must_change)"""),
                    {"username": user.username, "full_name": user.full_name, "role": user.role,
                     "hash": hash_password(password), "active": user.is_active,
                     "must_change": must_change_password}).lastrowid
        self.log.info("Created user #%s with role %s", new_id, user.role)
        return self.get(new_id)

    def update(self, user_id: int, acting_user_id: int | None, *, full_name: str | None = None,
               role: str | None = None, is_active: bool | None = None) -> AppUser:
        """Change name, role or active flag. acting_user_id is the admin doing it
        (None for command-line scripts)."""
        current = self.get(user_id)
        updated = AppUser.from_row({**current.to_dict(),
                                    **({"full_name": full_name} if full_name is not None else {}),
                                    **({"role": role} if role is not None else {}),
                                    **({"is_active": is_active} if is_active is not None else {})}).check()

        if user_id == acting_user_id:
            if updated.role != current.role:
                raise BusinessRuleError("You can't change your own role. Ask another administrator.")
            if not updated.is_active:
                raise BusinessRuleError("You can't deactivate your own account.")

        with self.db.transaction() as conn:
            losing_admin = current.role == ADMIN and current.is_active and (
                updated.role != ADMIN or not updated.is_active)
            if losing_admin:
                # lock the admin rows so two admins can't demote each other at once
                admins = conn.execute(text(
                    f"SELECT user_id FROM {self.oltp}.app_users "
                    f"WHERE role = 'admin' AND is_active = 1 FOR UPDATE")).fetchall()
                if len(admins) <= 1:
                    raise BusinessRuleError("This is the last active administrator. "
                                            "Make someone else an administrator first.")
            conn.execute(text(
                f"""UPDATE {self.oltp}.app_users
                    SET full_name = :name, role = :role, is_active = :active
                    WHERE user_id = :id"""),
                {"name": updated.full_name, "role": updated.role, "active": updated.is_active, "id": user_id})
        self.log.info("Updated user #%s (role %s, active %s)", user_id, updated.role, updated.is_active)
        return self.get(user_id)

    def reset_password(self, user_id: int, new_password: str, must_change_password: bool = True) -> None:
        """Admin sets a new password; this also unlocks the account."""
        user = self.get(user_id)
        self._check_password(new_password, user.username)
        self.db.execute(
            f"""UPDATE {self.oltp}.app_users
                SET password_hash = :h, must_change_password = :must, failed_logins = 0, locked_until = NULL
                WHERE user_id = :id""",
            {"h": hash_password(new_password), "must": must_change_password, "id": user_id})
        self.log.info("Password reset for user #%s", user_id)

    def change_password(self, user_id: int, current_password: str, new_password: str) -> None:
        """A signed-in user changes their own password."""
        stored = self.db.fetch_value(f"SELECT password_hash FROM {self.oltp}.app_users WHERE user_id = :id",
                                     {"id": user_id})
        if stored is None:
            raise NotFoundError(f"User #{user_id} doesn't exist")
        if not verify_password(current_password or "", stored):
            raise AuthenticationError("The current password is wrong.")
        if current_password == new_password:
            raise ValidationError(["The new password must be different from the current one"])
        self.reset_password(user_id, new_password, must_change_password=False)

    @staticmethod
    def _check_password(password: str, username: str) -> None:
        problems = password_problems(password or "", username)
        if problems:
            raise ValidationError(problems)
