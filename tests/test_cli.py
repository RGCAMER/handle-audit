import csv
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from handle_audit import cli
from handle_audit.config import load_platforms

RESULTS = [
    {
        "platform": "github",
        "label": "GitHub",
        "url": "https://github.com/nasa",
        "checked_url": "https://github.com/nasa",
        "status": 200,
        "verdict": "taken",
        "reason": "profile page returns 200",
        "attempts": 1,
        "elapsed_ms": 120,
        "error": None,
    },
    {
        "platform": "gitlab",
        "label": "GitLab",
        "url": "https://gitlab.com/api/v4/users?username=nasa",
        "checked_url": "https://gitlab.com/api/v4/users?username=nasa",
        "status": 200,
        "verdict": "free",
        "reason": "user search returns an empty list",
        "attempts": 1,
        "elapsed_ms": 90,
        "error": None,
    },
    {
        "platform": "telegram",
        "label": "Telegram",
        "url": "https://t.me/nasa",
        "checked_url": "https://t.me/nasa",
        "status": 200,
        "verdict": "unknown",
        "reason": "t.me serves the same page for every username",
        "attempts": 1,
        "elapsed_ms": 80,
        "error": None,
    },
]


class SelectPlatformsTest(unittest.TestCase):
    def setUp(self):
        self.platforms = load_platforms()

    def test_only_keeps_the_named_platforms_in_the_original_order(self):
        selected = cli.select_platforms(self.platforms, only=["x", "github"])
        self.assertEqual([platform["name"] for platform in selected], ["github", "x"])

    def test_skip_removes_the_named_platforms(self):
        selected = cli.select_platforms(self.platforms, skip=["github", "x"])
        names = [platform["name"] for platform in selected]
        self.assertNotIn("github", names)
        self.assertNotIn("x", names)
        self.assertEqual(len(names), 18)

    def test_only_and_skip_together(self):
        selected = cli.select_platforms(self.platforms, only=["github", "x", "npm"], skip=["x"])
        self.assertEqual([platform["name"] for platform in selected], ["github", "npm"])

    def test_unknown_name_is_an_error(self):
        with self.assertRaises(ValueError):
            cli.select_platforms(self.platforms, only=["myspace"])

    def test_skipping_everything_is_an_error(self):
        with self.assertRaises(ValueError):
            cli.select_platforms(self.platforms, only=["github"], skip=["github"])


class RenderTest(unittest.TestCase):
    def test_table_has_a_header_and_one_row_per_platform(self):
        table = cli.render_table("nasa", RESULTS, cli.summarize(RESULTS))
        self.assertIn("PLATFORM", table)
        self.assertIn("VERDICT", table)
        self.assertIn("github", table)
        self.assertIn("https://t.me/nasa", table)
        self.assertEqual(len([line for line in table.splitlines() if "github" in line]), 1)

    def test_table_ends_with_the_summary(self):
        table = cli.render_table("nasa", RESULTS, cli.summarize(RESULTS))
        self.assertTrue(table.strip().endswith("summary: 1 taken, 1 free, 1 unknown (3 platforms)"))

    def test_json_is_machine_readable(self):
        payload = json.loads(cli.render_json("nasa", RESULTS, cli.summarize(RESULTS)))
        self.assertEqual(payload["handle"], "nasa")
        self.assertEqual(payload["summary"], {"taken": 1, "free": 1, "unknown": 1, "total": 3})
        self.assertEqual(len(payload["results"]), 3)
        self.assertIn("generated_at", payload)

    def test_csv_has_one_header_and_one_row_per_platform(self):
        rows = list(csv.DictReader(io.StringIO(cli.render_csv(RESULTS))))
        self.assertEqual([row["platform"] for row in rows], ["github", "gitlab", "telegram"])
        self.assertEqual(rows[0]["verdict"], "taken")
        self.assertEqual(rows[0]["status"], "200")

    def test_csv_leaves_a_missing_status_empty(self):
        results = [dict(RESULTS[0], status=None, verdict="unknown", error="timed out")]
        rows = list(csv.DictReader(io.StringIO(cli.render_csv(results))))
        self.assertEqual(rows[0]["status"], "")

    def test_platform_list_shows_the_url_template(self):
        text = cli.render_platforms(load_platforms())
        self.assertIn("github", text)
        self.assertIn("https://github.com/{handle}", text)


class MainTest(unittest.TestCase):
    def run_main(self, argv, results=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(cli, "audit", return_value=results if results is not None else RESULTS):
            with mock.patch.object(cli, "Fetcher"):
                with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                    code = cli.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_default_output_is_the_table(self):
        code, out, _ = self.run_main(["nasa"])
        self.assertEqual(code, 0)
        self.assertIn("handle: nasa", out)
        self.assertIn("summary:", out)

    def test_json_flag_prints_json(self):
        code, out, _ = self.run_main(["nasa", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["handle"], "nasa")

    def test_csv_flag_prints_csv(self):
        code, out, _ = self.run_main(["nasa", "--csv"])
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("platform,verdict,status"))

    def test_quiet_prints_only_the_summary(self):
        code, out, _ = self.run_main(["nasa", "--quiet"])
        self.assertEqual(code, 0)
        self.assertEqual(len(out.strip().splitlines()), 1)

    def test_strict_exits_three_when_a_name_is_taken(self):
        code, _, _ = self.run_main(["nasa", "--strict"])
        self.assertEqual(code, 3)

    def test_strict_exits_zero_when_nothing_is_taken(self):
        free_only = [dict(RESULTS[1])]
        code, _, _ = self.run_main(["nasa", "--strict"], results=free_only)
        self.assertEqual(code, 0)

    def test_invalid_handle_exits_two(self):
        code, _, err = self.run_main(["not a handle!"])
        self.assertEqual(code, 2)
        self.assertIn("not a valid username", err)

    def test_leading_at_sign_is_stripped(self):
        code, out, _ = self.run_main(["@nasa"])
        self.assertEqual(code, 0)
        self.assertIn("handle: nasa", out)

    def test_missing_handle_exits_two(self):
        code, _, err = self.run_main([])
        self.assertEqual(code, 2)
        self.assertIn("give a username", err)

    def test_unknown_platform_in_only_exits_two(self):
        code, _, err = self.run_main(["nasa", "--only", "myspace"])
        self.assertEqual(code, 2)
        self.assertIn("unknown platform", err)

    def test_zero_workers_exits_two(self):
        code, _, err = self.run_main(["nasa", "--workers", "0"])
        self.assertEqual(code, 2)

    def test_list_platforms_needs_no_handle(self):
        code, out, _ = self.run_main(["--list-platforms"])
        self.assertEqual(code, 0)
        self.assertIn("github", out)
        self.assertIn("dribbble", out)

    def test_a_broken_config_exits_two(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        handle.write("{broken")
        handle.close()
        try:
            code, _, err = self.run_main(["nasa", "--config", handle.name])
            self.assertEqual(code, 2)
            self.assertIn("not valid JSON", err)
        finally:
            os.unlink(handle.name)

    def test_only_limits_which_platforms_are_audited(self):
        seen = {}

        def fake_audit(handle, platforms, **kwargs):
            seen["platforms"] = [platform["name"] for platform in platforms]
            return RESULTS

        with mock.patch.object(cli, "audit", side_effect=fake_audit):
            with mock.patch.object(cli, "Fetcher"):
                with mock.patch("sys.stdout", io.StringIO()):
                    cli.main(["nasa", "--only", "github,npm", "--skip", "npm"])
        self.assertEqual(seen["platforms"], ["github"])


if __name__ == "__main__":
    unittest.main()
