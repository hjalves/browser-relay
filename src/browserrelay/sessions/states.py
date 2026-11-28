"""Session states."""

from enum import StrEnum


class SessionState(StrEnum):
    STOPPED = "stopped"
    """No browser context is running."""
    STARTING = "starting"
    """Browser context is being initialized."""
    AUTH_REQUIRED = "auth_required"
    """Human authentication is required."""
    READY = "ready"
    """Session health check succeeded."""
    DEGRADED = "degraded"
    """Browser is available, but the health check is failing."""
    ERROR = "error"
    """An unexpected error occurred."""
