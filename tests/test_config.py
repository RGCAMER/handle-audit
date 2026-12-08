import json
import os
import tempfile
import unittest

from handle_audit.config import ConfigError, load_platforms, validate_platform

EXPECTED = {
    "github",
    "gitlab",
    "x",
    "youtube",
    "instagram",
    "tiktok",
    "facebook",
    "threads",
    "telegram",
    "reddit",
    "pinterest",
    "twitch",
    "medium",
    "devto",
    "npm",
    "pypi",
    "soundcloud",
    "tumblr",
    "behance",
    "dribbble",
}


def write_json(payload):
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(payload, handle)
    handle.close()
    return handle.name


class BundledPlatformsTest(unittest.TestCase):
    def setUp(self):
        self.platforms = load_platforms()
        self.by_name = dict((platform["name"], platform) for platform in self.platforms)

    def test_all_twenty_platforms_are_present(self):
        self.assertEqual(set(self.by_name), EXPECTED)
        self.assertEqual(len(self.platforms), 20)

    def test_every_url_carries_the_handle_placeholder(self):
        for platform in self.platforms:
            self.assertIn("{handle}", platform["url"], platform["name"])
            self.assertTrue(platform["url"].startswith("https://"), platform["name"])

    def test_every_platform_has_at_least_one_rule_and_a_default(self):
        for platform in self.platforms:
            self.assertTrue(platform["rules"], platform["name"])
            self.assertIn(platform["default_verdict"], ("taken", "free", "unknown"), platform["name"])
            for rule in platform["rules"]:
                self.assertIn(rule["verdict"], ("taken", "free", "unknown"), platform["name"])

    def test_every_platform_can_report_taken_and_free_or_says_why_not(self):
        # Platforms that cannot tell taken from free must be documented in their note.
        for platform in self.platforms:
            verdicts = set(rule["verdict"] for rule in platform["rules"])
            if not {"taken", "free"}.issubset(verdicts):
                self.assertIn("note", platform, platform["name"])

    def test_names_are_unique(self):
        names = [platform["name"] for platform in self.platforms]
        self.assertEqual(len(names), len(set(names)))

    def test_platforms_are_ordered_as_listed(self):
        self.assertEqual(self.platforms[0]["name"], "github")
        self.assertEqual(self.platforms[-1]["name"], "dribbble")


class ValidationTest(unittest.TestCase):
    def test_missing_handle_placeholder_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_platform({"name": "x", "url": "https://example.com/", "rules": [{"status": 200, "verdict": "taken"}]})

    def test_bad_verdict_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_platform({"name": "x", "url": "https://example.com/{handle}", "rules": [{"status": 200, "verdict": "maybe"}]})

    def test_rule_without_a_condition_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_platform({"name": "x", "url": "https://example.com/{handle}", "rules": [{"verdict": "taken"}]})

    def test_unknown_platform_key_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_platform({"name": "x", "url": "https://example.com/{handle}", "rules": [{"status": 1, "verdict": "free"}], "colour": "red"})

    def test_unknown_rule_key_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_platform({"name": "x", "url": "https://example.com/{handle}", "rules": [{"status": 1, "verdict": "free", "statuses": [2]}]})

    def test_missing_name_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_platform({"url": "https://example.com/{handle}", "rules": [{"status": 1, "verdict": "free"}]})

    def test_name_with_a_space_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_platform({"name": "my site", "url": "https://example.com/{handle}", "rules": [{"status": 1, "verdict": "free"}]})


class ExtraFileTest(unittest.TestCase):
    def test_extra_platforms_are_appended(self):
        path = write_json({"platforms": [{"name": "hackernews", "url": "https://news.ycombinator.com/user?id={handle}", "rules": [{"status": 404, "verdict": "free"}]}]})
        try:
            platforms = load_platforms(extra_path=path)
            names = [platform["name"] for platform in platforms]
            self.assertIn("hackernews", names)
            self.assertEqual(len(names), 21)
        finally:
            os.unlink(path)

    def test_extra_platform_replaces_a_built_in_with_the_same_name(self):
        path = write_json({"platforms": [{"name": "github", "url": "https://example.com/{handle}", "rules": [{"status": 200, "verdict": "free"}]}]})
        try:
            platforms = load_platforms(extra_path=path)
            github = [platform for platform in platforms if platform["name"] == "github"][0]
            self.assertEqual(github["url"], "https://example.com/{handle}")
            self.assertEqual(len(platforms), 20)
        finally:
            os.unlink(path)

    def test_example_file_in_the_repo_loads(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        example = os.path.join(here, "examples", "custom-platforms.json")
        platforms = load_platforms(extra_path=example)
        self.assertIn("hackernews", [platform["name"] for platform in platforms])
        self.assertIn("keybase", [platform["name"] for platform in platforms])

    def test_broken_json_is_reported(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        handle.write("{not json")
        handle.close()
        try:
            with self.assertRaises(ConfigError):
                load_platforms(extra_path=handle.name)
        finally:
            os.unlink(handle.name)

    def test_missing_file_is_reported(self):
        with self.assertRaises(ConfigError):
            load_platforms(extra_path="/nonexistent/platforms.json")


if __name__ == "__main__":
    unittest.main()
