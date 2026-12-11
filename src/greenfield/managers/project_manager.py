"""CRUD for projects and for assigning employees to them."""

import dataclasses
from datetime import date

import pandas as pd
from sqlalchemy import text

from greenfield.managers.base_manager import BaseManager, BusinessRuleError, NotFoundError
from greenfield.models import PROJECT_ROLES, Project, ValidationError
from greenfield.models.base import to_date

PROJECT_FIELDS = ("project_name", "department_id", "status", "start_date", "end_date")
OPEN_END = date(9999, 12, 31)


class ProjectManager(BaseManager):

    def _select(self) -> str:
        return f"""
            SELECT p.*, d.department_name
            FROM {self.oltp}.projects p
            JOIN {self.oltp}.departments d ON d.department_id = p.department_id
        """

    # -- projects -----------------------------------------------------------

    def get(self, project_id: int) -> Project:
        row = self.db.fetch_one(self._select() + " WHERE p.project_id = :id", {"id": project_id})
        if row is None:
            raise NotFoundError(f"Project {project_id} not found")
        return Project.from_row(row)

    def search(self, search: str | None = None, status: str | None = None,
               department_id: int | None = None, limit: int = 100) -> list[Project]:
        conditions, params = ["1 = 1"], {"limit": int(limit)}
        if search:
            conditions.append("p.project_name LIKE :q")
            params["q"] = f"%{search.strip()}%"
        if status:
            conditions.append("p.status = :status")
            params["status"] = status
        if department_id is not None:
            conditions.append("p.department_id = :dept")
            params["dept"] = department_id
        rows = self.db.fetch_all(
            self._select() + " WHERE " + " AND ".join(conditions)
            + " ORDER BY p.start_date DESC, p.project_id DESC LIMIT :limit", params)
        return [Project.from_row(row) for row in rows]

    def create(self, project: Project) -> Project:
        project.check()
        values = {column: getattr(project, column) for column in PROJECT_FIELDS}
        with self._friendly_errors(duplicate=f"A project called '{project.project_name}' already exists",
                                   missing_link=f"Department {project.department_id} doesn't exist"):
            with self.db.transaction() as conn:
                new_id = conn.execute(text(
                    f"INSERT INTO {self.oltp}.projects ({', '.join(PROJECT_FIELDS)}) "
                    f"VALUES ({', '.join(':' + c for c in PROJECT_FIELDS)})"), values).lastrowid
        self._refresh_projects_in_warehouse()
        return self.get(new_id)

    def update(self, project_id: int, **changes) -> Project:
        unknown = set(changes) - set(PROJECT_FIELDS)
        if unknown:
            raise BusinessRuleError(f"Unknown project field(s): {', '.join(sorted(unknown))}")
        current = self.get(project_id)
        updated = dataclasses.replace(current, **changes).check()
        changed = {c: getattr(updated, c) for c in changes if getattr(updated, c) != getattr(current, c)}
        if not changed:
            return current

        assignments = ", ".join(f"{column} = :{column}" for column in changed)
        with self._friendly_errors(duplicate=f"A project called '{updated.project_name}' already exists",
                                   missing_link=f"Department {updated.department_id} doesn't exist"):
            self.db.execute(f"UPDATE {self.oltp}.projects SET {assignments} WHERE project_id = :id",
                            {**changed, "id": project_id})
        self._refresh_projects_in_warehouse()
        return self.get(project_id)

    def delete(self, project_id: int) -> None:
        """Only for projects created by mistake: nobody assigned, never reviewed."""
        project = self.get(project_id)
        linked = self.db.fetch_one(
            f"""SELECT (SELECT COUNT(*) FROM {self.oltp}.project_assignments WHERE project_id = :id) AS assignments,
                       (SELECT COUNT(*) FROM {self.oltp}.performance_reviews WHERE project_id = :id) AS reviews""",
            {"id": project_id})
        if linked["assignments"] or linked["reviews"]:
            raise BusinessRuleError(
                f"'{project.project_name}' has {linked['assignments']} assignment(s) and "
                f"{linked['reviews']} review(s). Set its status to Completed instead.")
        with self.db.transaction() as conn:
            conn.execute(text(f"DELETE FROM {self.dw}.dim_project WHERE project_id = :id"), {"id": project_id})
            conn.execute(text(f"DELETE FROM {self.oltp}.projects WHERE project_id = :id"), {"id": project_id})

    # -- assignments --------------------------------------------------------

    def allocation(self, employee_id: int, start: date, end: date | None = None,
                   exclude_assignment: int | None = None, conn=None) -> int:
        """Total % the employee is booked for at any time between start and end."""
        sql = f"""SELECT COALESCE(SUM(allocation_pct), 0)
                  FROM {self.oltp}.project_assignments
                  WHERE employee_id = :emp
                    AND start_date <= :end
                    AND COALESCE(end_date, :open_end) >= :start
                    AND assignment_id <> :skip"""
        params = {"emp": employee_id, "start": start, "end": end or OPEN_END,
                  "open_end": OPEN_END, "skip": exclude_assignment or 0}
        if conn is not None:
            return int(conn.execute(text(sql), params).scalar())
        return int(self.db.fetch_value(sql, params))

    def assign(self, employee_id: int, project_id: int, project_role: str, allocation_pct: int,
               start_date: date | str | None = None, end_date: date | str | None = None) -> int:
        """Put an employee on a project. Returns the new assignment_id.

        Rules: active employee, project not completed, 1-100% allocation and
        never more than 100% in total for overlapping assignments.
        """
        start = to_date(start_date) or date.today()
        end = to_date(end_date)
        errors = []
        if project_role not in PROJECT_ROLES:
            errors.append(f"Project role must be one of {', '.join(PROJECT_ROLES)}")
        if not 1 <= int(allocation_pct) <= 100:
            errors.append("Allocation must be between 1 and 100%")
        if end is not None and end < start:
            errors.append("End date can't be before the start date")
        if errors:
            raise ValidationError(errors)

        project = self.get(project_id)
        if project.status == "Completed":
            raise BusinessRuleError(f"'{project.project_name}' is completed; nobody can join it")
        if start < project.start_date:
            raise BusinessRuleError(f"'{project.project_name}' only starts on {project.start_date}")

        with self._friendly_errors(duplicate="This employee already joined this project on that date"):
            with self.db.transaction() as conn:
                # lock the employee row so two bookings can't both squeeze under 100%
                person = conn.execute(text(
                    f"""SELECT first_name, last_name, hire_date, exit_date FROM {self.oltp}.employees
                        WHERE employee_id = :id FOR UPDATE"""), {"id": employee_id}).mappings().first()
                if person is None:
                    raise NotFoundError(f"Employee {employee_id} not found")
                if person["exit_date"] is not None and person["exit_date"] <= start:
                    raise BusinessRuleError("This employee has left the company")
                if start < person["hire_date"]:
                    raise BusinessRuleError("The assignment can't start before the hire date")

                booked = self.allocation(employee_id, start, end, conn=conn)
                if booked + int(allocation_pct) > 100:
                    raise BusinessRuleError(
                        f"{person['first_name']} {person['last_name']} is already booked for {booked}% "
                        f"in that period; adding {allocation_pct}% would go over 100%")

                return conn.execute(text(
                    f"""INSERT INTO {self.oltp}.project_assignments
                        (employee_id, project_id, project_role, allocation_pct, start_date, end_date)
                        VALUES (:emp, :proj, :role, :pct, :start, :end)"""),
                    {"emp": employee_id, "proj": project_id, "role": project_role,
                     "pct": int(allocation_pct), "start": start, "end": end}).lastrowid

    def end_assignment(self, assignment_id: int, end_date: date | str | None = None) -> None:
        end = to_date(end_date) or date.today()
        row = self.db.fetch_one(
            f"SELECT start_date, end_date FROM {self.oltp}.project_assignments WHERE assignment_id = :id",
            {"id": assignment_id})
        if row is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        if end < row["start_date"]:
            raise ValidationError(["End date can't be before the start date"])
        self.db.execute(f"UPDATE {self.oltp}.project_assignments SET end_date = :end WHERE assignment_id = :id",
                        {"end": end, "id": assignment_id})

    def team(self, project_id: int, current_only: bool = False) -> pd.DataFrame:
        sql = f"""SELECT a.assignment_id, a.employee_id,
                         CONCAT(e.first_name, ' ', e.last_name) AS employee_name,
                         a.project_role, a.allocation_pct, a.start_date, a.end_date
                  FROM {self.oltp}.project_assignments a
                  JOIN {self.oltp}.employees e ON e.employee_id = a.employee_id
                  WHERE a.project_id = :id"""
        if current_only:
            sql += " AND (a.end_date IS NULL OR a.end_date >= CURDATE())"
        return self.db.fetch_df(sql + " ORDER BY a.start_date, employee_name", {"id": project_id})

    def assignments_for(self, employee_id: int) -> pd.DataFrame:
        return self.db.fetch_df(
            f"""SELECT a.assignment_id, a.project_id, p.project_name, p.status AS project_status,
                       a.project_role, a.allocation_pct, a.start_date, a.end_date
                FROM {self.oltp}.project_assignments a
                JOIN {self.oltp}.projects p ON p.project_id = a.project_id
                WHERE a.employee_id = :id ORDER BY a.start_date DESC""",
            {"id": employee_id})

    def _refresh_projects_in_warehouse(self) -> None:
        # only ~500 rows, so the whole dimension is upserted
        self.db.call_procedure(f"{self.dw}.sp_load_dim_project")
