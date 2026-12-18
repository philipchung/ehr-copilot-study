"""Admin route package."""

from study_app.routes.admin import (
    blocks,
    cases,
    dashboard,
    operations,
    task_workspace,
    task_workspace_preview,
    users,
)

__all__ = [
    "blocks",
    "cases",
    "dashboard",
    "operations",
    "task_workspace",
    "task_workspace_preview",
    "users",
]
