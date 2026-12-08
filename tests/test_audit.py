import threading
import time
import unittest

from handle_audit.audit import RateLimiter, audit, check, summarize
from handle_audit.http import Response


def platform(name, url="https://example.com/{handle}", rules=None):
    return {
        "name": name,
        "label": name,
        "url": url,
        "rules": rules or [
            {"status": 404, "verdict": "free", "reason": "profile page returns 404"},
            {"status": 200, "verdict": "taken", "reason": "profile page returns 200"},
        ],
        "default_verdict": "unknown",
        "default_reason": "unexpected HTTP {status}",
    }


class ScriptedFetcher(object):
    """Answers from a dict of platform host -> Response, and records the order."""

    def __init__(self, responses, delay=0.0):
        self.responses = responses
        self.delay = delay
        self.calls = []
        self._lock = threading.Lock()
        self.concurrent = 0
        self.max_concurrent = 0

    def fetch(self, url):
        with self._lock:
            self.calls.append(url)
            self.concurrent += 1
            self.max_concurrent = max(self.max_concurrent, self.concurrent)
        try:
            if self.delay:
                time.sleep(self.delay)
            for marker, response in self.responses.items():
                if marker in url:
                    return response
            return Response(status=404, url=url)
        finally:
            with self._lock:
                self.concurrent -= 1


class CheckTest(unittest.TestCase):
    def test_one_check_reports_platform_url_verdict_and_status(self):
        fetcher = ScriptedFetcher({"example.com/nasa": Response(status=200, url="https://example.com/nasa")})
        result = check(platform("example"), "nasa", fetcher)
        self.assertEqual(result["platform"], "example")
        self.assertEqual(result["url"], "https://example.com/nasa")
        self.assertEqual(result["verdict"], "taken")
        self.assertEqual(result["status"], 200)
        self.assertIn("elapsed_ms", result)

    def test_a_failed_request_becomes_unknown(self):
        fetcher = ScriptedFetcher({"example.com/nasa": Response(error="timed out")})
        result = check(platform("example"), "nasa", fetcher)
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual(result["status"], None)
        self.assertEqual(result["error"], "timed out")


class AuditTest(unittest.TestCase):
    def test_results_come_back_in_platform_order(self):
        platforms = [platform(name, url="https://%s.example.com/{handle}" % name) for name in ("alpha", "beta", "gamma", "delta")]
        fetcher = ScriptedFetcher({"alpha": Response(status=200), "beta": Response(status=404), "gamma": Response(error="boom")})
        results = audit("nasa", platforms, fetcher=fetcher, workers=4, delay=0)
        self.assertEqual([result["platform"] for result in results], ["alpha", "beta", "gamma", "delta"])
        self.assertEqual([result["verdict"] for result in results], ["taken", "free", "unknown", "free"])

    def test_workers_cap_the_number_of_open_requests(self):
        platforms = [platform("p%d" % index, url="https://p%d.example.com/{handle}" % index) for index in range(12)]
        fetcher = ScriptedFetcher({}, delay=0.02)
        audit("nasa", platforms, fetcher=fetcher, workers=3, delay=0)
        self.assertLessEqual(fetcher.max_concurrent, 3)
        self.assertGreaterEqual(fetcher.max_concurrent, 2)

    def test_workers_never_exceed_the_platform_count(self):
        fetcher = ScriptedFetcher({}, delay=0.01)
        audit("nasa", [platform("only")], fetcher=fetcher, workers=32, delay=0)
        self.assertEqual(fetcher.max_concurrent, 1)

    def test_every_platform_is_requested_once(self):
        platforms = [platform("p%d" % index, url="https://p%d.example.com/{handle}" % index) for index in range(6)]
        fetcher = ScriptedFetcher({})
        audit("nasa", platforms, fetcher=fetcher, workers=4, delay=0)
        self.assertEqual(len(fetcher.calls), 6)
        self.assertEqual(len(set(fetcher.calls)), 6)

    def test_empty_platform_list_returns_empty_results(self):
        self.assertEqual(audit("nasa", [], fetcher=ScriptedFetcher({})), [])

    def test_handle_is_formatted_into_the_url(self):
        fetcher = ScriptedFetcher({})
        audit("teamtox", [platform("example")], fetcher=fetcher, workers=1, delay=0)
        self.assertEqual(fetcher.calls, ["https://example.com/teamtox"])


class RateLimiterTest(unittest.TestCase):
    def test_requests_are_spaced_by_the_delay(self):
        clock = [100.0]
        slept = []

        def fake_sleep(seconds):
            slept.append(seconds)
            clock[0] += seconds

        limiter = RateLimiter(0.5, clock=lambda: clock[0], sleep=fake_sleep)
        limiter.wait()
        self.assertEqual(slept, [])
        limiter.wait()
        self.assertEqual(slept, [0.5])
        limiter.wait()
        self.assertEqual(slept, [0.5, 0.5])

    def test_no_delay_never_sleeps(self):
        slept = []
        limiter = RateLimiter(0, sleep=slept.append)
        for _ in range(5):
            limiter.wait()
        self.assertEqual(slept, [])

    def test_limiter_slows_a_real_audit_down(self):
        platforms = [platform("p%d" % index, url="https://p%d.example.com/{handle}" % index) for index in range(3)]
        fetcher = ScriptedFetcher({})
        started = time.monotonic()
        audit("nasa", platforms, fetcher=fetcher, workers=3, delay=0.05)
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.1)


class SummaryTest(unittest.TestCase):
    def test_counts_and_total(self):
        results = [
            {"verdict": "taken"},
            {"verdict": "taken"},
            {"verdict": "free"},
            {"verdict": "unknown"},
        ]
        self.assertEqual(summarize(results), {"taken": 2, "free": 1, "unknown": 1, "total": 4})

    def test_zero_counts_are_kept(self):
        self.assertEqual(summarize([{"verdict": "free"}]), {"taken": 0, "free": 1, "unknown": 0, "total": 1})

    def test_an_unexpected_verdict_counts_as_unknown(self):
        self.assertEqual(summarize([{"verdict": "maybe"}])["unknown"], 1)


if __name__ == "__main__":
    unittest.main()
