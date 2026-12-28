"""Regression cases for the release gate's own checks (stdlib only, no network).

    python scripts/test_validate_skills.py

Each case feeds one example or one piece of text to a check in
``validate_skills.py`` and looks at the problems it records; nothing on disk is
changed.
"""

from __future__ import annotations

import unittest
from unittest import mock

import gen_references
import tool_map
import validate_skills

SPEC, _DIGEST = gen_references.load_snapshot()
OPERATIONS = gen_references.collect_operations(SPEC)
CURRENT_ID = "amazon_product_detail"


def problems(check, *args) -> list[str]:
    """Run one check with a clean problem list and return what it recorded."""
    validate_skills.errors.clear()
    try:
        check(*args)
        return list(validate_skills.errors)
    finally:
        validate_skills.errors.clear()


class TemplateExampleTest(unittest.TestCase):
    """The `<!-- request-example: flowda_template -->` checks."""

    def check(self, value) -> list[str]:
        return problems(validate_skills.check_request_example, SPEC, OPERATIONS, "flowda_template", value, "example")

    def assertRejected(self, value, fragment: str) -> None:
        found = self.check(value)
        self.assertTrue(any(fragment in problem for problem in found), f"{fragment!r} not in {found}")

    def test_current_example_passes(self):
        self.assertEqual(self.check({"template": CURRENT_ID, "params": {"asin": "B0CQP17FZW"}}), [])

    def test_spec_named_examples_pass(self):
        examples = OPERATIONS["executeScript"]["operation"]["requestBody"]["content"]["application/json"]["examples"]
        self.assertTrue(examples)
        for name, example in examples.items():
            template_id = example["summary"].split(" ", 1)[0]
            with self.subTest(name=name):
                self.assertEqual(self.check({"template": template_id, "params": example["value"]}), [])

    def test_null_params_is_checked_and_rejected(self):
        self.assertRejected({"template": CURRENT_ID, "params": None}, "example: flowda_template: null is not allowed")

    def test_missing_params_is_rejected(self):
        self.assertRejected({"template": CURRENT_ID}, "missing the 'params' argument")

    def test_non_object_params_is_rejected(self):
        self.assertRejected({"template": CURRENT_ID, "params": "asin=B0CQP17FZW"}, "expected an object, got str")
        self.assertRejected({"template": CURRENT_ID, "params": [{"asin": "B0CQP17FZW"}]}, "expected an object, got list")

    def test_non_object_arguments_are_rejected(self):
        self.assertRejected([CURRENT_ID, {"asin": "B0CQP17FZW"}], "expected an object, got list")

    def test_retired_template_ids_are_rejected(self):
        self.assertEqual(
            tool_map.RETIRED_TEMPLATE_IDS,
            {"amazon_product", "amazon_bestsellers", "walmart_search", "walmart_category"},
        )
        for template_id in sorted(tool_map.RETIRED_TEMPLATE_IDS):
            with self.subTest(template_id=template_id):
                self.assertRejected({"template": template_id, "params": {"asin": "B0CQP17FZW"}}, "old catalogue")

    def test_template_id_pattern_and_type(self):
        self.assertRejected({"template": "Amazon-Product", "params": {}}, "does not match")
        self.assertRejected({"template": ["amazon_search"], "params": {}}, "expected string, got list")

    def test_type_inside_params_is_rejected(self):
        self.assertRejected({"template": CURRENT_ID, "params": {"type": "x", "asin": "B0"}}, "params.type: not allowed")

    def test_old_nested_body_is_rejected(self):
        found = self.check({"template": CURRENT_ID, "params": {"template": CURRENT_ID, "params": {"asin": "B0"}}})
        self.assertTrue(any("params.template: not allowed" in problem for problem in found), found)
        self.assertTrue(any("params.params: not allowed" in problem for problem in found), found)

    def test_id_inside_params_is_rejected(self):
        self.assertRejected({"template": CURRENT_ID, "params": {"script_id": CURRENT_ID}}, "params.script_id")
        self.assertRejected({"template": CURRENT_ID, "params": {"template_id": CURRENT_ID}}, "params.template_id")

    def test_wrong_argument_names_are_rejected(self):
        found = self.check({"template_id": CURRENT_ID, "params": {"asin": "B0"}})
        self.assertTrue(any("not an argument of this tool" in problem for problem in found), found)
        self.assertTrue(any("missing required argument 'template'" in problem for problem in found), found)


class UnexposedRouteTest(unittest.TestCase):
    """The scan for routes of UNEXPOSED_OPERATIONS in prose."""

    patterns = validate_skills.unexposed_route_patterns(OPERATIONS)

    def scan(self, text: str, patterns=None) -> list[str]:
        return problems(validate_skills.scan_unexposed_routes, text, "doc.md", patterns or self.patterns)

    def test_every_unexposed_route_is_caught(self):
        self.assertTrue(tool_map.UNEXPOSED_OPERATIONS)
        for op in sorted(tool_map.UNEXPOSED_OPERATIONS):
            method, path = OPERATIONS[op]["method"], OPERATIONS[op]["path"]
            with self.subTest(op=op):
                self.assertEqual(len(self.scan(f"Call `{method} {path}` instead.\n")), 1)
                self.assertEqual(len(self.scan(f"https://openapi.flowda.ai{path}\n")), 1)

    def test_concrete_and_bare_routes_are_caught(self):
        for text in ("/v1/replay/req_0123456789abcdef", "the /v1/replay endpoint", "/v1/templates/amazon_product",
                     "POST /v1/template with a body", "(/v1/credits/balance)"):
            with self.subTest(text=text):
                found = self.scan(text + "\n")
                self.assertEqual(len(found), 1, found)
                self.assertIn("doc.md:1:", found[0])

    def test_tool_routes_and_lookalikes_pass(self):
        for op in sorted(tool_map.TOOL_BY_OPERATION):
            with self.subTest(op=op):
                self.assertEqual(self.scan(f"{OPERATIONS[op]['method']} {OPERATIONS[op]['path']}\n"), [])
        for text in ("https://openapi.flowda.ai/v1/openapi.json", "/v1/credits", "/v1/templates_x", "/v1/replays",
                     "the template route", "flowda_templates_get"):
            with self.subTest(text=text):
                self.assertEqual(self.scan(text + "\n"), [])

    def test_line_number_is_reported(self):
        found = self.scan("one\ntwo\nsee /v1/replay/{request_id}\n")
        self.assertEqual(len(found), 1)
        self.assertIn("doc.md:3:", found[0])

    def test_markdown_allow_block(self):
        text = (
            "Intro.\n"
            "<!-- allow-unexposed-routes:start -->\n"
            "The old /v1/template route is gone; GET /v1/templates too.\n"
            "<!-- allow-unexposed-routes:end -->\n"
            "Outro.\n"
        )
        self.assertEqual(self.scan(text), [])
        self.assertEqual(len(self.scan(text + "But /v1/replay/x is not allowed here.\n")), 1)

    def test_yaml_allow_block(self):
        text = (
            "graders:\n"
            "  # allow-unexposed-routes:start\n"
            "  - type: llm\n"
            "    criteria: >-\n"
            "      Calling GET /v1/replay/{request_id} is a fail.\n"
            "  # allow-unexposed-routes:end\n"
        )
        self.assertEqual(self.scan(text), [])

    def test_marker_in_prose_is_not_a_marker(self):
        text = "Wrap it in `<!-- allow-unexposed-routes:start -->` and `<!-- allow-unexposed-routes:end -->`.\n"
        self.assertEqual(self.scan(text), [])

    def test_broken_allow_blocks_fail(self):
        start, end = "<!-- allow-unexposed-routes:start -->\n", "<!-- allow-unexposed-routes:end -->\n"
        cases = {
            "never closed": start + "/v1/template\n",
            "without a start": "/v1/scripts\n" + end,
            "inside the block opened": start + start + "/v1/template\n" + end,
            "mentions no unexposed route": start + "GET /v1/scripts\n" + end,
        }
        for fragment, text in cases.items():
            with self.subTest(fragment=fragment):
                found = self.scan(text)
                self.assertTrue(any(fragment in problem for problem in found), found)

    def test_prefix_shared_with_a_tool_route_needs_the_method(self):
        operations = {
            "listJobs": {"method": "GET", "path": "/v1/jobs"},
            "getJob": {"method": "GET", "path": "/v1/jobs/{id}"},
            "archiveJob": {"method": "POST", "path": "/v1/jobs/{id}/archive"},
            "deleteJob": {"method": "DELETE", "path": "/v1/jobs/{id}"},
        }
        with mock.patch.object(tool_map, "TOOL_BY_OPERATION", {"listJobs": "x_list", "getJob": "x_get"}), \
                mock.patch.object(tool_map, "UNEXPOSED_OPERATIONS", {"archiveJob": "r", "deleteJob": "r"}):
            patterns = validate_skills.unexposed_route_patterns(operations)
        for text, count in (
            ("GET /v1/jobs and GET /v1/jobs/{id}", 0),
            ("POST /v1/jobs/{id}/archive", 1),
            ("POST /v1/jobs/job_1/archive", 1),
            ("DELETE /v1/jobs/{id}", 1),
            ("DELETE /v1/jobs/{id}.", 1),
            ("DELETE /v1/jobs/{id}/archive", 0),
            ("DELETE /v1/jobs/job.1/archive", 0),
        ):
            with self.subTest(text=text):
                self.assertEqual(len(self.scan(text + "\n", patterns)), count)


class RepositoryTest(unittest.TestCase):
    """The checks pass on the files as committed."""

    def test_request_examples(self):
        self.assertEqual(problems(validate_skills.check_request_examples), [])

    def test_unexposed_routes(self):
        self.assertEqual(problems(validate_skills.check_unexposed_routes), [])


if __name__ == "__main__":
    unittest.main()
