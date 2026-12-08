"""One HTTP GET per platform, with a timeout, a few retries and a clear User-Agent.

Everything here is standard library. The fetcher never raises on a network
problem: it returns a Response with ``error`` set, so the caller can report
"unknown" instead of crashing.
"""

from __future__ import annotations

import gzip
import http.client
import socket
import ssl
import time
import urllib.error
import urllib.request
import zlib
from typing import Dict, List, Optional

DEFAULT_USER_AGENT = "handle-audit/0.1.1 (+https://github.com/RGCAMER/handle-audit)"

DEFAULT_HEADERS = (
    ("Accept", "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"),
    ("Accept-Language", "en-US,en;q=0.9"),
)

#: Status codes worth another attempt. 4xx answers other than 429 are final:
#: a 404 is an answer, not a failure.
RETRY_STATUSES = (429, 500, 502, 503, 504)

#: Stop reading a page after this many bytes. Profile pages can be megabytes;
#: the markers we look for are near the top or in the head.
MAX_BODY_BYTES = 3_000_000

#: Never wait longer than this for a Retry-After header to pass.
MAX_RETRY_AFTER = 10.0


class Response(object):
    """The result of one fetch: either an HTTP answer or the error that replaced it."""

    __slots__ = ("status", "url", "body", "headers", "error", "attempts")

    def __init__(
        self,
        status=None,  # type: Optional[int]
        url="",  # type: str
        body="",  # type: str
        headers=None,  # type: Optional[Dict[str, str]]
        error=None,  # type: Optional[str]
        attempts=1,  # type: int
    ):
        self.status = status
        self.url = url
        self.body = body
        self.headers = headers or {}
        self.error = error
        self.attempts = attempts

    @property
    def ok(self):
        # type: () -> bool
        return self.error is None

    def __repr__(self):
        if self.error is not None:
            return "Response(error=%r)" % (self.error,)
        return "Response(status=%s, url=%r)" % (self.status, self.url)


def _describe(exc):
    # type: (BaseException) -> str
    """A short, human reason for a failed request."""
    reason = getattr(exc, "reason", None)
    if isinstance(reason, socket.timeout) or isinstance(exc, socket.timeout):
        return "timed out"
    if isinstance(exc, urllib.error.URLError):
        if isinstance(reason, BaseException):
            text = str(reason) or reason.__class__.__name__
        else:
            text = str(reason) if reason else "connection failed"
        return text.strip() or "connection failed"
    if isinstance(exc, ssl.SSLError):
        return "TLS error: %s" % (str(exc).strip() or "handshake failed",)
    if isinstance(exc, http.client.HTTPException):
        return "malformed HTTP response: %s" % (exc.__class__.__name__,)
    text = str(exc).strip()
    return text or exc.__class__.__name__


class Fetcher(object):
    """A GET client with bounded retries.

    ``opener`` and ``sleep`` are injectable so the tests can run without a
    network and without real waiting.
    """

    def __init__(
        self,
        timeout=10.0,  # type: float
        retries=2,  # type: int
        user_agent=DEFAULT_USER_AGENT,  # type: str
        headers=None,  # type: Optional[List[tuple]]
        max_body=MAX_BODY_BYTES,  # type: int
        backoff=0.5,  # type: float
        max_backoff=8.0,  # type: float
        sleep=time.sleep,  # type: object
        opener=None,  # type: object
    ):
        self.timeout = float(timeout)
        self.retries = max(0, int(retries))
        self.user_agent = user_agent
        self.extra_headers = list(headers or ())
        self.max_body = int(max_body)
        self.backoff = float(backoff)
        self.max_backoff = float(max_backoff)
        self._sleep = sleep
        self._opener = opener if opener is not None else urllib.request.build_opener()

    # -- public ---------------------------------------------------------

    def fetch(self, url):
        # type: (str) -> Response
        """GET ``url``, retrying transient failures, and never raise."""
        attempts = self.retries + 1
        last = Response(url=url, error="no attempt was made")
        for attempt in range(1, attempts + 1):
            response = self._attempt(url)
            response.attempts = attempt
            last = response
            if response.error is None and response.status not in RETRY_STATUSES:
                return response
            if attempt < attempts:
                self._sleep(self._wait_for(response, attempt))
        return last

    # -- internals ------------------------------------------------------

    def _headers(self):
        # type: () -> List[tuple]
        headers = [("User-Agent", self.user_agent)]
        headers.extend(DEFAULT_HEADERS)
        headers.extend(self.extra_headers)
        return headers

    def _attempt(self, url):
        # type: (str) -> Response
        request = urllib.request.Request(url, headers=dict(self._headers()), method="GET")
        try:
            raw = self._opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            # An HTTP error is still an answer: keep the status and the body so
            # the platform rules can use them.
            headers = dict(exc.headers.items()) if exc.headers else {}
            try:
                body = self._read(exc, headers)
            except Exception:  # noqa: BLE001 - a broken error body is not fatal
                body = ""
            finally:
                try:
                    exc.close()
                except Exception:  # noqa: BLE001
                    pass
            return Response(status=exc.code, url=exc.geturl() or url, body=body, headers=headers)
        except (urllib.error.URLError, socket.timeout, ssl.SSLError, http.client.HTTPException, OSError) as exc:
            return Response(url=url, error=_describe(exc))

        try:
            status = getattr(raw, "status", None)
            if status is None:
                status = raw.getcode()
            final_url = raw.geturl() or url
            headers = dict(raw.headers.items()) if raw.headers else {}
            body = self._read(raw, headers)
            return Response(status=status, url=final_url, body=body, headers=headers)
        finally:
            try:
                raw.close()
            except Exception:  # noqa: BLE001
                pass

    def _read(self, raw, headers):
        # type: (object, Dict[str, str]) -> str
        data = raw.read(self.max_body) or b""
        encoding = ""
        for key, value in headers.items():
            if key.lower() == "content-encoding":
                encoding = value.lower()
        if encoding == "gzip" or (data[:2] == b"\x1f\x8b" and encoding != "identity"):
            try:
                data = gzip.decompress(data)
            except (OSError, EOFError):
                pass
        elif encoding == "deflate":
            try:
                data = zlib.decompress(data)
            except zlib.error:
                pass
        charset = "utf-8"
        for key, value in headers.items():
            if key.lower() == "content-type" and "charset=" in value.lower():
                charset = value.lower().split("charset=")[-1].split(";")[0].strip() or "utf-8"
        try:
            return data.decode(charset, "replace")
        except LookupError:
            return data.decode("utf-8", "replace")

    def _wait_for(self, response, attempt):
        # type: (Response, int) -> float
        if response.error is None:
            retry_after = None
            for key, value in response.headers.items():
                if key.lower() == "retry-after":
                    retry_after = value
            if retry_after is not None:
                try:
                    seconds = float(retry_after.strip())
                except ValueError:
                    seconds = None
                if seconds is not None:
                    return max(0.0, min(seconds, MAX_RETRY_AFTER))
        delay = self.backoff * (2 ** (attempt - 1))
        return max(0.0, min(delay, self.max_backoff))
