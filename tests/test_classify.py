import unittest

from handle_audit.classify import classify, rule_matches
from handle_audit.http import Response


def platform(**overrides):
    base = {
        "name": "example",
        "label": "Example",
        "url": "https://example.com/{handle}",
        "rules": [],
        "default_verdict": "unknown",
        "default_reason": "unexpected HTTP {status}",
    }
    base.update(overrides)
    return base


class StatusRuleTest(unittest.TestCase):
    def test_404_is_free_and_200_is_taken(self):
        rules = [
            {"status": 404, "verdict": "free", "reason": "profile page returns 404"},
            {"status": 200, "verdict": "taken", "reason": "profile page returns 200"},
        ]
        self.assertEqual(classify(platform(rules=rules), Response(status=404), "nasa"), ("free", "profile page returns 404"))
        self.assertEqual(classify(platform(rules=rules), Response(status=200), "nasa"), ("taken", "profile page returns 200"))

    def test_status_list_matches_any_listed_code(self):
        rules = [{"status": [403, 429], "verdict": "unknown", "reason": "blocked ({status})"}]
        self.assertEqual(classify(platform(rules=rules), Response(status=429), "nasa")[0], "unknown")

    def test_first_matching_rule_wins(self):
        rules = [
            {"status": 200, "verdict": "unknown", "reason": "first"},
            {"status": 200, "verdict": "taken", "reason": "second"},
        ]
        self.assertEqual(classify(platform(rules=rules), Response(status=200), "nasa"), ("unknown", "first"))

    def test_unmatched_status_falls_back_to_the_default(self):
        rules = [{"status": 404, "verdict": "free", "reason": "nope"}]
        verdict, reason = classify(platform(rules=rules), Response(status=451), "nasa")
        self.assertEqual(verdict, "unknown")
        self.assertEqual(reason, "unexpected HTTP 451")

    def test_default_verdict_can_be_overridden(self):
        verdict, reason = classify(platform(default_verdict="free", default_reason="nothing matched"), Response(status=204), "nasa")
        self.assertEqual((verdict, reason), ("free", "nothing matched"))


class LoginWallTest(unittest.TestCase):
    def test_redirect_to_login_is_unknown_even_with_200(self):
        rules = [
            {"url_contains": "/accounts/login", "verdict": "unknown", "reason": "login wall"},
            {"status": 200, "verdict": "taken", "reason": "profile page returns 200"},
        ]
        response = Response(status=200, url="https://www.instagram.com/accounts/login/?next=/nasa/")
        self.assertEqual(classify(platform(rules=rules), response, "nasa"), ("unknown", "login wall"))

    def test_url_matches_is_case_insensitive(self):
        rules = [{"url_matches": "/LOGIN", "verdict": "unknown", "reason": "login wall"}]
        response = Response(status=200, url="https://www.facebook.com/login/?next=x")
        self.assertEqual(classify(platform(rules=rules), response, "nasa")[0], "unknown")

    def test_redirect_to_a_profile_is_not_a_login_wall(self):
        rules = [
            {"url_contains": "/login", "verdict": "unknown", "reason": "login wall"},
            {"status": 200, "verdict": "taken", "reason": "profile page returns 200"},
        ]
        response = Response(status=200, url="https://www.facebook.com/NASA/")
        self.assertEqual(classify(platform(rules=rules), response, "nasa")[0], "taken")


class BodyRuleTest(unittest.TestCase):
    def test_body_contains_ignores_case(self):
        rules = [{"body_contains": "user not found", "verdict": "free", "reason": "no such user"}]
        response = Response(status=200, body='{"message":"User Not Found."}')
        self.assertEqual(classify(platform(rules=rules), response, "nasa")[0], "free")

    def test_body_contains_accepts_several_needles(self):
        rules = [{"body_contains": ["author_url", "tiktok.com"], "verdict": "taken", "reason": "profile"}]
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body='"author_url":"x"'), "nasa")[0], "unknown")
        self.assertEqual(
            classify(platform(rules=rules), Response(status=200, body='"author_url":"https://www.tiktok.com/@x"'), "nasa")[0],
            "taken",
        )

    def test_body_matches_regex(self):
        rules = [{"body_matches": '"total"\\s*:\\s*[1-9]', "verdict": "taken", "reason": "maintainer found"}]
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body='{"total": 3}'), "nasa")[0], "taken")
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body='{"total": 0}'), "nasa")[0], "unknown")

    def test_body_matches_title_pattern(self):
        rules = [{"body_matches": "<title>[^<]+ - Twitch</title>", "verdict": "taken", "reason": "title has the name"}]
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body="<title>NASA - Twitch</title>"), "nasa")[0], "taken")
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body="<title>Twitch</title>"), "nasa")[0], "unknown")

    def test_empty_json_array_is_free(self):
        rules = [{"body_matches": "^\\s*\\[\\s*\\]\\s*$", "verdict": "free", "reason": "empty list"}]
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body="[]"), "nasa")[0], "free")
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body='[{"username":"nasa"}]'), "nasa")[0], "unknown")

    def test_conditions_are_combined_with_and(self):
        rules = [{"status": 200, "body_contains": "karma", "verdict": "taken", "reason": "profile with karma"}]
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body="karma: 12"), "nasa")[0], "taken")
        self.assertEqual(classify(platform(rules=rules), Response(status=500, body="karma: 12"), "nasa")[0], "unknown")
        self.assertEqual(classify(platform(rules=rules), Response(status=200, body="nothing"), "nasa")[0], "unknown")


class HandleSubstitutionTest(unittest.TestCase):
    def test_handle_is_formatted_into_url_conditions(self):
        rules = [{"url_contains": "/{handle}/", "verdict": "taken", "reason": "path keeps the name"}]
        response = Response(status=200, url="https://example.com/nasa/profile")
        self.assertTrue(rule_matches(rules[0], response, "nasa"))
        self.assertFalse(rule_matches(rules[0], response, "other"))

    def test_handle_is_formatted_into_body_conditions(self):
        rules = [{"body_contains": '"uniqueId":"{handle}"', "verdict": "taken", "reason": "profile payload"}]
        response = Response(status=200, body='{"uniqueId":"nasa"}')
        self.assertTrue(rule_matches(rules[0], response, "nasa"))
        self.assertFalse(rule_matches(rules[0], response, "other"))

    def test_handle_is_formatted_into_the_reason(self):
        rules = [{"status": 200, "verdict": "taken", "reason": "{handle} has a page"}]
        self.assertEqual(classify(platform(rules=rules), Response(status=200), "nasa"), ("taken", "nasa has a page"))


class FailureTest(unittest.TestCase):
    def test_a_failed_request_is_unknown_never_free(self):
        verdict, reason = classify(platform(rules=[{"status": 404, "verdict": "free", "reason": "nope"}]), Response(error="timed out"), "nasa")
        self.assertEqual(verdict, "unknown")
        self.assertEqual(reason, "request failed: timed out")

    def test_reasons_are_trimmed_to_one_line(self):
        rules = [{"status": 200, "verdict": "taken", "reason": "x" * 400}]
        verdict, reason = classify(platform(rules=rules), Response(status=200), "nasa")
        self.assertLessEqual(len(reason), 140)
        self.assertTrue(reason.endswith("..."))
        self.assertNotIn("\n", reason)


if __name__ == "__main__":
    unittest.main()
