"""When to poll again and when a failure deserves an alert."""

from __future__ import annotations

import random
from collections.abc import Callable

from ..errors import Blocked, RateLimited

HOUR = 3600
ALERT_AFTER = 3  # consecutive ordinary failures before an alert


def _jitter(seconds: float, rand: Callable[[], float]) -> float:
    return seconds * (0.9 + 0.2 * rand())


def success_delay(interval: int, rand: Callable[[], float] = random.random) -> float:
    return _jitter(interval, rand)


def failure_delay(interval: int, failures: int, error: Exception, rand: Callable[[], float] = random.random) -> float:
    n = max(1, failures)
    if isinstance(error, Blocked):
        base = min(6 * HOUR, HOUR * 2 ** min(n - 1, 3))  # 1h, 2h, 4h, then 6h
    else:
        base = min(HOUR, max(60, interval) * 2 ** min(n - 1, 6))
        if isinstance(error, RateLimited):
            base = max(base, error.retry_after)
    return _jitter(base, rand)


def should_alert(failures: int, error: Exception) -> bool:
    return isinstance(error, Blocked) or failures >= ALERT_AFTER
