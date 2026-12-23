"""Shared exceptions for the YouTube uploader."""

from __future__ import annotations


class PublishError(RuntimeError):
    """A clear, user-facing publishing failure."""


class ConfigError(PublishError):
    """Missing or invalid local configuration (profile, secrets, token)."""


class ValidationError(PublishError):
    """Video or metadata failed pre-upload validation."""


class DuplicateUploadError(PublishError):
    """This exact video already has an upload record for the profile."""


class YouTubeAPIError(PublishError):
    """A YouTube API or network error with redacted details."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        reason: str | None = None,
        retryable: bool = False,
        reauth_required: bool = False,
        ambiguous: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason
        self.retryable = retryable
        self.reauth_required = reauth_required
        # True when a timeout/network failure means the upload may or may
        # not have completed server-side; never blindly retry insert then.
        self.ambiguous = ambiguous
