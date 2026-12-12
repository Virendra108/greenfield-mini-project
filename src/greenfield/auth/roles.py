"""Who may do what in the app.

Pages and buttons ask can(role, permission) instead of checking role names,
so changing what a role is allowed to do means editing only this table.
"""

ADMIN, HR, VIEWER = "admin", "hr", "viewer"
ROLES = (ADMIN, HR, VIEWER)

ROLE_LABELS = {
    ADMIN: "Administrator",
    HR: "HR",
    VIEWER: "Viewer (read-only)",
}

VIEW_DASHBOARDS = "view_dashboards"
EDIT_DATA = "edit_data"            # add and update employees, projects, reviews
DELETE_DATA = "delete_data"        # remove records entered by mistake
ADMIN_TOOLS = "admin_tools"        # data quality checks, warehouse refresh
MANAGE_USERS = "manage_users"      # create accounts, change roles, reset passwords

PERMISSIONS: dict[str, frozenset[str]] = {
    ADMIN: frozenset({VIEW_DASHBOARDS, EDIT_DATA, DELETE_DATA, ADMIN_TOOLS, MANAGE_USERS}),
    HR: frozenset({VIEW_DASHBOARDS, EDIT_DATA}),
    VIEWER: frozenset({VIEW_DASHBOARDS}),
}


def can(role: str | None, permission: str) -> bool:
    """True if the role has the permission. Unknown roles have none."""
    return permission in PERMISSIONS.get(role or "", frozenset())
