"""Read-side errors."""

from __future__ import annotations


class ValidationError(ValueError):
    """Raised when a query carries invalid parameters."""


class UnavailableError(RuntimeError):
    """Raised when a read needs a backend that is not configured or reachable."""
