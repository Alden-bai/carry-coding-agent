"""Project-specific exception types for LLM Terminal Chat."""


class LLMCLIError(Exception):
    """Base exception for all LLM-CLI errors."""


class ConfigError(LLMCLIError):
    """Configuration error (missing or invalid settings)."""


class AuthenticationError(LLMCLIError):
    """401/403 — API key invalid or insufficient permissions."""


class RateLimitError(LLMCLIError):
    """429 — rate limited by the API provider."""


class ServerError(LLMCLIError):
    """5xx — server-side error, potentially retryable."""


class NetworkError(LLMCLIError):
    """Network-level failure (DNS, connection refused, etc.)."""


class TimeoutError(LLMCLIError):
    """Request timed out."""


class APIRequestError(LLMCLIError):
    """4xx errors that should not be retried (400, 404, etc.)."""


class ProtocolError(LLMCLIError):
    """Unexpected response format or SSE parse failure."""


class StreamInterruptedError(ProtocolError):
    """Stream ended before a complete assistant response was received."""
