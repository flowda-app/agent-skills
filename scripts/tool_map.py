"""The only hand-maintained contract table in this repository.

Everything else about a tool — route, method, scope, field names, limits — is
derived from ``spec/openapi.snapshot.json``. This table mirrors what the OpenAPI
document cannot express, exactly like ``operations.go`` in ``flowda-mcp-service``:

* ``tool``     the MCP tool name (the mapping is deliberate: ``checkWatchJob`` is
               "run one check now", not "list checks");
* ``budget_s`` the ``/v1`` request budget from ``configs/config.yaml``;
* ``credits``  the pre-charge estimate the MCP gateway records (0 for the free read
               endpoints, and for the billed operations in ``BILLED_WITHOUT_ESTIMATE``);
* ``group``    which generated field-reference file the operation belongs to.

Two more tables record what the snapshot cannot show about a tool's arguments:

* ``ARGUMENT_NAMES`` renames a path parameter for the MCP tool. The template
  tools call the ``/v1/scrapers`` routes, whose path parameter is ``scraper_id``;
  the tools name it ``template_id`` (``flowda_templates_get``) and ``template``
  (``flowda_template``), because the product calls these templates.
* ``BODY_ARGUMENT`` names the single object argument that carries a request body
  without fixed fields: ``flowda_template`` takes ``template`` plus ``params``
  and sends ``params`` verbatim as the ``POST`` body.

``UNEXPOSED_OPERATIONS`` is the explicit exclusion list: operations that are in
the snapshot (which is the published document, verbatim) but deliberately not
tools, each with the reason — the same idea as ``unexposedOperations`` in the
MCP gateway. An operation must be in exactly one of the two tables.

``scripts/validate_skills.py`` fails when this table and the snapshot disagree,
and — when a ``flowda-mcp-service`` checkout sits next to this repository —
when the tool names, budgets or credit estimates drift from its
``internal/contract/operations.go``.
"""

from __future__ import annotations

# (operation_id, tool_name, budget_seconds, gateway_credits, group)
OPERATIONS: list[tuple[str, str, int, float, str]] = [
    ("account", "flowda_account", 10, 0, "meta"),
    ("listRegions", "flowda_regions", 10, 0, "meta"),
    ("listSearchCountries", "flowda_search_countries", 10, 0, "meta"),
    ("listSearchLanguages", "flowda_search_languages", 10, 0, "meta"),
    ("extract", "flowda_extract", 130, 1, "extract"),
    # Templates run on the /v1/scrapers routes (flowda-web-openapi 1.4.0). A run has
    # no fixed MCP estimate (see BILLED_WITHOUT_ESTIMATE); the catalogue reads are free.
    ("executeScraper", "flowda_template", 130, 0, "template"),
    ("listScrapers", "flowda_templates_list", 30, 0, "template"),
    ("getScraper", "flowda_templates_get", 30, 0, "template"),
    ("search", "flowda_search", 60, 1, "search"),
    ("map", "flowda_map", 130, 1, "map"),
    ("createWatchJob", "flowda_watch_create", 30, 1, "watch"),
    ("listWatchJobs", "flowda_watch_list", 30, 1, "watch"),
    ("getWatchJob", "flowda_watch_get", 30, 1, "watch"),
    ("updateWatchJob", "flowda_watch_update", 30, 1, "watch"),
    ("deleteWatchJob", "flowda_watch_delete", 30, 1, "watch"),
    ("checkWatchJob", "flowda_watch_run_check", 70, 1, "watch"),
    ("pauseWatchJob", "flowda_watch_pause", 30, 1, "watch"),
    ("resumeWatchJob", "flowda_watch_resume", 30, 1, "watch"),
    ("listWatchChecks", "flowda_watch_list_checks", 30, 1, "watch"),
    ("getWatchCheck", "flowda_watch_get_check", 30, 1, "watch"),
]

TOOL_BY_OPERATION = {op: tool for op, tool, _, _, _ in OPERATIONS}
OPERATION_BY_TOOL = {tool: op for op, tool, _, _, _ in OPERATIONS}
BUDGET_BY_OPERATION = {op: budget for op, _, budget, _, _ in OPERATIONS}
CREDITS_BY_OPERATION = {op: credits for op, _, _, credits, _ in OPERATIONS}
GROUP_BY_OPERATION = {op: group for op, _, _, _, group in OPERATIONS}

# Billed operations whose estimate above is 0: flowda-mcp-service records no fixed
# estimate for them (its credits_estimate log field is 0, the template-run
# exception in operations.go), because the price is only known once the call has
# run; the charge is the response's credits_used. This is the MCP-side figure only:
# the /v1 gateway still counts its own list-price estimate against the daily quota
# and holds balance for the call as its configuration says.
BILLED_WITHOUT_ESTIMATE: frozenset[str] = frozenset({"executeScraper"})

# operation_id -> why the operation is in the snapshot but not a tool. The
# generator renders nothing for these, and validate_skills.py fails when skills/,
# docs/, evals/, README.md or llms.txt mention their routes outside an
# allow-unexposed-routes block (kept for a deliberate mention such as a migration note).
UNEXPOSED_OPERATIONS: dict[str, str] = {
    "getCreditBalance": "not exposed by the MCP gateway: no credit-balance tool has been designed",
    "replay": "not exposed by the MCP gateway: a replay reports the original call's success and "
    "credits, which needs its own result mapping",
    # The old template routes. They are still in the document for existing HTTP
    # callers, but the template tools now call the /v1/scrapers routes instead.
    "template": "old POST /v1/template route: flowda_template now calls POST /v1/scrapers/{scraper_id}",
    "listTemplates": "old GET /v1/templates route: flowda_templates_list now calls GET /v1/scrapers",
    "getTemplate": "old GET /v1/templates/{template_id} route: flowda_templates_get now calls "
    "GET /v1/scrapers/{scraper_id}",
}

# Routes that are gone from the published document, so neither table above can hold
# them: path -> what replaced it. validate_skills.py scans skills/, docs/, evals/,
# README.md and llms.txt for them exactly like the routes of UNEXPOSED_OPERATIONS
# (static prefix; a deliberate mention goes in an allow-unexposed-routes block), and
# fails when one is back in the snapshot.
RETIRED_ROUTES: dict[str, str] = {
    "/v1/scripts": "renamed to /v1/scrapers in flowda-web-openapi 1.4.0 (5ed1579); the old paths "
    "answer 404 and have no alias",
}

# operation_id -> {path parameter in the snapshot: argument name of the MCP tool}.
ARGUMENT_NAMES: dict[str, dict[str, str]] = {
    "getScraper": {"scraper_id": "template_id"},
    "executeScraper": {"scraper_id": "template"},
}

# operation_id -> name of the MCP argument that carries a free-form request body.
BODY_ARGUMENT: dict[str, str] = {
    "executeScraper": "params",
}

# operation_id -> the tool whose result holds the schema of that free-form body.
BODY_SCHEMA_FROM: dict[str, str] = {
    "executeScraper": "flowda_templates_get",
}

# operation_id -> keys its free-form body must not contain, because the body has
# no fixed fields the validator could check otherwise: the tool's own arguments
# and the HTTP path parameter (the id belongs outside the body, and the old
# template route nested {"template", "params"}), ``type``, which the /v1/scrapers
# routes reject, and the removed ``url`` and ``region`` inputs (400 unknown field;
# the old ``script_id`` name stays listed so an example copied from the
# /v1/scripts era is caught too).
FORBIDDEN_BODY_KEYS: dict[str, frozenset[str]] = {
    "executeScraper": frozenset(
        {"type", "template", "template_id", "scraper_id", "script_id", "params", "url", "region"}
    ),
}

# Template ids of the catalogue behind the old template routes. The /v1/scrapers
# catalogue has none of them, so the flowda_template example must not use one.
RETIRED_TEMPLATE_IDS: frozenset[str] = frozenset(
    {"amazon_product", "amazon_bestsellers", "walmart_search", "walmart_category"}
)

# Old /v1/scrapers ids -> the ids that replaced them (flowda-web-openapi 5d2c9fb,
# jdata-api-service d09cfa4). The old ids have no alias (an unknown id answers 404 /
# 11004), so the flowda_template example must not use one either; amazon_search and
# walmart_product were also ids of the old template catalogue. amazon_seller_feedback
# kept its id. validate_skills.py fails when an old id is back in the snapshot's
# /v1/scrapers operations, or a new one is missing from them.
RENAMED_TEMPLATE_IDS: dict[str, str] = {
    "amazon_product_detail": "amazon_product_details",
    "amazon_search": "amazon_product_search",
    "amazon_reviews": "amazon_product_reviews",
    "walmart_product": "walmart_product_details",
}


def argument_name(operation_id: str, parameter: str) -> str:
    """The MCP argument name of a path or query parameter."""
    return ARGUMENT_NAMES.get(operation_id, {}).get(parameter, parameter)

# Group order for the generated reference files.
GROUPS = ["extract", "search", "map", "template", "watch"]

# Human-readable one-liners used by the generator's file header.
GROUP_TITLES = {
    "extract": "extract — fetch one page",
    "search": "search — web, news, shopping and scholar indexes",
    "map": "map — enumerate a site's URLs",
    "template": "template — run a published template (the /v1/scrapers routes)",
    "watch": "watch — recurring monitor jobs",
}


def known_tools() -> set[str]:
    return set(OPERATION_BY_TOOL)


def tools_in_group(group: str) -> list[tuple[str, str]]:
    """Return ``(operation_id, tool_name)`` pairs for a generated group."""
    return [(op, tool) for op, tool, _, _, g in OPERATIONS if g == group]
