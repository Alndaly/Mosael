"""Media script domain errors."""

from __future__ import annotations

from app.core.i18n import LocalizedError


class MediaScriptError(LocalizedError, ValueError):
    """A media script request or run failed with a user-readable message."""
