"""Manager rules that are checked before anything reaches MySQL."""

import pytest

from greenfield.managers import BusinessRuleError, EmployeeManager, ReviewManager, job_change_reason


class NoDatabase:
    """Stands in for DatabaseManager; any real query would fail the test."""
    oltp, dw = "gf_oltp", "gf_dw"

    def __getattr__(self, name):
        raise AssertionError(f"database was used: {name}")


@pytest.mark.parametrize("old_dept, new_dept, old_level, new_level, old_role, new_role, expected", [
    (1, 2, 2, 2, 10, 4, "department_transfer"),
    (1, 1, 2, 3, 10, 10, "promotion"),
    (1, 1, 2, 2, 10, 11, "promotion"),
    (1, 1, 2, 2, 10, 10, "salary_revision"),
])
def test_job_change_reason(old_dept, new_dept, old_level, new_level, old_role, new_role, expected):
    assert job_change_reason(old_dept, new_dept, old_level, new_level, old_role, new_role) == expected


def test_job_fields_cannot_be_changed_as_profile_data():
    manager = EmployeeManager(db=NoDatabase())
    with pytest.raises(BusinessRuleError, match="change_job"):
        manager.update_profile(1, monthly_income=9000)
    with pytest.raises(BusinessRuleError):
        manager.update_profile(1, exit_date="2025-01-01")


def test_review_date_cannot_be_edited():
    with pytest.raises(BusinessRuleError, match="delete the review"):
        ReviewManager(db=NoDatabase()).update(1, review_date="2025-01-01")
