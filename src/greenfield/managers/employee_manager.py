"""CRUD for employees, including job changes tracked as SCD Type 2."""

import dataclasses
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import text

from greenfield.managers.base_manager import BaseManager, BusinessRuleError, NotFoundError
from greenfield.models import JOB_FIELDS, Employee, ValidationError
from greenfield.models.base import to_date

# columns written on insert (everything except the id and the read-only names)
_INSERT_COLUMNS = (
    "first_name", "last_name", "email", "gender", "age", "marital_status", "city",
    "education", "education_field", "business_travel", "distance_from_home",
    "job_role_id", "job_level", "monthly_income", "over_time", "stock_option_level",
    "job_involvement", "relationship_satisfaction", "work_life_balance",
    "num_companies_worked", "total_working_years", "training_times_last_year",
    "hire_date", "exit_date",
)

# fields update_profile() may change. Job fields go through change_job() so a
# new version is recorded; hire/exit dates have their own methods.
PROFILE_FIELDS = tuple(c for c in _INSERT_COLUMNS if c not in JOB_FIELDS + ("hire_date", "exit_date"))


def job_change_reason(old_department: int, new_department: int,
                      old_level: int, new_level: int,
                      old_role: int, new_role: int) -> str:
    """Pick the change_reason stored in employee_role_history."""
    if new_department != old_department:
        return "department_transfer"
    if new_level > old_level or new_role != old_role:
        return "promotion"
    return "salary_revision"


class EmployeeManager(BaseManager):

    def _select(self) -> str:
        return f"""
            SELECT e.*, r.job_role_name, d.department_id, d.department_name
            FROM {self.oltp}.employees e
            JOIN {self.oltp}.job_roles r   ON r.job_role_id = e.job_role_id
            JOIN {self.oltp}.departments d ON d.department_id = r.department_id
        """

    # -- read ---------------------------------------------------------------

    def get(self, employee_id: int) -> Employee:
        row = self.db.fetch_one(self._select() + " WHERE e.employee_id = :id", {"id": employee_id})
        if row is None:
            raise NotFoundError(f"Employee {employee_id} not found")
        return Employee.from_row(row)

    def _filters(self, search: str | None, department_id: int | None,
                 job_role_id: int | None, active_only: bool) -> tuple[str, dict]:
        conditions, params = ["1 = 1"], {}
        if search:
            conditions.append("(CONCAT(e.first_name, ' ', e.last_name) LIKE :q OR e.email LIKE :q)")
            params["q"] = f"%{search.strip()}%"
        if department_id is not None:
            conditions.append("d.department_id = :dept")
            params["dept"] = department_id
        if job_role_id is not None:
            conditions.append("e.job_role_id = :role")
            params["role"] = job_role_id
        if active_only:
            conditions.append("(e.exit_date IS NULL OR e.exit_date > CURDATE())")
        return " WHERE " + " AND ".join(conditions), params

    def search(self, search: str | None = None, department_id: int | None = None,
               job_role_id: int | None = None, active_only: bool = False,
               limit: int = 50, offset: int = 0) -> list[Employee]:
        where, params = self._filters(search, department_id, job_role_id, active_only)
        params.update(limit=int(limit), offset=int(offset))
        rows = self.db.fetch_all(
            self._select() + where + " ORDER BY e.employee_id DESC LIMIT :limit OFFSET :offset", params)
        return [Employee.from_row(row) for row in rows]

    def count(self, search: str | None = None, department_id: int | None = None,
              job_role_id: int | None = None, active_only: bool = False) -> int:
        where, params = self._filters(search, department_id, job_role_id, active_only)
        sql = f"""SELECT COUNT(*) FROM {self.oltp}.employees e
                  JOIN {self.oltp}.job_roles r   ON r.job_role_id = e.job_role_id
                  JOIN {self.oltp}.departments d ON d.department_id = r.department_id"""
        return int(self.db.fetch_value(sql + where, params))

    def departments(self) -> list[dict]:
        return self.db.fetch_all(
            f"SELECT department_id, department_name FROM {self.oltp}.departments ORDER BY department_name")

    def job_roles(self, department_id: int | None = None) -> list[dict]:
        sql = f"""SELECT r.job_role_id, r.job_role_name, d.department_id, d.department_name
                  FROM {self.oltp}.job_roles r
                  JOIN {self.oltp}.departments d ON d.department_id = r.department_id"""
        if department_id is not None:
            return self.db.fetch_all(sql + " WHERE d.department_id = :dept ORDER BY r.job_role_name",
                                     {"dept": department_id})
        return self.db.fetch_all(sql + " ORDER BY d.department_name, r.job_role_name")

    def job_history(self, employee_id: int) -> pd.DataFrame:
        """OLTP job versions of one employee, oldest first."""
        return self.db.fetch_df(
            f"""SELECT h.history_id, d.department_name, r.job_role_name, h.job_level,
                       h.monthly_income, h.valid_from, h.valid_to, h.change_reason
                FROM {self.oltp}.employee_role_history h
                JOIN {self.oltp}.job_roles r   ON r.job_role_id = h.job_role_id
                JOIN {self.oltp}.departments d ON d.department_id = r.department_id
                WHERE h.employee_id = :id ORDER BY h.valid_from""",
            {"id": employee_id})

    def warehouse_versions(self, employee_id: int) -> pd.DataFrame:
        """The SCD2 rows of one employee in dim_employee, oldest first."""
        return self.db.fetch_df(
            f"""SELECT employee_key, department_name, job_role, job_level, monthly_income,
                       start_date, end_date, is_current
                FROM {self.dw}.dim_employee WHERE employee_id = :id ORDER BY start_date""",
            {"id": employee_id})

    # -- create -------------------------------------------------------------

    def create(self, employee: Employee) -> Employee:
        """Hire someone: the employee row and their first history row are saved together."""
        employee.check()
        self._department_of_role(employee.job_role_id)   # fails early on an unknown role

        values = {column: getattr(employee, column) for column in _INSERT_COLUMNS}
        with self._friendly_errors(duplicate=f"Email {employee.email} is already used by another employee"):
            with self.db.transaction() as conn:
                result = conn.execute(text(
                    f"INSERT INTO {self.oltp}.employees ({', '.join(_INSERT_COLUMNS)}) "
                    f"VALUES ({', '.join(':' + c for c in _INSERT_COLUMNS)})"), values)
                new_id = result.lastrowid
                conn.execute(text(
                    f"""INSERT INTO {self.oltp}.employee_role_history
                        (employee_id, job_role_id, job_level, monthly_income, valid_from, change_reason)
                        VALUES (:id, :role, :level, :income, :start, 'hire')"""),
                    {"id": new_id, "role": employee.job_role_id, "level": employee.job_level,
                     "income": employee.monthly_income, "start": employee.hire_date})

        self.log.info("Created employee %s (%s)", new_id, employee.full_name)
        self._refresh_employee_in_warehouse(new_id)
        return self.get(new_id)

    # -- update -------------------------------------------------------------

    def update_profile(self, employee_id: int, **changes) -> Employee:
        """Change personal details (name, email, city, ...). Not tracked as history."""
        unknown = set(changes) - set(PROFILE_FIELDS)
        if unknown:
            raise BusinessRuleError(
                f"Can't change {', '.join(sorted(unknown))} here: job changes go through "
                "change_job(), leaving through deactivate()")

        current = self.get(employee_id)
        updated = dataclasses.replace(current, **changes).check()
        changed = {c: getattr(updated, c) for c in changes if getattr(updated, c) != getattr(current, c)}
        if not changed:
            return current

        assignments = ", ".join(f"{column} = :{column}" for column in changed)
        with self._friendly_errors(duplicate=f"Email {updated.email} is already used by another employee"):
            self.db.execute(f"UPDATE {self.oltp}.employees SET {assignments} WHERE employee_id = :id",
                            {**changed, "id": employee_id})

        # Type 1 attributes: sp_load_dim_employee overwrites them on every version
        self._refresh_employee_in_warehouse(employee_id)
        return self.get(employee_id)

    def change_job(self, employee_id: int, effective_date: date | str | None = None,
                   job_role_id: int | None = None, job_level: int | None = None,
                   monthly_income: int | None = None, reason: str | None = None) -> Employee:
        """Transfer, promote or give a raise. Creates a new SCD Type 2 version.

        In OLTP the open history row is closed the day before effective_date
        and a new one is opened. The warehouse then closes the old dim_employee
        row (is_current = 0) and adds a new one with a new surrogate key.
        """
        effective = to_date(effective_date) or date.today()
        if effective > date.today():
            raise ValidationError(["A job change can't take effect in the future"])

        with self.db.transaction() as conn:
            # FOR UPDATE locks the rows, so two people can't change the same employee at once
            current = conn.execute(text(
                f"""SELECT e.employee_id, e.job_role_id, e.job_level, e.monthly_income, e.hire_date,
                           e.exit_date, r.department_id
                    FROM {self.oltp}.employees e
                    JOIN {self.oltp}.job_roles r ON r.job_role_id = e.job_role_id
                    WHERE e.employee_id = :id FOR UPDATE"""), {"id": employee_id}).mappings().first()
            if current is None:
                raise NotFoundError(f"Employee {employee_id} not found")
            if current["exit_date"] is not None and current["exit_date"] <= effective:
                raise BusinessRuleError("This employee has left; their job can't be changed any more")

            open_version = conn.execute(text(
                f"""SELECT history_id, valid_from FROM {self.oltp}.employee_role_history
                    WHERE employee_id = :id AND valid_to IS NULL FOR UPDATE"""),
                {"id": employee_id}).mappings().first()
            if open_version is None:
                raise BusinessRuleError(f"Employee {employee_id} has no current job in the history table")
            if effective <= open_version["valid_from"]:
                raise BusinessRuleError(
                    f"The change must take effect after {open_version['valid_from']}, "
                    "when the current job started")

            new_role = job_role_id if job_role_id is not None else current["job_role_id"]
            new_level = job_level if job_level is not None else current["job_level"]
            new_income = monthly_income if monthly_income is not None else current["monthly_income"]
            if (new_role, new_level, new_income) == (
                    current["job_role_id"], current["job_level"], current["monthly_income"]):
                raise BusinessRuleError("Nothing changed: give a new role, level or income")

            errors = []
            if not 1 <= int(new_level) <= 5:
                errors.append("Job level must be between 1 and 5")
            if int(new_income) <= 0:
                errors.append("Monthly income must be greater than 0")
            if errors:
                raise ValidationError(errors)

            new_department = self._department_of_role(new_role, conn)
            reason = reason or job_change_reason(current["department_id"], new_department,
                                                 current["job_level"], new_level,
                                                 current["job_role_id"], new_role)

            conn.execute(text(
                f"UPDATE {self.oltp}.employee_role_history SET valid_to = :end WHERE history_id = :hid"),
                {"end": effective - timedelta(days=1), "hid": open_version["history_id"]})
            conn.execute(text(
                f"""INSERT INTO {self.oltp}.employee_role_history
                    (employee_id, job_role_id, job_level, monthly_income, valid_from, change_reason)
                    VALUES (:id, :role, :level, :income, :start, :reason)"""),
                {"id": employee_id, "role": new_role, "level": new_level, "income": new_income,
                 "start": effective, "reason": reason})
            conn.execute(text(
                f"""UPDATE {self.oltp}.employees
                    SET job_role_id = :role, job_level = :level, monthly_income = :income
                    WHERE employee_id = :id"""),
                {"id": employee_id, "role": new_role, "level": new_level, "income": new_income})

        self.log.info("Employee %s: %s from %s", employee_id, reason, effective)
        # reviews from the effective date on now belong to the new version
        self._refresh_employee_in_warehouse(employee_id, facts_from=effective)
        return self.get(employee_id)

    def deactivate(self, employee_id: int, exit_date: date | str | None = None) -> Employee:
        """Record that someone left. Their open project assignments end that day too."""
        exit_on = to_date(exit_date) or date.today()
        current = self.get(employee_id)
        if exit_on < current.hire_date:
            raise ValidationError(["Exit date can't be before the hire date"])
        if current.exit_date is not None:
            raise BusinessRuleError(f"{current.full_name} already left on {current.exit_date}")

        with self.db.transaction() as conn:
            conn.execute(text(f"UPDATE {self.oltp}.employees SET exit_date = :exit WHERE employee_id = :id"),
                         {"exit": exit_on, "id": employee_id})
            conn.execute(text(
                f"""UPDATE {self.oltp}.project_assignments SET end_date = :exit
                    WHERE employee_id = :id AND start_date <= :exit
                      AND (end_date IS NULL OR end_date > :exit)"""),
                {"exit": exit_on, "id": employee_id})

        self._refresh_employee_in_warehouse(employee_id)
        return self.get(employee_id)

    # -- delete -------------------------------------------------------------

    def delete(self, employee_id: int) -> None:
        """Remove an employee entered by mistake.

        Only allowed while they have no reviews or project assignments;
        people who really worked here are deactivated instead, so their
        history stays in the reports.
        """
        employee = self.get(employee_id)
        linked = self.db.fetch_one(
            f"""SELECT (SELECT COUNT(*) FROM {self.oltp}.performance_reviews WHERE employee_id = :id) AS reviews,
                       (SELECT COUNT(*) FROM {self.oltp}.project_assignments WHERE employee_id = :id) AS assignments""",
            {"id": employee_id})
        if linked["reviews"] or linked["assignments"]:
            raise BusinessRuleError(
                f"{employee.full_name} has {linked['reviews']} review(s) and {linked['assignments']} "
                "assignment(s). Use deactivate() instead of deleting.")

        with self.db.transaction() as conn:
            conn.execute(text(f"DELETE FROM {self.dw}.dim_employee WHERE employee_id = :id"), {"id": employee_id})
            conn.execute(text(f"DELETE FROM {self.oltp}.employee_role_history WHERE employee_id = :id"),
                         {"id": employee_id})
            conn.execute(text(f"DELETE FROM {self.oltp}.employees WHERE employee_id = :id"), {"id": employee_id})
        self.log.info("Deleted employee %s", employee_id)

    # -- helpers ------------------------------------------------------------

    def _department_of_role(self, job_role_id: int, conn=None) -> int:
        sql = text(f"SELECT department_id FROM {self.oltp}.job_roles WHERE job_role_id = :role")
        if conn is not None:
            department = conn.execute(sql, {"role": job_role_id}).scalar()
        else:
            department = self.db.fetch_value(sql.text, {"role": job_role_id})
        if department is None:
            raise BusinessRuleError(f"Job role {job_role_id} doesn't exist")
        return int(department)
