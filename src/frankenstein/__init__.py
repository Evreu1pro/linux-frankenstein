"""Linux Frankenstein skeleton package."""

from .llm_client import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    LLMClient,
    LiveNotConfigured,
    LiveRequestError,
    SpecParseError,
    validate_spec,
)

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "LLMClient",
    "LiveNotConfigured",
    "LiveRequestError",
    "SpecParseError",
    "validate_spec",
]
