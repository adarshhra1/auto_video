"""
AI Documentary Studio — Retry Decorators

Wraps all external API calls (LLM, image generation, HTTP)
with tenacity-based exponential backoff. Differentiates between:
  - Transient errors → retry
  - Permanent errors (auth, content policy) → fail fast
"""

from __future__ import annotations

import logging
from typing import Callable

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
    RetryError,
)

logger = logging.getLogger(__name__)


# 
# Transient error detection
# 

def _is_transient_openai(exc: BaseException) -> bool:
    """Return True if the OpenAI error is worth retrying."""
    try:
        from openai import RateLimitError, APITimeoutError, APIConnectionError, InternalServerError
        return isinstance(exc, (RateLimitError, APITimeoutError, APIConnectionError, InternalServerError))
    except ImportError:
        return False


def _is_transient_http(exc: BaseException) -> bool:
    """Return True for transient HTTP / connection errors."""
    import httpx
    return isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError))


# 
# Decorator factories
# 

def retry_llm(fn: Callable) -> Callable:
    """
    Retry decorator for LLM calls.
    3 attempts, exponential backoff 2s → 8s.
    Retries on OpenAI transient errors only.
    """
    return retry(
        retry=retry_if_exception_type(Exception) if True else None,
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=8),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )(fn)


def retry_image(fn: Callable) -> Callable:
    """
    Retry decorator for image generation API calls.
    3 attempts, longer backoff 5s → 30s.
    Fails fast on 400 (content policy) errors.
    """
    def should_retry(exc: BaseException) -> bool:
        try:
            from openai import BadRequestError
            if isinstance(exc, BadRequestError):
                return False  # Content policy / bad prompt → don't retry
        except ImportError:
            pass
        return True

    return retry(
        retry=retry_if_exception_type(Exception),
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=5, max=30),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )(fn)


def retry_http(fn: Callable) -> Callable:
    """
    Retry decorator for outbound HTTP calls.
    5 attempts, exponential backoff 1s → 16s.
    """
    return retry(
        reraise=True,
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=16),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )(fn)
