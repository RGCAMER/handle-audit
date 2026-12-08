"""handle-audit: check one username across many platforms."""

__version__ = "0.1.0"

from .audit import audit, check, summarize  # noqa: F401
from .classify import classify  # noqa: F401
from .config import ConfigError, load_platforms  # noqa: F401
from .http import DEFAULT_USER_AGENT, Fetcher, Response  # noqa: F401

__all__ = [
    "__version__",
    "audit",
    "check",
    "classify",
    "summarize",
    "ConfigError",
    "load_platforms",
    "DEFAULT_USER_AGENT",
    "Fetcher",
    "Response",
]
