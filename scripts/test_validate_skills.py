"""Regression cases for the release gate's own checks (stdlib only, no network).

    python scripts/test_validate_skills.py

Each case feeds one example or one piece of text to a check in
``validate_skills.py`` and looks at the problems it records; nothing on disk is
changed.
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

import gen_references
import tool_map
import validate_skills

SPEC, _DIGEST = gen_references.load_snapshot()
OPERATIONS = gen_references.collect_operations(SPEC)
CURRENT_ID = "amazon_product_details"
# The five ids of the /v1/scrapers catalogue (flowda-web-openapi 5d2c9fb).
CURRENT_IDS = ("amazon_product_details", "amazon_product_search", "amazon_product_reviews",
               "amazon_seller_feedback", "walmart_product_details")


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
        examples = OPERATIONS["executeScraper"]["operation"]["requestBody"]["content"]["application/json"]["examples"]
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

    def test_current_template_ids_pass(self):
        for template_id in CURRENT_IDS:
            with self.subTest(template_id=template_id):
                self.assertEqual(self.check({"template": template_id, "params": {"asin": "B0CQP17FZW"}}), [])

    def test_retired_template_ids_are_rejected(self):
        self.assertEqual(
            tool_map.RETIRED_TEMPLATE_IDS,
            {"amazon_product", "amazon_bestsellers", "walmart_search", "walmart_category"},
        )
        for template_id in sorted(tool_map.RETIRED_TEMPLATE_IDS):
            with self.subTest(template_id=template_id):
                self.assertRejected({"template": template_id, "params": {"asin": "B0CQP17FZW"}}, "old catalogue")

    def test_renamed_template_ids_are_rejected_with_the_new_id(self):
        self.assertEqual(
            tool_map.RENAMED_TEMPLATE_IDS,
            {
                "amazon_product_detail": "amazon_product_details",
                "amazon_search": "amazon_product_search",
                "amazon_reviews": "amazon_product_reviews",
                "walmart_product": "walmart_product_details",
            },
        )
        self.assertEqual(set(tool_map.RENAMED_TEMPLATE_IDS.values()) - set(CURRENT_IDS), set())
        self.assertFalse(set(tool_map.RENAMED_TEMPLATE_IDS) & set(CURRENT_IDS))
        for old, new in sorted(tool_map.RENAMED_TEMPLATE_IDS.items()):
            with self.subTest(template_id=old):
                found = self.check({"template": old, "params": {"asin": "B0CQP17FZW"}})
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"{old!r} is an old template id with no alias", found[0])
                self.assertIn(f"renamed to {new!r}", found[0])

    def test_template_id_pattern_and_type(self):
        self.assertRejected({"template": "Amazon-Product", "params": {}}, "does not match")
        self.assertRejected({"template": ["amazon_product_search"], "params": {}}, "expected string, got list")

    def test_type_inside_params_is_rejected(self):
        self.assertRejected({"template": CURRENT_ID, "params": {"type": "x", "asin": "B0"}}, "params.type: not allowed")

    def test_old_nested_body_is_rejected(self):
        found = self.check({"template": CURRENT_ID, "params": {"template": CURRENT_ID, "params": {"asin": "B0"}}})
        self.assertTrue(any("params.template: not allowed" in problem for problem in found), found)
        self.assertTrue(any("params.params: not allowed" in problem for problem in found), found)

    def test_id_inside_params_is_rejected(self):
        self.assertRejected({"template": CURRENT_ID, "params": {"script_id": CURRENT_ID}}, "params.script_id")
        self.assertRejected({"template": CURRENT_ID, "params": {"template_id": CURRENT_ID}}, "params.template_id")

    def test_removed_inputs_are_rejected(self):
        self.assertRejected({"template": CURRENT_ID, "params": {"url": "https://www.amazon.com/dp/B0CQP17FZW"}},
                            "params.url: not allowed")
        self.assertRejected({"template": CURRENT_ID, "params": {"asin": "B0CQP17FZW", "region": "US"}},
                            "params.region: not allowed")
        self.assertRejected({"template": CURRENT_ID, "params": {"scraper_id": CURRENT_ID}}, "params.scraper_id")

    def test_wrong_argument_names_are_rejected(self):
        found = self.check({"template_id": CURRENT_ID, "params": {"asin": "B0"}})
        self.assertTrue(any("not an argument of this tool" in problem for problem in found), found)
        self.assertTrue(any("missing required argument 'template'" in problem for problem in found), found)


class UnexposedRouteTest(unittest.TestCase):
    """The scan for routes of UNEXPOSED_OPERATIONS in prose."""

    patterns = validate_skills.unexposed_route_patterns(OPERATIONS)

    def scan(self, text: str, patterns=None, where: str = "doc.md") -> list[str]:
        return problems(validate_skills.scan_unexposed_routes, text, where, patterns or self.patterns)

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

    def test_retired_routes_are_caught(self):
        self.assertIn("/v1/scripts", tool_map.RETIRED_ROUTES)
        for text in ("GET /v1/scripts", "POST /v1/scripts/{script_id}", "/v1/scripts/amazon_product_search",
                     "https://openapi.flowda.ai/v1/scripts?category=ecommerce"):
            with self.subTest(text=text):
                found = self.scan(text + "\n")
                self.assertEqual(len(found), 1, found)
                self.assertIn("the retired /v1/scripts", found[0])
        for text in ("GET /v1/scrapers", "POST /v1/scrapers/{scraper_id}", "/v1/scripts_x", "scripts/tool_map.py"):
            with self.subTest(text=text):
                self.assertEqual(self.scan(text + "\n"), [])
        allowed = "<!-- allow-unexposed-routes:start -->\nThe old /v1/scripts paths answer 404.\n" \
                  "<!-- allow-unexposed-routes:end -->\n"
        self.assertEqual(self.scan(allowed), [])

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
        self.assertEqual(self.scan(text, where="case.yaml"), [])
        self.assertEqual(self.scan(text, where="evals/x/case.yml"), [])
        self.assertEqual(len(self.scan(text + "  - type: regex  # GET /v1/replay/x\n", where="case.yaml")), 1)

    def test_marker_in_prose_is_not_a_marker(self):
        text = "Wrap it in `<!-- allow-unexposed-routes:start -->` and `<!-- allow-unexposed-routes:end -->`.\n"
        self.assertEqual(self.scan(text), [])

    def test_html_marker_without_closing_is_rejected(self):
        start, end = "<!-- allow-unexposed-routes:start -->\n", "<!-- allow-unexposed-routes:end -->\n"
        for name, text in {
            "start": "<!-- allow-unexposed-routes:start\nGET /v1/replay/{request_id}\n" + end,
            "end": start + "GET /v1/replay/{request_id}\n<!-- allow-unexposed-routes:end\n",
            "trailing text": "<!-- allow-unexposed-routes:start --> note\n/v1/template\n" + end,
        }.items():
            with self.subTest(name=name):
                found = self.scan(text)
                self.assertTrue(any("malformed allow-unexposed-routes marker" in problem for problem in found), found)
                # The broken marker opens or closes nothing, so the route is not allowed.
                self.assertTrue(any("mentions" in problem for problem in found), found)

    def test_marker_form_follows_the_file_type(self):
        # In Markdown a "#" line is a heading: not a marker, not an error.
        heading = "# allow-unexposed-routes:start\nText.\n# allow-unexposed-routes:end\n"
        self.assertEqual(self.scan(heading), [])
        self.assertEqual(len(self.scan(heading + "GET /v1/replay/{request_id}\n")), 1)
        self.assertEqual(len(self.scan("# allow-unexposed-routes:start\nGET /v1/replay/x\n"
                                       "# allow-unexposed-routes:end\n")), 1)
        # In YAML the HTML form, or a "#" line that is not exact, is a format error.
        for line in ("<!-- allow-unexposed-routes:start -->", "#allow-unexposed-routes:start",
                     "# allow-unexposed-routes:start  ", "# allow-unexposed-routes:begin"):
            with self.subTest(line=line):
                found = self.scan(f"a: 1\n{line}\n", where="case.yaml")
                self.assertTrue(any("malformed" in problem for problem in found), found)

    def test_marker_in_a_markdown_fence_is_ignored(self):
        for fence, close in (("```", "```"), ("~~~", "~~~"), ("````markdown", "````")):
            with self.subTest(fence=fence):
                text = f"Example:\n{fence}\n<!-- allow-unexposed-routes:start -->\n{close}\nAfter.\n"
                self.assertEqual(self.scan(text), [])
                broken = f"{fence}\n<!-- allow-unexposed-routes:end\n{close}\n"
                self.assertEqual(self.scan(broken), [])
        # A fence does not hide a route, and markers after it count again.
        found = self.scan("```\nGET /v1/replay/{request_id}\n```\n<!-- allow-unexposed-routes:start -->\n")
        self.assertEqual(len(found), 2, found)
        self.assertTrue(any("never closed" in problem for problem in found), found)
        # A shorter or different closing line does not end the fence.
        text = "````\n```\n<!-- allow-unexposed-routes:start -->\n~~~\n````\n"
        self.assertEqual(self.scan(text), [])

    def test_markers_in_a_yaml_block_scalar_are_text(self):
        text = (
            "graders:\n"
            "  - type: llm\n"
            "    criteria: >-\n"
            "      # allow-unexposed-routes:start\n"
            "      Calling GET /v1/replay/{request_id} is a fail.\n"
            "\n"
            "      # allow-unexposed-routes:end\n"
            "  - type: regex\n"
        )
        found = self.scan(text, where="case.yaml")
        self.assertEqual(len(found), 1, found)
        self.assertIn("case.yaml:5: mentions", found[0])
        # Every block scalar header form, including a sequence entry and a comment.
        for header, body_indent in (("key: |", 2), ("key: |-", 2), ("key: >+", 2), ("key: |2 # note", 2),
                                    ("- |", 2), ("- key: >", 4), ("  - - |", 6)):
            with self.subTest(header=header):
                single = f"{header}\n{' ' * body_indent}# allow-unexposed-routes:start\n"
                self.assertEqual(self.scan(single, where="case.yaml"), [])
        # A marker after the block scalar, back at the parent's indentation, counts again.
        after = "prompt: |\n  text\n# allow-unexposed-routes:start\n"
        self.assertTrue(any("never closed" in problem for problem in self.scan(after, where="case.yaml")))
        # So does a comment line indented less than the scalar's content (it ends the scalar).
        between = "prompt: |\n    text\n  # allow-unexposed-routes:start\n"
        self.assertTrue(any("never closed" in problem for problem in self.scan(between, where="case.yaml")))
        # An indentation indicator fixes the content indentation even when the first line is deeper.
        explicit = "prompt: |2\n    text\n  # allow-unexposed-routes:start\n"
        self.assertEqual(self.scan(explicit, where="case.yaml"), [])

    def test_broken_allow_blocks_fail(self):
        start, end = "<!-- allow-unexposed-routes:start -->\n", "<!-- allow-unexposed-routes:end -->\n"
        cases = {
            "never closed": start + "/v1/template\n",
            "without a start": "/v1/scrapers\n" + end,
            "inside the block opened": start + start + "/v1/template\n" + end,
            "mentions no unexposed route": start + "GET /v1/scrapers\n" + end,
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


class TemplateIdSnapshotTest(unittest.TestCase):
    """check_contract keeps RENAMED_TEMPLATE_IDS and RETIRED_TEMPLATE_IDS in step with the snapshot."""

    def contract_problems(self, spec) -> list[str]:
        with mock.patch.object(gen_references, "load_snapshot", return_value=(spec, _DIGEST)):
            return [problem for problem in problems(validate_skills.check_contract) if "TEMPLATE_IDS" in problem]

    def test_snapshot_passes(self):
        self.assertEqual(self.contract_problems(SPEC), [])

    def test_old_id_back_in_the_snapshot_fails(self):
        for old in ("amazon_search", "amazon_bestsellers"):
            with self.subTest(old=old):
                spec = json.loads(json.dumps(SPEC))
                operation = spec["paths"]["/v1/scrapers/{scraper_id}"]["post"]
                operation["description"] += f"\nFor example `{old}`."
                found = self.contract_problems(spec)
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"lists {old!r}, but the snapshot's template operations still use it", found[0])

    def test_new_id_missing_from_the_snapshot_fails(self):
        text = json.dumps(SPEC).replace("walmart_product_details", "walmart_product_x")
        found = self.contract_problems(json.loads(text))
        self.assertEqual(len(found), 1, found)
        self.assertIn("'walmart_product_details', which the snapshot's template operations never mention", found[0])

    def test_old_ids_only_in_old_template_operations_pass(self):
        # The legacy /v1/template* operations keep their old ids (amazon_search, walmart_product);
        # only the operations behind the template tools are checked.
        legacy = json.dumps([OPERATIONS[op]["operation"] for op in ("template", "listTemplates")])
        self.assertIn('"amazon_search"', legacy)
        self.assertIn('"walmart_product"', legacy)
        self.assertEqual(self.contract_problems(SPEC), [])


class ErrorFactsTest(unittest.TestCase):
    """check_error_facts keeps error statuses and billing in step with the snapshot."""

    STATUS, UNBILLED = validate_skills.spec_error_facts(SPEC)
    COSTS_SOMETHING = "says the call costs something"

    def scan(self, text: str) -> list[str]:
        return problems(validate_skills.scan_error_facts, text, "doc.md", self.STATUS, self.UNBILLED)

    def assertCostClaim(self, text: str) -> None:
        found = self.scan(text)
        self.assertEqual(len(found), 1, f"{text!r}: {found}")
        self.assertIn(self.COSTS_SOMETHING, found[0])

    def table_problems(self, errors_text: str) -> list[str]:
        """Run the whole check with errors.md replaced by ``errors_text``; keep its own problems."""
        real = validate_skills.read_text

        def fake(path):
            if path == validate_skills.REPO / validate_skills.ERRORS_REFERENCE:
                return errors_text
            return real(path)

        with mock.patch.object(validate_skills, "read_text", side_effect=fake):
            found = problems(validate_skills.check_error_facts)
        return [problem for problem in found if validate_skills.ERRORS_REFERENCE in problem]

    def errors_md(self) -> str:
        return validate_skills.read_text(validate_skills.REPO / validate_skills.ERRORS_REFERENCE)

    def row(self, code: str) -> str:
        return next(line for line in self.errors_md().split("\n") if line.startswith(f"| `{code}` |"))

    def test_snapshot_facts(self):
        # SC-04: 16000 / 16001 answer 500, and the snapshot says both are not billed.
        self.assertEqual(self.STATUS["16000"], "500")
        self.assertEqual(self.STATUS["16001"], "500")
        self.assertLessEqual({"16000", "16001"}, self.UNBILLED)

    def test_repository_passes(self):
        self.assertEqual(problems(validate_skills.check_error_facts), [])

    # --- the envelope table in errors.md ---------------------------------------------------

    def test_16001_row_claiming_billing_fails(self):
        # The wording before the fix (errors.md:36 at d5fa42f).
        old_row = ("| `16001` | 500 | The fetch service did not answer in time | Report it; the fetch may "
                   "already have run and been billed | No blind retry |")
        found = self.table_problems(self.errors_md().replace(self.row("16001"), old_row))
        self.assertTrue(any("16001 is not billed; its row must say so" in p for p in found), found)
        self.assertTrue(any(self.COSTS_SOMETHING in p and "16001" in p for p in found), found)

    def test_row_status_must_follow_the_snapshot(self):
        text = self.errors_md().replace("| `16001` | 500 |", "| `16001` | 504 |")
        found = self.table_problems(text)
        self.assertTrue(any("code 16001 is listed as HTTP 504, the snapshot says 500" in p for p in found), found)

    def test_deleted_row_fails(self):
        for code in ("16000", "16001"):
            with self.subTest(code=code):
                text = self.errors_md().replace(self.row(code) + "\n", "")
                self.assertNotIn(f"| `{code}` |", text)
                found = self.table_problems(text)
                self.assertEqual(found, [f"{validate_skills.ERRORS_REFERENCE}: the envelope table has no row for "
                                         f"{code} (HTTP 500, not billed in the snapshot)"])

    def test_every_5xx_and_unbilled_code_needs_a_row(self):
        required = {code for code, http in self.STATUS.items() if http.startswith("5")} | self.UNBILLED
        self.assertLessEqual({"10000", "14000", "16000", "16001", "16009", "16010"}, required)
        text = self.errors_md()
        for code in sorted(required):
            with self.subTest(code=code):
                found = self.table_problems(text.replace(self.row(code) + "\n", ""))
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"has no row for {code} (HTTP {self.STATUS[code]}", found[0])

    def test_row_with_a_cost_claim_fails(self):
        for cell in ("Report it; it may cost credits", "Costs 1 credit", "Report it; it can incur a charge"):
            with self.subTest(cell=cell):
                row = f"| `16001` | 500 | The fetch service did not answer in time; not charged | {cell} | No |"
                found = self.table_problems(self.errors_md().replace(self.row("16001"), row))
                self.assertEqual(len(found), 1, found)
                self.assertIn(self.COSTS_SOMETHING, found[0])

    # --- status / code pairs ---------------------------------------------------------------

    def test_old_status_pairs_fail(self):
        for text in ("a failed run is 502 / `16000`.", "| 502, code `16000` on `flowda_template` | x |",
                     "it answers 504 / 16001"):
            with self.subTest(text=text):
                found = self.scan(text)
                self.assertEqual(len(found), 1, found)
                self.assertIn("but the snapshot answers", found[0])

    def test_current_status_pairs_pass(self):
        self.assertEqual(self.scan("a failed run is 500 / `16000`; 503 / `16010`; 400, code `16002`."), [])

    # --- billing claims next to an unbilled code ---------------------------------------------

    def test_cost_claims_in_every_form_fail(self):
        # One verb / noun family per group, each in several tenses, modals and word orders,
        # so the check is not tied to one sentence.
        subjects = ("`16001`", "A 500 / `16001`", "On `16001` the call", "A `16xxx` failure")
        predicates = (
            # bill
            "may have been billed", "might already have been billed", "could still be billed", "is billed",
            "was billed", "gets billed", "is billable", "will be billed again", "bills 2 credits",
            "may already have run and been billed",
            # charge
            "may be charged", "can still get charged", "was charged", "charges you", "charges the account",
            "is chargeable", "carries a charge",
            # cost
            "may cost credits", "could still cost credits", "costs 1 credit", "costs 0.5 credits",
            "can cost you credits", "may cost money", "would cost a credit",
            # incur / fee
            "can incur a charge", "incurs fees", "incurred a fee", "may incur charges", "triggers a fee",
            "results in billing", "leads to a charge",
            # credits used / deducted
            "uses 1 credit", "consumes credits", "spends 5 credits", "takes credits", "deducts credits",
            "debits 1 credit",
        )
        for subject in subjects:
            for predicate in predicates:
                with self.subTest(text=f"{subject} {predicate}."):
                    self.assertCostClaim(f"{subject} {predicate}.")

    def test_cost_claim_with_credits_as_subject_fails(self):
        for text in ("On `16001` credits are deducted.", "After `16000`, credits still get used.",
                     "For `16001` your credits were charged."):
            with self.subTest(text=text):
                self.assertCostClaim(text)

    def test_cost_claim_in_a_later_clause_fails(self):
        # Saying "not billed" once does not cover a claim about the same call later on.
        for text in (
            "`16000` is not billed, but the call might have been charged.",
            "`16001` is not billed, but it may cost credits.",
            "`16001` is uncharged; however the call costs 1 credit.",
            "`16001`: nothing was charged, and it may still incur a fee.",
            "`16001` may be billed again.",
        ):
            with self.subTest(text=text):
                self.assertCostClaim(text)

    def test_billing_without_saying_unbilled_fails(self):
        for text in ("After `16001`, check how much was billed in the console.",
                     "After `16001`, look up the billing record.", "`16001` and the cost of the call."):
            with self.subTest(text=text):
                found = self.scan(text)
                self.assertEqual(len(found), 1, found)

    def test_unbilled_wordings_pass(self):
        for text in (
            "`16001` is not charged.",
            "`16001` is not billed.",
            "500 / `16000`, uncharged.",
            "`16001`: nothing was charged.",
            "`16001` costs nothing.",
            "`16001` costs 0.",
            "`16001` costs 0 credits.",
            "`16001` costs no credits.",
            "`16001` does not cost credits.",
            "`16001` does not incur a charge.",
            "`16001` takes no credits.",
            "`16001` is free of charge.",
            "| 503, code `16010` | nothing ran or was charged | retry |",
            "all answer 500 / `16000`, and none of them is billed.",
            "A run that fails (500 / `16000`) costs nothing.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.scan(text), [])

    def test_claims_about_another_call_pass(self):
        for text in (
            "| 500, code `16000` | Not charged | Report it; a new run is billed again |",
            "A failed run (500 / `16000`) costs nothing; a successful run is charged its `credits_used`.",
            "Listing is free; a run is charged its `credits_used`, and a failed run (500 / `16000`) costs nothing.",
            "`16001` is not charged: a retry is a new call, billed again when it succeeds.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.scan(text), [])

    def test_timeout_without_a_code_is_not_checked(self):
        # A timeout with no envelope really is unknown; only a named unbilled code is held to the snapshot.
        self.assertEqual(self.scan("After a timeout the call may already have been billed."), [])
        self.assertEqual(self.scan("After a timeout the call may cost credits."), [])

    def test_codes_in_other_units_do_not_leak(self):
        text = "| `16001` | 500 | Not charged | x |\n| `13004` | 429 | The call may cost credits | x |\n"
        self.assertEqual(self.scan(text), [])
        self.assertEqual(self.scan("- `16000` is not billed.\n- A timeout may have been billed.\n"), [])

    def test_navigation_is_not_a_billing_statement(self):
        # A link (label and target), a reference link, a file name, a path or a URL only says where
        # to read more: "costs" or "billing" there names a page and claims nothing about 16001.
        for text in (
            "| 429 `13000` / `16003` | `references/costs-and-limits.md` |",
            "See [costs](references/costs-and-limits.md) for 16001.",
            "See [costs](references/costs-and-limits.md) for `16001`.",
            "See [billing guidance](docs/billing.md) for 16001.",
            "See [the billing FAQ][billing] for `16001`.",
            "Read costs-and-limits.md for 16001.",
            "Read `costs-and-limits.md` for `16001`.",
            "Details for 16001 are in docs/costs/limits.",
            "See https://flowda.ai/docs/billing for 16001.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.scan(text), [])

    def test_navigation_does_not_hide_a_claim(self):
        # Dropping the link leaves the rest of the sentence checked, and a label that is itself
        # a claim still counts.
        for text in (
            "For 16001 see [costs](costs.md): the call is billed.",
            "`16001` [may cost credits](costs.md).",
            "Read costs-and-limits.md: 16001 costs 1 credit.",
        ):
            with self.subTest(text=text):
                self.assertCostClaim(text)
        found = self.scan("See [costs](costs.md), then check the billing record for 16001.")
        self.assertEqual(len(found), 1, found)
        self.assertIn("without saying it is not billed", found[0])

    def test_another_call_billed_in_its_own_clause_passes(self):
        # The natural wordings: no "not charged" anywhere, the billing clause is about another call.
        for text in (
            "After 16001, a new run is billed again.",
            "For 16001, a successful run is charged.",
            "The failed call 16001 is free; a new call is billed.",
            "After `16001` report the request_id; a retry is a new call and is charged when it succeeds.",
            "On `16001` nothing ran, but another run would cost credits.",
            "After `16001`, the next run uses 1 credit.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.scan(text), [])

    def test_another_call_does_not_cover_the_code_clause(self):
        # The exemption is per clause: in the code's own clause, or with no other call named,
        # billing words still fail.
        for text in (
            "16001 means a new run is billed again.",
            "16001 may be billed again.",
            "After 16001, a run is billed.",
            "After 16001, the call may cost credits.",
            "Listing is free; 16001 is billed.",
        ):
            with self.subTest(text=text):
                self.assertCostClaim(text)
        found = self.scan("After 16001, check the billing record.")
        self.assertEqual(len(found), 1, found)
        self.assertIn("without saying it is not billed", found[0])

    def test_free_is_an_unbilled_wording(self):
        for text in ("16001 is free.", "`16001` is free of charge.", "A `16001` failure is always free.",
                     "`16001` stays free; check the billing page anyway.", "`16001` comes back for free."):
            with self.subTest(text=text):
                self.assertEqual(self.scan(text), [])
        # "free" only negates what it is said of.
        for text in ("16001 is free, but it is billed.", "16001 is a free-form failure and is billed.",
                     "Feel free to retry: 16001 is billed.", "Listing is free; 16001 is billed."):
            with self.subTest(text=text):
                self.assertCostClaim(text)
        # "Listing is free" is about listing: it does not say the 16001 failure is unbilled.
        found = self.scan("Listing is free; check the billing record after 16001.")
        self.assertEqual(len(found), 1, found)
        self.assertIn("without saying it is not billed", found[0])

    def test_aside_in_parentheses_stays_in_its_clause(self):
        # A claim after an aside is still about the code before it.
        for text in (
            "A failed run (500 / `16000`, also when the run reaches `timeout_ms`) costs 1 credit.",
            "A failed run (500 / `16000`) or a refused request costs 2 credits.",
            "A run that fails (500 / `16000`; with details, lookups pending) is billed.",
        ):
            with self.subTest(text=text):
                self.assertCostClaim(text)
        self.assertEqual(
            self.scan("A failed run (500 / `16000`, also when the run reaches `timeout_ms`) costs nothing."), [])

    def test_claims_injected_into_repository_files_fail(self):
        # Each real sentence, flipped from "costs nothing" to a charge, must be caught in place.
        flips = (
            ("README.md", "costs nothing. A run of", "costs 1 credit. A run of"),
            ("skills/flowda/references/capabilities.md", "pending — and costs 0.", "pending — and costs 1 credit."),
            ("skills/flowda/references/costs-and-limits.md", "it answers 500 / `16000` and costs nothing.",
             "it answers 500 / `16000` and is billed."),
            ("skills/flowda-template/SKILL.md", "- a failed run (500 / `16000`) or a refused request costs 0",
             "- a failed run (500 / `16000`) or a refused request costs 2 credits"),
            ("docs/install.md", "| 500, code `16000` on `flowda_template` | The data source failed",
             "| 500, code `16000` on `flowda_template` | The run is billed; the data source failed"),
            (validate_skills.ERRORS_REFERENCE, "nothing was charged, but the fetch may still have run",
             "the fetch may cost credits"),
        )
        real = validate_skills.read_text
        for name, before, after in flips:
            with self.subTest(file=name):
                path = validate_skills.REPO / name
                self.assertIn(before, real(path))

                def fake(candidate, path=path, before=before, after=after):
                    text = real(candidate)
                    return text.replace(before, after) if candidate == path else text

                with mock.patch.object(validate_skills, "read_text", side_effect=fake):
                    found = problems(validate_skills.check_error_facts)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(name + ":"), found)
                self.assertIn(self.COSTS_SOMETHING, found[0])

    def test_code_at_the_end_of_a_sentence_is_read(self):
        self.assertCostClaim("The call is billed when it ends with 16001.")
        found = self.scan("Check the billing record after 16001.")
        self.assertEqual(len(found), 1, found)
        self.assertIn("without saying it is not billed", found[0])
        found = self.scan("It answers 502 / 16000.")
        self.assertEqual(len(found), 1, found)
        self.assertIn("quotes 502 / 16000", found[0])
        # Not codes: a longer number, or a decimal.
        self.assertEqual(self.scan("It may cost credits after 160010 retries."), [])
        self.assertEqual(self.scan("It may cost 16001.5 credits."), [])

    def test_eval_counter_example_clause_is_skipped(self):
        text = "It says 500 / 16000 is unbilled; saying the run may have been charged is a fail."
        self.assertEqual(self.scan(text), [])
        text = "500 / 16000 is unbilled, and claiming it may cost credits is a fail."
        self.assertEqual(self.scan(text), [])

    def test_counter_example_does_not_hide_the_rest_of_the_sentence(self):
        # Only the quoted wrong answer is skipped; a real claim in the same sentence still fails.
        self.assertCostClaim("500 / 16000 may cost credits; saying otherwise is a fail.")
        self.assertCostClaim("`16001` is billed, and saying the run was free is a fail.")
        self.assertCostClaim("`16001` may cost credits. Missing the request_id is a fail.")

    def test_line_number_is_reported(self):
        found = self.scan("intro\n\nA first sentence.\nThen `16001` may have been billed.\n")
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("doc.md:4:"), found)


class RepositoryTest(unittest.TestCase):
    """The checks pass on the files as committed."""

    def test_request_examples(self):
        self.assertEqual(problems(validate_skills.check_request_examples), [])

    def test_unexposed_routes(self):
        self.assertEqual(problems(validate_skills.check_unexposed_routes), [])

    def test_error_facts(self):
        self.assertEqual(problems(validate_skills.check_error_facts), [])


if __name__ == "__main__":
    unittest.main()
