"""Run every platform check, a bounded number at a time, and summarize."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from .classify import classify
from .http import Fetcher

DEFAULT_WORKERS = 8
DEFAULT_DELAY = 0.3


class RateLimiter(object):
    """Keep requests at least ``delay`` seconds apart, across all threads."""

    def __init__(self, delay, clock=time.monotonic, sleep=time.sleep):
        self.delay = max(0.0, float(delay))
        self._clock = clock
        self._sleep = sleep
        self._next_at = 0.0
        self._lock = threading.Lock()

    def wait(self):
        # type: () -> float
        """Block until this request may go out; return the seconds waited."""
        if self.delay <= 0:
            return 0.0
        with self._lock:
            now = self._clock()
            start_at = max(now, self._next_at)
            self._next_at = start_at + self.delay
        pause = start_at - now
        if pause > 0:
            self._sleep(pause)
        return max(0.0, pause)


def check(platform, handle, fetcher, limiter=None):
    # type: (Dict[str, Any], str, Fetcher, Optional[RateLimiter]) -> Dict[str, Any]
    """Check one platform for one handle."""
    url = platform["url"].format(handle=handle)
    if limiter is not None:
        limiter.wait()
    started = time.monotonic()
    response = fetcher.fetch(url)
    elapsed_ms = int(round((time.monotonic() - started) * 1000))
    verdict, reason = classify(platform, response, handle)
    return {
        "platform": platform["name"],
        "label": platform.get("label") or platform["name"],
        "url": url,
        "checked_url": response.url,
        "status": response.status,
        "verdict": verdict,
        "reason": reason,
        "attempts": response.attempts,
        "elapsed_ms": elapsed_ms,
        "error": response.error,
    }


def audit(handle, platforms, fetcher=None, workers=DEFAULT_WORKERS, delay=DEFAULT_DELAY, limiter=None):
    # type: (str, List[Dict[str, Any]], Optional[Fetcher], int, float, Optional[RateLimiter]) -> List[Dict[str, Any]]
    """Check ``handle`` on every platform and return results in platform order."""
    if not platforms:
        return []
    client = fetcher if fetcher is not None else Fetcher()
    if limiter is None:
        limiter = RateLimiter(delay)
    pool_size = max(1, min(int(workers), len(platforms)))
    with ThreadPoolExecutor(max_workers=pool_size) as pool:
        futures = [pool.submit(check, platform, handle, client, limiter) for platform in platforms]
        return [future.result() for future in futures]


def summarize(results):
    # type: (List[Dict[str, Any]]) -> Dict[str, int]
    """Count the verdicts, keeping all three keys even when a count is zero."""
    summary = {"taken": 0, "free": 0, "unknown": 0}
    for result in results:
        verdict = result.get("verdict")
        if verdict in summary:
            summary[verdict] += 1
        else:
            summary["unknown"] += 1
    summary["total"] = len(results)
    return summary
