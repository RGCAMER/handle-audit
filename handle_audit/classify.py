"""Decide taken / free / unknown from one response, using the platform's rules.

The rule language is deliberately small. A rule matches when every condition in
it matches, and the first matching rule wins. Anything the rules do not cover is
"unknown": a guess here would cost the reader a name they could have had, or
send them after a name that is already gone.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

VERDICTS = ("taken", "free", "unknown")

#: Conditions a rule may carry, besides verdict and reason.
CONDITIONS = ("status", "url_contains", "url_matches", "body_contains", "body_matches")

MAX_REASON = 140


def _format(value, handle, status=None):
    # type: (str, str, object) -> str
    """Substitute the two placeholders a reason may use: {handle} and {status}."""
    text = str(value).replace("{handle}", handle)
    if status is not None:
        text = text.replace("{status}", str(status))
    return text


def _status_matches(rule, response):
    # type: (Dict[str, Any], Any) -> bool
    expected = rule["status"]
    if isinstance(expected, (list, tuple)):
        return response.status in expected
    return response.status == expected


def rule_matches(rule, response, handle):
    # type: (Dict[str, Any], Any, str) -> bool
    """True when every condition in ``rule`` holds for ``response``."""
    if response.error is not None:
        return False
    if "status" in rule and not _status_matches(rule, response):
        return False
    if "url_contains" in rule:
        needle = _format(str(rule["url_contains"]), handle)
        if needle.lower() not in (response.url or "").lower():
            return False
    if "url_matches" in rule:
        pattern = _format(str(rule["url_matches"]), handle)
        if not re.search(pattern, response.url or "", re.IGNORECASE):
            return False
    if "body_contains" in rule:
        needles = rule["body_contains"]
        if isinstance(needles, str):
            needles = [needles]
        haystack = (response.body or "").lower()
        if not all(_format(str(n), handle).lower() in haystack for n in needles):
            return False
    if "body_matches" in rule:
        pattern = _format(str(rule["body_matches"]), handle)
        if not re.search(pattern, response.body or "", re.IGNORECASE | re.DOTALL):
            return False
    return True


def classify(platform, response, handle):
    # type: (Dict[str, Any], Any, str) -> Tuple[str, str]
    """Return ``(verdict, reason)`` for one platform response."""
    if response.error is not None:
        return "unknown", _trim("request failed: %s" % (response.error,))

    for rule in platform.get("rules", ()):
        if rule_matches(rule, response, handle):
            reason = rule.get("reason") or "matched a rule"
            return rule["verdict"], _trim(_format(str(reason), handle, response.status))

    default_verdict = platform.get("default_verdict", "unknown")
    default_reason = platform.get("default_reason")
    if default_reason:
        reason = _format(str(default_reason), handle, response.status)
    elif response.status is None:
        reason = "no HTTP status"
    else:
        reason = "unexpected HTTP %s response" % (response.status,)
    return default_verdict, _trim(reason)


def _trim(text):
    # type: (str) -> str
    text = " ".join(str(text).split())
    if len(text) <= MAX_REASON:
        return text
    return text[: MAX_REASON - 3].rstrip() + "..."
