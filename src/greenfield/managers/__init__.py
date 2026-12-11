"""Data access layer: manager classes that wrap CRUD and analytics queries."""

from greenfield.managers.analytics_manager import AnalyticsManager
from greenfield.managers.base_manager import BaseManager, BusinessRuleError, NotFoundError
from greenfield.managers.employee_manager import EmployeeManager, job_change_reason
from greenfield.managers.project_manager import ProjectManager
from greenfield.managers.review_manager import ReviewManager

__all__ = [
    "AnalyticsManager", "BaseManager", "BusinessRuleError", "EmployeeManager",
    "NotFoundError", "ProjectManager", "ReviewManager", "job_change_reason",
]
