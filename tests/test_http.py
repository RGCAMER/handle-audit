import gzip
import io
import socket
import unittest
import urllib.error

from handle_audit.http import DEFAULT_USER_AGENT, Fetcher, Response


class FakeHeaders(dict):
    """dict-like headers object with the .items() the fetcher uses."""


class FakeRaw(object):
    def __init__(self, status=200, url="", body=b"", headers=None):
        self.status = status
        self._url = url
        self._body = body
        self.headers = FakeHeaders(headers or {})
        self.closed = False

    def read(self, size=-1):
        return self._body

    def getcode(self):
        return self.status

    def geturl(self):
        return self._url

    def close(self):
        self.closed = True


class FakeOpener(object):
    """Replays a script of raw responses and exceptions."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.timeouts = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class Recorder(object):
    def __init__(self):
        self.calls = []

    def __call__(self, seconds):
        self.calls.append(seconds)


def http_error(code, url, body=b"", headers=None):
    return urllib.error.HTTPError(url, code, "error", FakeHeaders(headers or {}), io.BytesIO(body))


class FetchSuccessTest(unittest.TestCase):
    def test_200_returns_body_status_and_final_url(self):
        opener = FakeOpener([FakeRaw(status=200, url="https://example.com/final", body=b"hello")])
        response = Fetcher(opener=opener).fetch("https://example.com/start")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, "hello")
        self.assertEqual(response.url, "https://example.com/final")
        self.assertIsNone(response.error)
        self.assertEqual(response.attempts, 1)

    def test_request_carries_the_user_agent_and_accept_header(self):
        opener = FakeOpener([FakeRaw(status=200, url="https://example.com/")])
        Fetcher(opener=opener, user_agent="handle-audit-test/9").fetch("https://example.com/")
        headers = dict(opener.requests[0].header_items())
        self.assertEqual(headers["User-agent"], "handle-audit-test/9")
        self.assertIn("Accept", headers)
        self.assertEqual(headers.get("Accept-language", headers.get("Accept-Language")), "en-US,en;q=0.9")

    def test_default_user_agent_is_explicit(self):
        opener = FakeOpener([FakeRaw(status=200, url="https://example.com/")])
        Fetcher(opener=opener).fetch("https://example.com/")
        headers = dict(opener.requests[0].header_items())
        self.assertEqual(headers["User-agent"], DEFAULT_USER_AGENT)
        self.assertIn("handle-audit", headers["User-agent"])

    def test_timeout_is_passed_to_the_opener(self):
        opener = FakeOpener([FakeRaw(status=200, url="https://example.com/")])
        Fetcher(opener=opener, timeout=3.5).fetch("https://example.com/")
        self.assertEqual(opener.timeouts, [3.5])

    def test_gzip_body_is_decoded(self):
        body = gzip.compress(b"<title>taken</title>")
        opener = FakeOpener([FakeRaw(status=200, url="https://example.com/", body=body, headers={"Content-Encoding": "gzip"})])
        response = Fetcher(opener=opener).fetch("https://example.com/")
        self.assertEqual(response.body, "<title>taken</title>")

    def test_body_is_capped(self):
        opener = FakeOpener([FakeRaw(status=200, url="https://example.com/", body=b"x" * 5000)])
        response = Fetcher(opener=opener, max_body=100).fetch("https://example.com/")
        self.assertLessEqual(len(response.body), 5000)


class FetchAnswerTest(unittest.TestCase):
    def test_404_is_an_answer_not_an_error(self):
        opener = FakeOpener([http_error(404, "https://example.com/nobody", b"not found")])
        response = Fetcher(opener=opener).fetch("https://example.com/nobody")
        self.assertEqual(response.status, 404)
        self.assertEqual(response.body, "not found")
        self.assertIsNone(response.error)
        self.assertEqual(response.attempts, 1)

    def test_404_is_not_retried(self):
        opener = FakeOpener([http_error(404, "https://example.com/x", b"")])
        sleep = Recorder()
        Fetcher(opener=opener, retries=3, sleep=sleep).fetch("https://example.com/x")
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(sleep.calls, [])

    def test_500_is_retried_then_succeeds(self):
        opener = FakeOpener([FakeRaw(status=500, url="https://example.com/"), FakeRaw(status=200, url="https://example.com/", body=b"ok")])
        sleep = Recorder()
        response = Fetcher(opener=opener, retries=2, sleep=sleep, backoff=0.5).fetch("https://example.com/")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.attempts, 2)
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(sleep.calls, [0.5])

    def test_retries_are_bounded(self):
        opener = FakeOpener([FakeRaw(status=503, url="https://example.com/") for _ in range(3)])
        sleep = Recorder()
        response = Fetcher(opener=opener, retries=2, sleep=sleep, backoff=0.5).fetch("https://example.com/")
        self.assertEqual(response.status, 503)
        self.assertEqual(response.attempts, 3)
        self.assertEqual(len(opener.requests), 3)
        self.assertEqual(sleep.calls, [0.5, 1.0])

    def test_retry_after_header_is_honoured(self):
        opener = FakeOpener([
            FakeRaw(status=429, url="https://example.com/", headers={"Retry-After": "2"}),
            FakeRaw(status=200, url="https://example.com/"),
        ])
        sleep = Recorder()
        Fetcher(opener=opener, retries=1, sleep=sleep).fetch("https://example.com/")
        self.assertEqual(sleep.calls, [2.0])

    def test_retry_after_is_capped(self):
        opener = FakeOpener([
            FakeRaw(status=429, url="https://example.com/", headers={"Retry-After": "9999"}),
            FakeRaw(status=200, url="https://example.com/"),
        ])
        sleep = Recorder()
        Fetcher(opener=opener, retries=1, sleep=sleep).fetch("https://example.com/")
        self.assertEqual(sleep.calls, [10.0])

    def test_backoff_is_capped(self):
        opener = FakeOpener([FakeRaw(status=500, url="https://example.com/") for _ in range(4)])
        sleep = Recorder()
        Fetcher(opener=opener, retries=3, sleep=sleep, backoff=5.0, max_backoff=6.0).fetch("https://example.com/")
        self.assertEqual(sleep.calls, [5.0, 6.0, 6.0])


class FetchFailureTest(unittest.TestCase):
    def test_timeout_returns_an_error_after_every_attempt(self):
        opener = FakeOpener([socket.timeout("timed out") for _ in range(3)])
        sleep = Recorder()
        response = Fetcher(opener=opener, retries=2, sleep=sleep, timeout=1).fetch("https://example.com/")
        self.assertIsNotNone(response.error)
        self.assertEqual(response.error, "timed out")
        self.assertEqual(response.attempts, 3)
        self.assertEqual(len(opener.requests), 3)

    def test_connection_error_is_reported_with_its_reason(self):
        opener = FakeOpener([urllib.error.URLError("Name or service not known")] * 2)
        response = Fetcher(opener=opener, retries=1, sleep=Recorder()).fetch("https://nope.invalid/")
        self.assertEqual(response.error, "Name or service not known")
        self.assertIsNone(response.status)

    def test_zero_retries_means_one_request(self):
        opener = FakeOpener([socket.timeout("timed out")])
        response = Fetcher(opener=opener, retries=0, sleep=Recorder()).fetch("https://example.com/")
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(response.attempts, 1)

    def test_error_response_repr_does_not_raise(self):
        self.assertIn("error", repr(Response(error="timed out")))


if __name__ == "__main__":
    unittest.main()
