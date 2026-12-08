# handle-audit

[![CI](https://github.com/RGCAMER/handle-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/RGCAMER/handle-audit/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/rgc-handle-audit.svg)](https://pypi.org/project/rgc-handle-audit/)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**Pick a brand name before you build on it. One command checks a single username on 20 platforms and tells you where it is taken, where it is free, and where the site refused to answer.**

![handle-audit checking the name "teamtox" across 20 platforms](https://raw.githubusercontent.com/RGCAMER/handle-audit/main/docs/demo.png)

Python 3.9+ · zero dependencies · MIT · no account, no API keys

## The problem

You pick a name, register the domain, print it on a box, and only then find out the handle is taken on Instagram and squatted on X. Checking twenty sites by hand is twenty tabs and a lot of guessing, and the guessing is the dangerous part: a login wall looks the same as a profile that exists.

`handle-audit` makes one public HTTP request per platform, applies a rule for that platform, and prints one of three verdicts:

| Verdict | Meaning |
| --- | --- |
| `taken` | The site answered in a way that only a live profile produces |
| `free` | The site answered in a way that only a missing profile produces |
| `unknown` | Anything else: login wall, bot challenge, rate limit, timeout, redirect |

`unknown` is never treated as `free`. A name you skip because the tool guessed wrong costs you the name; a name you chase because the tool guessed wrong costs you an afternoon. Both are worse than an honest "I could not tell".

## Install

```bash
pipx install rgc-handle-audit
```

Or run it from a clone, with nothing to install:

```bash
git clone https://github.com/RGCAMER/handle-audit.git
cd handle-audit
python3 -m handle_audit teamtox
```

## Use

```bash
handle-audit teamtox
```

```
handle: teamtox

PLATFORM  VERDICT  STATUS  URL                               REASON
github    taken    200     https://github.com/teamtox        profile page returns 200
x         taken    200     https://x.com/teamtox             profile page returns 200
telegram  unknown  200     https://t.me/teamtox              t.me serves the same page for every username, so taken and free look identical
medium    free     404     https://medium.com/feed/@teamtox  profile feed returns 404

summary: 2 taken, 1 free, 1 unknown (4 platforms)
```

That run used `--only github,x,telegram,medium`. Without `--only`, all 20 platforms are checked; the screenshot at the top of this page is one full run of `handle-audit teamtox`, unedited.

### Machine-readable output

```bash
handle-audit teamtox --json
```

```json
{
  "handle": "teamtox",
  "generated_at": "2026-12-08T06:49:05Z",
  "summary": {
    "taken": 1,
    "free": 0,
    "unknown": 1,
    "total": 2
  },
  "results": [
    {
      "platform": "github",
      "label": "GitHub",
      "url": "https://github.com/teamtox",
      "checked_url": "https://github.com/teamtox",
      "status": 200,
      "verdict": "taken",
      "reason": "profile page returns 200",
      "attempts": 1,
      "elapsed_ms": 100,
      "error": null
    },
    {
      "platform": "telegram",
      "label": "Telegram",
      "url": "https://t.me/teamtox",
      "checked_url": "https://t.me/teamtox",
      "status": 200,
      "verdict": "unknown",
      "reason": "t.me serves the same page for every username, so taken and free look identical",
      "attempts": 1,
      "elapsed_ms": 527,
      "error": null
    }
  ]
}
```

```bash
handle-audit teamtox --csv --only github,telegram
```

```
platform,verdict,status,url,reason,elapsed_ms,checked_url
github,taken,200,https://github.com/teamtox,profile page returns 200,103,https://github.com/teamtox
telegram,unknown,200,https://t.me/teamtox,"t.me serves the same page for every username, so taken and free look identical",521,https://t.me/teamtox
```

### Pick platforms

```bash
handle-audit teamtox --only github,x,npm     # just these
handle-audit teamtox --skip instagram,reddit # everything else
handle-audit --list-platforms                # names and URL templates
```

### Tune the traffic

```bash
handle-audit teamtox --workers 4 --delay 1.5 --timeout 15 --retries 3
```

`--workers` caps how many requests are open at once, `--delay` is the minimum gap between any two requests across all threads, `--retries` covers 429/5xx and network errors (it honours `Retry-After`, capped at 10 seconds). The default User-Agent identifies the tool and links back to this repo; override it with `--user-agent`.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | The check finished |
| `2` | Bad handle, bad `--only`/`--skip` name, or a broken platform file |
| `3` | `--strict` was passed and at least one platform reported `taken` |

`--strict` makes the command usable in CI: `handle-audit mynewname --strict || echo "name is taken somewhere"`.

## How each platform is checked

Every rule below was written against what the site actually returned, not against what it is documented to return.

| Platform | Request | `free` looks like | `taken` looks like |
| --- | --- | --- | --- |
| github | `github.com/{handle}` | 404 | 200 |
| gitlab | `gitlab.com/api/v4/users?username={handle}` | `[]` | a user object |
| x | `x.com/{handle}` | 404 | 200 |
| youtube | `youtube.com/@{handle}` | 404 | 200 |
| instagram | `instagram.com/{handle}/` | 404 | 200 without a login redirect |
| tiktok | `tiktok.com/oembed?url=.../@{handle}` | 400/404 from oEmbed | oEmbed returns `author_url` |
| facebook | `facebook.com/{handle}` | 404 | 200 without a login redirect |
| threads | `threads.net/@{handle}` | 404 | 200 without a login redirect |
| telegram | `t.me/{handle}` | 404 | never: t.me serves one page for every name |
| reddit | `reddit.com/user/{handle}/about.json` | 404 | 200 with a user object |
| pinterest | `pinterest.com/{handle}/` | "User not found" in the page | the profile name in the title |
| twitch | `twitch.tv/{handle}` | 404 | channel name in the page title |
| medium | `medium.com/feed/@{handle}` | 404 | 200 |
| devto | `dev.to/{handle}` | 404 | 200 |
| npm | `registry.npmjs.org/-/v1/search?text=maintainer:{handle}` | never: see below | a published package lists the name |
| pypi | `pypi.org/user/{handle}/` | 404 | 200 |
| soundcloud | `soundcloud.com/{handle}` | 404 | 200 |
| tumblr | `www.tumblr.com/{handle}` | 404 | 200 |
| behance | `behance.net/{handle}` | 404 | 200 |
| dribbble | `dribbble.com/{handle}` | 404 | 200 |

Platforms that answer automated requests with a block, a challenge or a login wall are reported as `unknown` with the reason attached: Instagram, Facebook and Threads redirect to a login page; Reddit answers 403; Behance answers 403; PyPI serves a bot challenge; npm has no public user lookup at all, so a name only counts as taken when a published package lists it as a maintainer.

## Add your own platform

```bash
handle-audit teamtox --config examples/custom-platforms.json --only hackernews,keybase
```

```
handle: teamtox

PLATFORM    VERDICT  STATUS  URL                                                             REASON
hackernews  free     200     https://news.ycombinator.com/user?id=teamtox                    Hacker News says there is no such user
keybase     free     200     https://keybase.io/_/api/1.0/user/lookup.json?username=teamtox  lookup returns NOT_FOUND

summary: 0 taken, 2 free, 0 unknown (2 platforms)
```

A platform file is JSON. A platform with an existing name replaces the built-in one; a new name is added.

```json
{
  "platforms": [
    {
      "name": "hackernews",
      "label": "Hacker News",
      "url": "https://news.ycombinator.com/user?id={handle}",
      "rules": [
        {"status": 200, "body_contains": "No such user.", "verdict": "free", "reason": "Hacker News says there is no such user"},
        {"status": 200, "body_contains": "karma", "verdict": "taken", "reason": "the user page shows karma"},
        {"status": 404, "verdict": "free", "reason": "user page returns 404"}
      ]
    }
  ]
}
```

Rules are checked in order and the first match wins. A rule matches when **every** condition in it matches:

| Condition | Value | Matches when |
| --- | --- | --- |
| `status` | integer, or a list of integers | the HTTP status is in the list |
| `url_contains` | string | the final URL (after redirects) contains it |
| `url_matches` | regular expression | the final URL matches it |
| `body_contains` | string, or a list of strings | the page contains all of them, case-insensitively |
| `body_matches` | regular expression | the page matches it |

Any rule without a match falls through to `"default_verdict"` (default `unknown`) and `"default_reason"`. `{handle}` and `{status}` are substituted in URLs and reasons.

## Limits

- **Public pages only.** No login, no cookies, no account creation. That is why some platforms are permanently `unknown`: their public answer does not distinguish a free name from a taken one.
- **`unknown` is not `free`.** Never read it as availability. Open the site yourself before you commit to a name.
- **A 200 is not always a person.** A page can exist with no content, and a name can be free but reserved by the platform. `taken` means "the site serves a profile page", not "somebody is active there".
- **Sites change.** These rules were written in December 2026 against real responses. If a site starts answering differently the verdict moves to `unknown`, not to a wrong answer, but the rule may need updating.
- **Be polite.** Twenty platforms is twenty requests. The defaults (8 workers, 0.3s apart, 2 retries, clear User-Agent) are meant to stay under rate limits. Do not run this in a loop over hundreds of names.
- **One name at a time.** This checks the name you give it. It does not generate lookalikes or scan followers.

## Development

```bash
python3 -m unittest discover -s tests -v
```

93 tests, standard library only, no network: the HTTP layer is faked at the opener, so taken/free/unknown, retries, `Retry-After`, timeouts, the worker cap, the rate limiter and every output format are covered without touching a real site.

Layout:

```
handle_audit/platforms.json   the 20 platform definitions and their rules
handle_audit/config.py        load and validate platform files
handle_audit/http.py          one GET per platform: timeout, retries, User-Agent
handle_audit/classify.py      rules -> taken / free / unknown
handle_audit/audit.py         thread pool, rate limiter, summary
handle_audit/cli.py           argparse, table / JSON / CSV
```

## License

MIT. Copyright (c) 2026 Amer Omar.
