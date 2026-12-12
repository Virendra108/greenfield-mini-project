"""Data access layer: manager classes that wrap CRUD and analytics queries."""

from greenfield.managers.analytics_manager import AnalyticsManager
from greenfield.managers.base_manager import BaseManager, BusinessRuleError, NotFoundError
from greenfield.managers.employee_manager import EmployeeManager, job_change_reason
from greenfield.managers.insights_manager import InsightsManager, ReviewFilter
from greenfield.managers.project_manager import ProjectManager
from greenfield.managers.review_manager import ReviewManager
from greenfield.managers.user_manager import AuthenticationError, UserManager

__all__ = [
    "AnalyticsManager", "AuthenticationError", "BaseManager", "BusinessRuleError", "EmployeeManager",
    "InsightsManager", "NotFoundError", "ProjectManager", "ReviewFilter", "ReviewManager", "UserManager",
    "job_change_reason",
]
