"""Merge operation handlers from the task-owned responsibility modules."""

from tide.ops.handlers.health import HANDLERS as HEALTH_HANDLERS
from tide.ops.handlers.listen import HANDLERS as LISTEN_HANDLERS
from tide.ops.handlers.project import HANDLERS as PROJECT_HANDLERS
from tide.ops.handlers.sources import HANDLERS as SOURCES_HANDLERS

HANDLERS = {
    **HEALTH_HANDLERS,
    **PROJECT_HANDLERS,
    **SOURCES_HANDLERS,
    **LISTEN_HANDLERS,
}

__all__ = ["HANDLERS"]
