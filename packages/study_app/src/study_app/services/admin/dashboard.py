"""Admin dashboard domain service surface."""

from study_app.services.admin.analytics import build_admin_dashboard_analytics
from study_app.services.admin.blocks import build_block_readiness
from study_app.services.dashboard import build_admin_dashboard

__all__ = [
    "build_admin_dashboard",
    "build_admin_dashboard_analytics",
    "build_block_readiness",
]
