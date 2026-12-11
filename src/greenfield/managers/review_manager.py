"""CRUD for performance reviews. Every change is pushed to the fact table."""

import dataclasses

import pandas as pd
from sqlalchemy import text

from greenfield.managers.base_manager import BaseManager, BusinessRuleError, NotFoundError
from greenfield.models import PerformanceReview

_INSERT_COLUMNS = (
    "employee_id", "project_id", "review_date", "review_cycle", "performance_rating",
    "review_score", "job_satisfaction", "environment_satisfaction", "salary_hike_pct",
)
# employee and date identify the review; to change them, delete and re-create it
EDITABLE_FIELDS = ("project_id", "review_cycle", "performance_rating", "review_score",
                   "job_satisfaction", "environment_satisfaction", "salary_hike_pct")


class ReviewManager(BaseManager):

    def _select(self) -> str:
        return f"""
            SELECT r.*, CONCAT(e.first_name, ' ', e.last_name) AS employee_name, p.project_name
            FROM {self.oltp}.performance_reviews r
            JOIN {self.oltp}.employees e     ON e.employee_id = r.employee_id
            LEFT JOIN {self.oltp}.projects p ON p.project_id = r.project_id
        """

    def get(self, review_id: int) -> PerformanceReview:
        row = self.db.fetch_one(self._select() + " WHERE r.review_id = :id", {"id": review_id})
        if row is None:
            raise NotFoundError(f"Review {review_id} not found")
        return PerformanceReview.from_row(row)

    def for_employee(self, employee_id: int) -> list[PerformanceReview]:
        rows = self.db.fetch_all(self._select() + " WHERE r.employee_id = :id ORDER BY r.review_date DESC",
                                 {"id": employee_id})
        return [PerformanceReview.from_row(row) for row in rows]

    def recent(self, limit: int = 20) -> pd.DataFrame:
        return self.db.fetch_df(
            self._select() + " ORDER BY r.review_date DESC, r.review_id DESC LIMIT :limit",
            {"limit": int(limit)})

    def create(self, review: PerformanceReview) -> PerformanceReview:
        review.check()
        self._check_employee_and_project(review)

        values = {column: getattr(review, column) for column in _INSERT_COLUMNS}
        with self._friendly_errors(
                duplicate=f"Employee {review.employee_id} already has a review on {review.review_date}"):
            with self.db.transaction() as conn:
                new_id = conn.execute(text(
                    f"INSERT INTO {self.oltp}.performance_reviews ({', '.join(_INSERT_COLUMNS)}) "
                    f"VALUES ({', '.join(':' + c for c in _INSERT_COLUMNS)})"), values).lastrowid

        # the fact loader picks up every review that isn't in the warehouse yet
        self._load_new_facts()
        return self.get(new_id)

    def update(self, review_id: int, **changes) -> PerformanceReview:
        unknown = set(changes) - set(EDITABLE_FIELDS)
        if unknown:
            raise BusinessRuleError(
                f"Can't change {', '.join(sorted(unknown))}: delete the review and enter it again")
        current = self.get(review_id)
        updated = dataclasses.replace(current, **changes).check()
        changed = {c: getattr(updated, c) for c in changes if getattr(updated, c) != getattr(current, c)}
        if not changed:
            return current
        if "project_id" in changed:
            self._check_employee_and_project(updated)

        assignments = ", ".join(f"{column} = :{column}" for column in changed)
        with self.db.transaction() as conn:
            conn.execute(text(f"UPDATE {self.oltp}.performance_reviews SET {assignments} WHERE review_id = :id"),
                         {**changed, "id": review_id})
            # fact rows are never updated in place: drop it and let the loader rebuild it
            conn.execute(text(f"DELETE FROM {self.dw}.fact_performance_reviews WHERE review_id = :id"),
                         {"id": review_id})
        self._load_new_facts()
        return self.get(review_id)

    def delete(self, review_id: int) -> None:
        self.get(review_id)
        with self.db.transaction() as conn:
            conn.execute(text(f"DELETE FROM {self.dw}.fact_performance_reviews WHERE review_id = :id"),
                         {"id": review_id})
            conn.execute(text(f"DELETE FROM {self.oltp}.performance_reviews WHERE review_id = :id"),
                         {"id": review_id})

    def _check_employee_and_project(self, review: PerformanceReview) -> None:
        person = self.db.fetch_one(
            f"SELECT hire_date, exit_date FROM {self.oltp}.employees WHERE employee_id = :id",
            {"id": review.employee_id})
        if person is None:
            raise NotFoundError(f"Employee {review.employee_id} not found")
        if review.review_date < person["hire_date"]:
            raise BusinessRuleError(f"The employee was hired on {person['hire_date']}, after this review date")
        if person["exit_date"] is not None and review.review_date > person["exit_date"]:
            raise BusinessRuleError(f"The employee left on {person['exit_date']}, before this review date")
        if review.project_id is not None:
            exists = self.db.fetch_value(f"SELECT 1 FROM {self.oltp}.projects WHERE project_id = :id",
                                         {"id": review.project_id})
            if not exists:
                raise NotFoundError(f"Project {review.project_id} not found")
