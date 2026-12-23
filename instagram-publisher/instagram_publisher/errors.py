"""Shared exceptions for the Instagram publisher."""

from __future__ import annotations


class PublishError(RuntimeError):
    """A clear, user-facing publishing failure."""


class GraphAPIError(PublishError):
    """A Meta Graph API or network error with redacted details."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: int | None = None,
        subcode: int | None = None,
        transient: bool = False,
        retryable: bool = False,
        reauth_required: bool = False,
        throttled: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.subcode = subcode
        self.transient = transient
        self.retryable = retryable
        self.reauth_required = reauth_required
        self.throttled = throttled
