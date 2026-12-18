"""API route registration."""

from fastapi import APIRouter

from study_app.routes import auth, cases, exports, health, jobs, me, support, tasks, users
from study_app.routes.admin import (
    blocks,
    dashboard,
    operations,
    task_workspace,
    task_workspace_preview,
)
from study_app.routes.admin import (
    cases as admin_cases,
)
from study_app.routes.admin import (
    users as admin_users,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(me.router)
api_router.include_router(users.router)
api_router.include_router(cases.router)
api_router.include_router(tasks.router)
api_router.include_router(support.router)
api_router.include_router(blocks.router)
api_router.include_router(admin_users.router)
api_router.include_router(admin_cases.router)
api_router.include_router(dashboard.router)
api_router.include_router(task_workspace.router)
api_router.include_router(task_workspace_preview.router)
api_router.include_router(operations.router)
api_router.include_router(exports.router)
api_router.include_router(jobs.router)
