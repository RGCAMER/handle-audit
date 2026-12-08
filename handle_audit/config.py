"""Load the platform list, from the bundled file plus any user file.

A platform is plain data:

    {
      "name": "github",
      "label": "GitHub",
      "url": "https://github.com/{handle}",
      "rules": [
        {"status": 404, "verdict": "free",  "reason": "profile page returns 404"},
        {"status": 200, "verdict": "taken", "reason": "profile page returns 200"}
      ],
      "default_verdict": "unknown",
      "default_reason": "unexpected HTTP {status}"
    }
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from .classify import CONDITIONS, VERDICTS

PLATFORM_KEYS = frozenset(
    ["name", "label", "url", "method", "rules", "default_verdict", "default_reason", "note", "headers"]
)
RULE_KEYS = frozenset(list(CONDITIONS) + ["verdict", "reason"])

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "platforms.json")


class ConfigError(ValueError):
    """A platform definition that cannot be used."""


def _require(condition, message):
    # type: (bool, str) -> None
    if not condition:
        raise ConfigError(message)


def validate_platform(raw, source="<built-in>"):
    # type: (Dict[str, Any], str) -> Dict[str, Any]
    """Check one platform definition and return a normalized copy."""
    _require(isinstance(raw, dict), "%s: each platform must be a JSON object" % source)
    unknown = set(raw) - PLATFORM_KEYS
    _require(not unknown, "%s: unknown key(s) in platform: %s" % (source, ", ".join(sorted(unknown))))

    name = raw.get("name")
    _require(isinstance(name, str) and name.strip(), "%s: platform is missing a name" % source)
    name = name.strip()
    _require(
        all(ch.isalnum() or ch in "-_." for ch in name),
        "%s: platform name %r may only contain letters, digits, dot, dash or underscore" % (source, name),
    )

    url = raw.get("url")
    _require(isinstance(url, str) and url.startswith("http"), "%s: platform %r needs an http(s) url" % (source, name))
    _require("{handle}" in url, "%s: platform %r url must contain {handle}" % (source, name))

    rules = raw.get("rules")
    _require(isinstance(rules, list) and rules, "%s: platform %r needs a non-empty rules list" % (source, name))
    clean_rules = []
    for index, rule in enumerate(rules):
        where = "%s: platform %r rule %d" % (source, name, index + 1)
        _require(isinstance(rule, dict), "%s must be an object" % where)
        extra = set(rule) - RULE_KEYS
        _require(not extra, "%s has unknown key(s): %s" % (where, ", ".join(sorted(extra))))
        verdict = rule.get("verdict")
        _require(verdict in VERDICTS, "%s has verdict %r, expected one of %s" % (where, verdict, ", ".join(VERDICTS)))
        _require(
            any(key in rule for key in CONDITIONS),
            "%s has no condition (one of: %s)" % (where, ", ".join(CONDITIONS)),
        )
        if "status" in rule:
            status = rule["status"]
            if isinstance(status, (list, tuple)):
                _require(status and all(isinstance(s, int) for s in status), "%s status list must hold integers" % where)
            else:
                _require(isinstance(status, int), "%s status must be an integer or a list of integers" % where)
        clean_rules.append(dict(rule))

    default_verdict = raw.get("default_verdict", "unknown")
    _require(
        default_verdict in VERDICTS,
        "%s: platform %r default_verdict %r is not one of %s" % (source, name, default_verdict, ", ".join(VERDICTS)),
    )

    method = raw.get("method", "GET")
    _require(isinstance(method, str), "%s: platform %r method must be a string" % (source, name))

    platform = {
        "name": name,
        "label": raw.get("label") or name,
        "url": url,
        "method": method.upper(),
        "rules": clean_rules,
        "default_verdict": default_verdict,
        "default_reason": raw.get("default_reason"),
    }
    if raw.get("note"):
        platform["note"] = str(raw["note"])
    return platform


def load_platforms(path=None, extra_path=None):
    # type: (Optional[str], Optional[str]) -> List[Dict[str, Any]]
    """Load the bundled platforms, then merge a user file over them.

    A user platform with an existing name replaces it; a new name is added.
    """
    platforms = _load_file(path or DEFAULT_PATH)
    if extra_path:
        for platform in _load_file(extra_path):
            platforms = [p for p in platforms if p["name"] != platform["name"]]
            platforms.append(platform)
    return platforms


def _load_file(path):
    # type: (str) -> List[Dict[str, Any]]
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise ConfigError("cannot read platform file %s: %s" % (path, exc))
    except ValueError as exc:
        raise ConfigError("%s is not valid JSON: %s" % (path, exc))

    raw_platforms = data.get("platforms") if isinstance(data, dict) else data
    _require(isinstance(raw_platforms, list) and raw_platforms, "%s: expected a non-empty 'platforms' list" % path)

    platforms = []
    seen = set()
    for raw in raw_platforms:
        platform = validate_platform(raw, source=path)
        _require(platform["name"] not in seen, "%s: platform %r is defined twice" % (path, platform["name"]))
        seen.add(platform["name"])
        platforms.append(platform)
    return platforms
