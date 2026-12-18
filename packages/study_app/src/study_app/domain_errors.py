"""Typed domain exceptions for route-level HTTP mapping."""

from __future__ import annotations


class DomainError(ValueError):
    """Base type for domain exceptions translated at the route boundary."""


class DomainBadRequestError(DomainError):
    """Raised when request input is invalid for the targeted domain action."""


class DomainConflictError(DomainError):
    """Raised when a domain operation conflicts with current state."""


class TimingEvidenceMissingError(DomainConflictError):
    """Raised when terminal work cannot prove required timing evidence."""

    error_code = "timing_evidence_missing"


class DomainNotFoundError(DomainError):
    """Raised when a requested domain resource is absent."""


class DomainInvariantError(DomainError):
    """Raised when stored domain data violates an internal invariant."""


class DomainForbiddenError(PermissionError):
    """Raised when the caller lacks permission for a domain action."""
