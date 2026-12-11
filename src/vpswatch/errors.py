"""Error taxonomy. The engine decides retry timing and alerts from the error class alone."""


class VpsWatchError(Exception):
    """Base class. The message is shown to the user, so it must not contain secrets."""


class ConfigError(VpsWatchError, ValueError):
    """Invalid configuration entered by the user."""


class ParseError(VpsWatchError):
    """The page or API answer was not recognised (structure changed, product missing...)."""


class FetchError(VpsWatchError):
    """The request did not produce a usable answer."""

    retry_after: float = 0.0


class TransientError(FetchError):
    """Timeouts, connection problems, 5xx. Retry with backoff."""


class ProxyError(FetchError):
    """The configured proxy is unreachable. Never treated as the site blocking us."""


class RateLimited(FetchError):
    """429 or 503 with Retry-After."""

    def __init__(self, message: str, retry_after: float = 0.0):
        super().__init__(message)
        self.retry_after = max(0.0, retry_after)


class Blocked(FetchError):
    """401/403 or a challenge page. Retried slowly; challenges are never bypassed."""


class AccountError(VpsWatchError):
    """The merchant account could not be used: wrong password, two-factor login, a captcha on the login page."""


class PaymentRefused(VpsWatchError):
    """A provider tried to reach a payment endpoint. Raised by the order guard; this is a bug, never a fallback."""
