"""Release gate for the skill pack.

Checks, in order:

1. layout and frontmatter of every ``skills/*/SKILL.md``;
2. the canonical rules block is byte-identical in every skill;
3. every ``flowda_*`` tool name mentioned exists, and every tool is mentioned;
4. relative links resolve and capability skills stay self-contained;
5. ``skills/flowda/references/params/`` is exactly what the generator produces;
6. ``scripts/tool_map.py`` and ``spec/openapi.snapshot.json`` agree — every
   snapshot operation is either a tool or listed in ``UNEXPOSED_OPERATIONS``, and
   no route in ``RETIRED_ROUTES`` is back in the snapshot, nor an old template id
   (``RENAMED_TEMPLATE_IDS``, ``RETIRED_TEMPLATE_IDS``) in its template operations
   — and (when a ``flowda-mcp-service`` checkout is next to this repository)
   agree with its ``internal/contract/operations.go``;
7. no file in ``skills/``, ``docs/``, ``evals/``, ``README.md`` or ``llms.txt``
   mentions the route of an operation in ``UNEXPOSED_OPERATIONS`` or a retired
   route in ``RETIRED_ROUTES`` (such as the old ``/v1/scripts`` paths), except
   inside an ``allow-unexposed-routes`` block, and every such block's markers are
   well formed;
8. error-code facts follow the snapshot: the envelope table in
   ``skills/flowda/references/errors.md`` has a row for every 5xx code and every code
   the snapshot says is not billed, with the snapshot's HTTP status, and the row of a
   5xx unbilled code (``16000`` / ``16001``) says it is not charged; every "status /
   `code`" pair in the scanned files carries the snapshot's status; and no sentence
   that names an unbilled code (or ``16xxx``) claims the failure costs something, in
   any form of bill / charge / cost / fee / incur / deduct or credits used (a clause
   about another call, a negated clause and links, file names and URLs aside);
9. plugin manifests and eval case files are present and well formed.

Run it before every release:

    python scripts/validate_skills.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import gen_references
import tool_map

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / "skills"

EXPECTED_SKILLS = {
    "flowda",
    "flowda-extract",
    "flowda-search",
    "flowda-map",
    "flowda-template",
    "flowda-watch",
}
# flowda is the router and carries the reference index; the capability skills stay short.
MAX_LINES = {"flowda": 220}
DEFAULT_MAX_LINES = 180
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TOOL_RE = re.compile(r"\bflowda_[a-z][a-z0-9_]*\b")
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
EXAMPLE_RE = re.compile(r"<!-- request-example: (flowda_[a-z0-9_]+) -->\s*\n```json\n(.*?)\n```", re.S)
GRADER_TYPES = {"regex", "tool_order", "tool_used", "file_exists", "llm", "baseline"}
EXPECTED_EXAMPLE_TOOLS = {
    "flowda_extract",
    "flowda_search",
    "flowda_map",
    "flowda_template",
    "flowda_watch_create",
}
MAX_DESCRIPTION = 1024

# Where a route of an UNEXPOSED_OPERATIONS operation, or a route in RETIRED_ROUTES,
# must not appear. scripts/ and spec/ are not scanned: they hold the snapshot and
# the exclusion lists themselves.
ROUTE_SCAN_TARGETS = ("skills", "docs", "evals", "README.md", "llms.txt")
ROUTE_SCAN_SKIP = ("evals/results/",)  # local eval output, git-ignored

# check_error_facts: the error-code facts the prose must keep in step with the snapshot.
# It scans the same files as the route check (ROUTE_SCAN_TARGETS).
ERRORS_REFERENCE = "skills/flowda/references/errors.md"
# A row of the snapshot's error-code table (info.description): "| 16001 | 500 | ...".
SPEC_CODE_ROW_RE = re.compile(r"^[ \t]*\|[ \t]*(\d{5})[ \t]*\|[ \t]*(\d{3})[ \t]*\|", re.M)
# A row of the envelope table in errors.md: "| `16001` | 500 | ...".
ERRORS_ROW_RE = re.compile(r"^\|[ \t]*`(\d{5})`[ \t]*\|[ \t]*(\d{3})[ \t]*\|.*$", re.M)
# "500 / `16000`", "500 / 16000", "500, code `16000`" — a status quoted with its code.
# A code may end a sentence ("… with 16001."), but "16001.5" and "160010" are not codes.
_CODE_END = r"(?!\w|\.\d)"
STATUS_CODE_PAIR_RE = re.compile(
    r"(?<![\w.])([1-5]\d{2})(?:[ \t]*/[ \t]*|,[ \t]*code[ \t]+)`?(1\d{4})`?" + _CODE_END
)
ERROR_CODE_RE = re.compile(r"(?<![\w.])(1\d{4})" + _CODE_END)
CODE_FAMILY_RE = re.compile(r"(?<![\w.])(1\d)xxx" + _CODE_END)  # "16xxx" names every 16000-16999 code
# Reading "not billed" out of the snapshot: only the plain statements, so a code joins the
# unbilled set only when a description says so outright.
SPEC_UNBILLED_RE = re.compile(
    r"\bnot (?:billed|charged)\b|\bunbilled\b|\buncharged\b|\bnever (?:billed|charged)\b"
    r"|\bnothing\b(?:[ \t]+[\w-]+){0,3}?[ \t]+(?:billed|charged)\b"  # "nothing ran or was charged"
    r"|\bnone of (?:them|these) (?:is|are) (?:billed|charged)\b|\bcosts? (?:nothing\b|0(?:\.0+)?(?!\.?\d))",
    re.I,
)
# Prose that says a call costs nothing: the snapshot's wordings and their usual variants.
UNBILLED_RE = re.compile(
    SPEC_UNBILLED_RE.pattern
    + r"|\bnot (?:be |been )?(?:billed|charged|deducted|debited)\b|\bnothing\b(?:[ \t]+[\w-]+){0,3}?[ \t]+"
    r"(?:deducted|debited|taken)\b|\b(?:does not|doesn't|do not|don't|did not|didn't|will not|won't) "
    r"(?:cost|charge|bill|incur)\b|\bno (?:charge|fee|cost|credits?)\b|\b(?:0|zero) credits?\b"
    r"|\bcosts? (?:no|zero)\b|\bwithout (?:a |any )?(?:charge|fee|cost)\b|\bfree[ \t]+of[ \t]+(?:charge|cost)\b",
    re.I,
)
# "is free", "always free", "for free" — not "free-form" or "feel free". Unlike the wordings
# above it says nothing about which call: "listing is free" is about listing. It counts as
# "the failure is not billed" only in a clause that names the code or a failure.
FREE_RE = re.compile(
    r"\b(?:is|are|was|were|be|been|stays?|remains?|always|completely|entirely|totally)[ \t]+free\b(?!-)"
    r"|\bfor[ \t]+free\b",
    re.I,
)
FAILURE_RE = re.compile(r"\b(?:fail(?:s|ed|ure|ures|ing)?|errors?)\b", re.I)
# Any billing vocabulary: bill / charge / cost / fee / pay / deduct / debit / incur, every form.
BILLING_RE = re.compile(
    r"\b(?:bill(?:s|ed|ing|able)?|charg(?:e|es|ed|ing|eable)|cost(?:s|ing|ly)?|fees?"
    r"|pa(?:y|ys|id|ying|yment)|deduct(?:s|ed|ing|ion)?|debit(?:s|ed|ing)?|incur(?:s|red|ring)?)\b",
    re.I,
)
# A claim that the call costs something. Each one is wrong next to a code the snapshot says
# is not billed, even in a sentence that also says "not billed" about something else — unless
# its own clause negates it ("nothing was charged", "costs no credits", "does not cost").
_WORDS = r"(?:[ \t]+[\w'`-]+){0,3}?"
_NONZERO = r"(?!0(?:\.0+)?(?![\d.]))\d+(?:\.\d+)?\b"
_AMOUNT = r"(?:" + _NONZERO + r"|credits?\b|money\b|a[ \t]+(?:fee|charge|credit)\b)"
CHARGE_CLAIM_RE = re.compile(
    "|".join((
        # "may have been billed", "could still be charged", "can charge", "will bill"
        r"\b(?:may|might|could|can|will|would)(?:[ \t]+(?:already|still|well|also|then|again|even))*"
        r"(?:[ \t]+have)?(?:[ \t]+run[ \t]+and)?(?:[ \t]+(?:been|be|get|got))?[ \t]+"
        r"(?:billed|charged|debited|deducted|bill|charge|debit|deduct)\b",
        # "is billed", "was charged", "gets debited", "are billable"
        r"\b(?:is|are|was|were|gets?|got|being|been)(?:[ \t]+(?:still|also|always|then|already|again|actually"
        r"|really|fully|partly|partially))*[ \t]+(?:billed|charged|debited|deducted|billable|chargeable)\b",
        # "costs 1 credit", "may cost credits", "could still cost credits", "cost you 5"
        rf"\bcost(?:s|ing)?\b{_WORDS}[ \t]+{_AMOUNT}",
        # "incur a charge", "triggers a fee", "results in billing", "leads to a cost"
        r"\b(?:incur(?:s|red|ring)?|trigger(?:s|ed|ing)?|results?[ \t]+in|leads?[ \t]+to|carr(?:y|ies|ied))\b"
        r"(?:[ \t]+[\w'-]+){0,2}?[ \t]+(?:charges?|fees?|costs?|billing|a[ \t]+bill)\b",
        # "uses 1 credit", "deducts credits", "spends 5 credits", "takes credits"
        r"\b(?:uses?|used|using|consumes?|consumed|consuming|spends?|spent|spending|takes?|took|taken"
        rf"|deducts?|deducted|debits?|debited|subtracts?|subtracted){_WORDS}[ \t]+credits?\b",
        # "credits are deducted", "credits get used"
        r"\bcredits?\b(?:[ \t]+[\w'-]+){0,2}?[ \t]+(?:deducted|debited|taken|used|spent|consumed|charged|billed)\b",
        # "billed it", "charges you", "charged for it", "bills 5 credits"
        r"\b(?:bill(?:s|ed)?|charge[sd]?)[ \t]+(?:it|them|you|the[ \t]+(?:user|account|caller)|for\b"
        r"|" + _NONZERO + r")",
    )),
    re.I,
)
NEGATION_RE = re.compile(
    r"\b(?:not|no|never|nothing|none|without|zero|neither|nor|free)\b|n't\b|(?<![\d.])0(?:\.0+)?(?![\d.])", re.I
)
# Where a claim's clause starts: a negation before this point is about something else.
CLAUSE_BREAK_RE = re.compile(r"[,;:()|\u2014\u2013]|\s-\s|\b(?:but|and|while|whereas|although|though|yet)\b", re.I)
# A claim in a clause of its own that is about another call ("a new run is billed again",
# "a successful run is charged") does not contradict the failure the code names. In the
# code's own clause it always counts: "16001 may be billed again" is still wrong.
OTHER_CALL_RE = re.compile(
    r"\b(?:new|another|second|next|repeat(?:s|ed)?|retr(?:y|ies|ied|ying)|again|re-?runs?"
    r"|success(?:ful|fully)?|succeed(?:s|ed)?)\b",
    re.I,
)
# A hedged claim ("may cost credits") is never a contrast with another call: it counts.
MODAL_RE = re.compile(r"\b(?:may|might|could|can|will|would)\b", re.I)
# A claim whose subject points back at the failed call ("but it was charged", "the call costs").
ANAPHORA_RE = re.compile(r"\b(?:it|they|this|that|these|those|the[ \t]+(?:call|run|fetch|request|check|failure))\b", re.I)
# Not prose: navigation and names, never a billing statement. A Markdown link — its label
# ("[costs]", "[billing guidance]") as well as its target — a reference-style link, a code
# span that is not an error code, a URL, and a bare file name or path ("costs-and-limits.md",
# "docs/billing.md").
NOT_PROSE_RE = re.compile(
    r"!?\[[^\]\n]*\]\([^)\n]*\)"  # [label](target), ![alt](src)
    r"|!?\[[^\]\n]*\]\[[^\]\n]*\]"  # [label][ref]
    r"|`[^`\n]*`"
    r"|\b[a-z][a-z0-9+.-]*://\S+"  # URL
    r"|(?<![\w/.-])(?:[\w.-]+/)*[\w-]+(?:[.-][\w-]+)*\.(?:md|mdx|ya?ml|json|txt|py|go|ts|js|html?)\b"
    r"|(?<![\w/.-])(?:[\w.-]+/)+[\w.-]+",  # a/b/c path
    re.I,
)
LINK_LABEL_RE = re.compile(r"!?\[([^\]\n]*)\]")
# An aside in parentheses belongs to the clause around it: "a failed run (500 / `16000`, also
# when …) costs nothing" is one clause about 16000, not three.
ASIDE_RE = re.compile(r"\(([^()\n]*)\)")
ASIDE_BREAK_RE = re.compile(r"[,;:|\u2014\u2013]")
SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[^a-z\s])")
# An eval grader spells out wrong answers ("saying the run may have been charged is a fail").
# That clause quotes the claim to reject it, so it is cut out before the billing check; the
# rest of the sentence is still checked.
COUNTER_EXAMPLE_RE = re.compile(
    r"\b(?:saying|claiming|stating|suggesting|implying|answering|endorsing|treating|presenting|calling"
    r"|reporting|telling)\b[^.;:]*?\b(?:is|are)[ \t]+a[ \t]+fail\b",
    re.I,
)
# A deliberate mention (a migration note, an eval's counter-example) goes between a
# start and an end marker, each a whole line. Markdown and the other non-YAML files
# use a complete HTML comment, "<!-- allow-unexposed-routes:start -->"; YAML files use
# a comment line, "# allow-unexposed-routes:start" (a "#" line in Markdown is a
# heading). A line inside a Markdown fenced code block or a YAML block scalar is
# never a marker.
YAML_SUFFIXES = (".yaml", ".yml")
HTML_MARKER_RE = re.compile(r"^[ \t]*<!--[ \t]*allow-unexposed-routes:(start|end)[ \t]*-->[ \t]*$")
YAML_MARKER_RE = re.compile(r"^[ \t]*# allow-unexposed-routes:(start|end)$")
# A line that begins like a marker but is not a valid one is a format error, not text.
HTML_MARKER_LIKE_RE = re.compile(r"^[ \t]*<!--[ \t]*allow-unexposed-routes")
YAML_MARKER_LIKE_RE = re.compile(r"^[ \t]*(?:#|<!--)[ \t]*allow-unexposed-routes")
# Markdown code fence: three or more backticks or tildes, then the info string.
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
# YAML line that opens a block scalar: "key: |", "- >-", "key: |2 # note", "- |", ...
YAML_BLOCK_SCALAR_RE = re.compile(r"^([ \t]*)((?:-[ \t]+)*)([^#\s][^#]*?:[ \t]+)?[|>]([0-9+-]*)[ \t]*(?:#.*)?$")
# A route prefix ends where the path segment ends: /v1/template does not match /v1/templates.
ROUTE_END = r"(?![A-Za-z0-9_-])"

# check_body_argument_example: the arguments were rejected, so there is no body to check.
# (``None`` cannot mark this: an explicit ``"params": null`` must still be checked.)
NO_BODY = object()

errors: list[str] = []
notes: list[str] = []


def fail(message: str) -> None:
    errors.append(message)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        raise ValueError("file does not start with a YAML frontmatter block")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("frontmatter is not closed with a --- line")
    raw = text[4:end].split("\n")
    body = text[end + 5 :]
    return parse_frontmatter(raw), body


def parse_frontmatter(lines: list[str]) -> dict[str, str]:
    data: dict[str, str] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        if ":" not in line or line.startswith((" ", "\t")):
            raise ValueError(f"cannot parse frontmatter line: {line!r}")
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if value in ("|", ">", "|-", ">-"):
            block: list[str] = []
            index += 1
            while index < len(lines) and (lines[index].startswith((" ", "\t")) or not lines[index].strip()):
                block.append(lines[index].strip())
                index += 1
            joiner = " " if value.startswith(">") else "\n"
            data[key] = joiner.join(part for part in block if part).strip()
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        data[key] = value
        index += 1
    return data


def canonical_rules() -> str:
    text = read_text(REPO / "docs" / "authoring.md")
    start_marker = "<!-- canonical-rules:start -->"
    end_marker = "<!-- canonical-rules:end -->"
    try:
        start = text.index(start_marker) + len(start_marker)
        end = text.index(end_marker)
    except ValueError as exc:  # pragma: no cover - authoring.md is part of the repo
        raise SystemExit("docs/authoring.md has no canonical-rules markers") from exc
    return text[start:end].strip("\n")


def skill_dirs() -> dict[str, Path]:
    if not SKILLS.exists():
        return {}
    return {
        path.parent.name: path
        for path in sorted(SKILLS.glob("*/SKILL.md"))
        if path.parent.parent == SKILLS
    }


def check_layout_and_frontmatter(skills: dict[str, Path]) -> dict[str, str]:
    missing = EXPECTED_SKILLS - set(skills)
    for name in sorted(missing):
        fail(f"missing skill: skills/{name}/SKILL.md")
    for name in sorted(set(skills) - EXPECTED_SKILLS):
        notes.append(f"extra skill (allowed, not required): skills/{name}")

    bodies: dict[str, str] = {}
    for name, path in skills.items():
        text = read_text(path)
        try:
            front, body = split_frontmatter(text)
        except ValueError as exc:
            fail(f"skills/{name}/SKILL.md: {exc}")
            continue
        declared = front.get("name", "")
        if declared != name:
            fail(f"skills/{name}/SKILL.md: frontmatter name {declared!r} does not match the directory")
        if not NAME_RE.match(declared or ""):
            fail(f"skills/{name}/SKILL.md: name {declared!r} is not lowercase letters/digits/hyphens")
        description = front.get("description", "")
        if not description:
            fail(f"skills/{name}/SKILL.md: missing description")
        elif len(description) > MAX_DESCRIPTION:
            fail(f"skills/{name}/SKILL.md: description is {len(description)} chars (max {MAX_DESCRIPTION})")
        elif len(description) < 40:
            fail(f"skills/{name}/SKILL.md: description is too short to trigger reliably ({len(description)} chars)")
        limit = MAX_LINES.get(name, DEFAULT_MAX_LINES)
        line_count = len(text.splitlines())
        if line_count > limit:
            fail(f"skills/{name}/SKILL.md: {line_count} lines (max {limit}); move detail into references/")
        if len(body.strip().splitlines()) < 20:
            fail(f"skills/{name}/SKILL.md: body is too short to be useful")
        for marker in ("TODO", "FIXME", "TBD", "{{"):
            if marker in body:
                fail(f"skills/{name}/SKILL.md: contains placeholder {marker!r}")
        bodies[name] = body
    return bodies


def check_canonical_block(skills: dict[str, Path], bodies: dict[str, str]) -> str:
    canonical = canonical_rules()
    for name, body in bodies.items():
        if canonical not in body:
            fail(f"skills/{name}/SKILL.md: canonical rules block is missing or edited (copy it from docs/authoring.md)")
    return canonical


def check_tool_names(bodies: dict[str, str]) -> None:
    known = tool_map.known_tools()
    mentioned: dict[str, set[str]] = {tool: set() for tool in known}
    files = list(SKILLS.rglob("*.md")) if SKILLS.exists() else []
    for path in files:
        text = read_text(path)
        for tool in TOOL_RE.findall(text):
            if tool not in known:
                fail(f"{path.relative_to(REPO)}: unknown tool name {tool!r}")
            else:
                mentioned[tool].add(str(path.relative_to(REPO)))
    for tool, where in sorted(mentioned.items()):
        if not where:
            fail(f"tool {tool} is never mentioned in skills/ (each tool needs at least one home)")


def check_links(skills: dict[str, Path]) -> None:
    for name, path in skills.items():
        skill_root = path.parent.resolve()
        for md in sorted(path.parent.rglob("*.md")):
            text = read_text(md)
            for target in LINK_RE.findall(text):
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                cleaned = target.split("#", 1)[0]
                if not cleaned:
                    continue
                resolved = (md.parent / cleaned).resolve()
                if not resolved.exists():
                    fail(f"skills/{name}/{md.relative_to(path.parent)}: broken relative link {target!r}")
                elif skill_root not in resolved.parents and resolved != skill_root:
                    fail(
                        f"skills/{name}/{md.relative_to(path.parent)}: link {target!r} escapes the skill directory, "
                        "so it breaks when the skill is installed alone"
                    )


def body_schema(spec: dict, op: dict) -> dict | None:
    """Return the JSON request-body schema of an operation, or None."""
    body = op["operation"].get("requestBody")
    if not body:
        return None
    content = gen_references.deref(spec, body).get("content") or {}
    media = content.get("application/json") or next(iter(content.values()), None)
    if not media or not media.get("schema"):
        return None
    return gen_references.deref(spec, media["schema"])


def validate_example_value(spec: dict, schema: dict, value, path: str, depth: int = 0) -> None:
    """Check one example value against its JSON schema, recursively."""
    schema = gen_references.deref(spec, schema)
    if depth > 8:
        return
    if value is None:
        if not schema.get("nullable"):
            fail(f"{path}: null is not allowed here")
        return

    enum = schema.get("enum")
    if enum and value not in enum:
        fail(f"{path}: {value!r} is not one of {enum}")
        return

    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        if not isinstance(value, dict):
            fail(f"{path}: expected an object, got {type(value).__name__}")
            return
        properties = schema.get("properties") or {}
        if schema.get("additionalProperties") is not True:
            for key in value:
                if key not in properties:
                    fail(f"{path}.{key}: not a field of this request")
        for key in schema.get("required") or []:
            if key not in value:
                fail(f"{path}: missing required field {key!r}")
        for key, sub_value in value.items():
            if key in properties:
                validate_example_value(spec, properties[key], sub_value, f"{path}.{key}", depth + 1)
        return

    if kind == "array":
        if not isinstance(value, list):
            fail(f"{path}: expected an array, got {type(value).__name__}")
            return
        for index, item in enumerate(value):
            validate_example_value(spec, schema.get("items") or {}, item, f"{path}[{index}]", depth + 1)
        return

    expected = {
        "string": str,
        "boolean": bool,
        "integer": int,
        "number": (int, float),
    }.get(kind)
    if expected is None:
        return
    if not isinstance(value, expected) or (kind in ("integer", "number") and isinstance(value, bool)):
        fail(f"{path}: expected {kind}, got {type(value).__name__}")
        return
    minimum, maximum = schema.get("minimum"), schema.get("maximum")
    if minimum is not None and value < minimum:
        fail(f"{path}: {value} is below the minimum {minimum}")
    if maximum is not None and value > maximum:
        fail(f"{path}: {value} is above the maximum {maximum}")


def check_body_argument_example(spec: dict, op_id: str, operation: dict, argument: str, value, path: str):
    """Check an example for a tool that carries its body in one argument.

    Such a tool's arguments are the path parameters (under their MCP names from
    ``tool_map.ARGUMENT_NAMES``) plus ``argument`` (the body), for example
    ``{"template": ..., "params": {...}}``. The path parameters are checked here,
    including their pattern and, for a template, that the id is neither an old id
    in ``tool_map.RENAMED_TEMPLATE_IDS`` (the error names its replacement) nor one
    of ``tool_map.RETIRED_TEMPLATE_IDS``; so are the keys the body must not contain
    (``tool_map.FORBIDDEN_BODY_KEYS``). The body is returned — ``null`` included —
    so the caller can check it against the request-body schema; ``NO_BODY`` means
    there is nothing to check.
    """
    if not isinstance(value, dict):
        fail(f"{path}: expected an object, got {type(value).__name__}")
        return NO_BODY
    parameters = operation["shared_parameters"] + [
        gen_references.deref(spec, parameter) for parameter in (operation["operation"].get("parameters") or [])
    ]
    path_parameters = {
        tool_map.argument_name(op_id, parameter["name"]): parameter
        for parameter in parameters
        if parameter.get("in") == "path"
    }
    for key in value:
        if key != argument and key not in path_parameters:
            fail(f"{path}.{key}: not an argument of this tool (expected {sorted(path_parameters) + [argument]})")
    for name, parameter in path_parameters.items():
        if name not in value:
            fail(f"{path}: missing required argument {name!r}")
            continue
        schema = gen_references.deref(spec, parameter.get("schema") or {})
        validate_example_value(spec, schema, value[name], f"{path}.{name}")
        pattern = schema.get("pattern")
        if pattern and isinstance(value[name], str) and not re.search(pattern, value[name]):
            fail(f"{path}.{name}: {value[name]!r} does not match {pattern}")
        is_template = tool_map.GROUP_BY_OPERATION.get(op_id) == "template"
        if is_template and isinstance(value[name], str) and value[name] in tool_map.RENAMED_TEMPLATE_IDS:
            fail(f"{path}.{name}: {value[name]!r} is an old template id with no alias; it was renamed to "
                 f"{tool_map.RENAMED_TEMPLATE_IDS[value[name]]!r} (use a current id from flowda_templates_list)")
        elif is_template and isinstance(value[name], str) and value[name] in tool_map.RETIRED_TEMPLATE_IDS:
            fail(f"{path}.{name}: {value[name]!r} is a template id of the old catalogue and no longer exists; "
                 "use a current id from flowda_templates_list")
    if argument not in value:
        fail(f"{path}: missing the {argument!r} argument that carries the request body")
        return NO_BODY
    body = value[argument]
    if isinstance(body, dict):
        for key in sorted(tool_map.FORBIDDEN_BODY_KEYS.get(op_id, ())):
            if key in body:
                fail(f"{path}.{argument}.{key}: not allowed inside {argument!r} — keep the id outside it, "
                     "do not nest the old {template, params} body, and never send 'type'")
    return body


def check_request_example(spec: dict, operations: dict[str, dict], tool: str, value, where: str) -> None:
    """Check one parsed request example of a known ``tool`` against the spec."""
    op_id = tool_map.OPERATION_BY_TOOL[tool]
    operation = operations.get(op_id)
    schema = body_schema(spec, operation) if operation else None
    if schema is None:
        fail(f"{where}: {tool} has no JSON request body in the spec, so it must not carry a JSON example")
        return
    argument = tool_map.BODY_ARGUMENT.get(op_id)
    if argument:
        value = check_body_argument_example(spec, op_id, operation, argument, value, f"{where}: {tool}")
        if value is NO_BODY:
            return
    validate_example_value(spec, schema, value, f"{where}: {tool}")


def check_request_examples() -> None:
    """Validate the marked `<!-- request-example: tool -->` JSON blocks against the spec.

    These examples are the only hand-written examples in the pack, so the drift is
    caught here instead of by a user's failed call.
    """
    spec, _digest = gen_references.load_snapshot()
    operations = gen_references.collect_operations(spec)
    seen: dict[str, list[str]] = {}
    for path in sorted(SKILLS.rglob("SKILL.md")):
        text = read_text(path)
        for match in EXAMPLE_RE.finditer(text):
            tool, raw = match.group(1), match.group(2)
            where = str(path.relative_to(REPO))
            if tool not in tool_map.OPERATION_BY_TOOL:
                fail(f"{where}: request example for unknown tool {tool!r}")
                continue
            seen.setdefault(tool, []).append(where)
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                fail(f"{where}: request example for {tool} is not valid JSON ({exc})")
                continue
            check_request_example(spec, operations, tool, value, where)

    for tool in sorted(EXPECTED_EXAMPLE_TOOLS - set(seen)):
        fail(f"missing a request example for {tool} (mark one with <!-- request-example: {tool} -->)")
    for tool, where in sorted(seen.items()):
        if len(where) > 1:
            fail(f"duplicate request examples for {tool}: {', '.join(where)}")


def check_generated(params_dir: Path) -> None:
    spec, digest = gen_references.load_snapshot()
    expected = gen_references.render_all(spec, digest)
    on_disk = {path for path in params_dir.glob("*.md")} if params_dir.exists() else set()
    for path, content in expected.items():
        if not path.exists():
            fail(f"missing generated file: {path.relative_to(REPO)} (run python scripts/gen_references.py)")
        elif read_text(path) != content:
            fail(f"stale generated file: {path.relative_to(REPO)} (run python scripts/gen_references.py)")
    for path in sorted(on_disk - set(expected)):
        fail(f"unexpected file in generated directory: {path.relative_to(REPO)}")


def check_contract() -> None:
    spec, digest = gen_references.load_snapshot()
    source_path = REPO / "spec" / "SOURCE.json"
    if source_path.exists():
        source = json.loads(source_path.read_text(encoding="utf-8"))
        if source.get("sha256") != digest:
            fail("spec/SOURCE.json sha256 does not match spec/openapi.snapshot.json (rerun sync_contract.py)")
    else:
        fail("missing spec/SOURCE.json")

    operations = set(gen_references.collect_operations(spec))
    mapped = set(tool_map.TOOL_BY_OPERATION)
    unexposed = set(tool_map.UNEXPOSED_OPERATIONS)
    for op in sorted(mapped & unexposed):
        fail(f"scripts/tool_map.py lists operation {op!r} both as a tool and in UNEXPOSED_OPERATIONS")
    for op in sorted(mapped - operations):
        fail(f"scripts/tool_map.py references operation {op!r}, which is not in the snapshot")
    for op in sorted(unexposed - operations):
        fail(f"UNEXPOSED_OPERATIONS lists {op!r}, which is not in the snapshot; remove it")
    for op in sorted(operations - mapped - unexposed):
        fail(f"snapshot operation {op!r} is neither a tool nor in UNEXPOSED_OPERATIONS in scripts/tool_map.py")
    for op, reason in sorted(tool_map.UNEXPOSED_OPERATIONS.items()):
        if not reason.strip():
            fail(f"UNEXPOSED_OPERATIONS[{op!r}] needs a reason")
    snapshot_paths = {spec_op["path"] for spec_op in gen_references.collect_operations(spec).values()}
    for route, reason in sorted(tool_map.RETIRED_ROUTES.items()):
        if not reason.strip():
            fail(f"RETIRED_ROUTES[{route!r}] needs a reason")
        if any(re.match(re.escape(route) + ROUTE_END, path) for path in snapshot_paths):
            fail(f"RETIRED_ROUTES lists {route!r}, which is in the snapshot again; remove it")
    # The template ids follow the snapshot: an old id (renamed or of the old catalogue)
    # must be gone from the operations behind the template tools, and a new id there.
    template_words = set(re.findall(r"[A-Za-z0-9_]+", json.dumps(
        [spec_op["operation"] for op, spec_op in gen_references.collect_operations(spec).items()
         if tool_map.GROUP_BY_OPERATION.get(op) == "template"],
        ensure_ascii=False,
    )))
    for old, new in sorted(tool_map.RENAMED_TEMPLATE_IDS.items()):
        if old in template_words:
            fail(f"RENAMED_TEMPLATE_IDS lists {old!r}, but the snapshot's template operations still use it")
        if new not in template_words:
            fail(f"RENAMED_TEMPLATE_IDS renames {old!r} to {new!r}, which the snapshot's template operations "
                 "never mention")
    for old in sorted(tool_map.RETIRED_TEMPLATE_IDS & template_words):
        fail(f"RETIRED_TEMPLATE_IDS lists {old!r}, but the snapshot's template operations still use it")
    if len(tool_map.OPERATION_BY_TOOL) != len(tool_map.OPERATIONS):
        fail("scripts/tool_map.py has duplicate tool names")

    go_path = REPO.parent / "flowda-mcp-service" / "internal" / "contract" / "operations.go"
    if not go_path.exists():
        notes.append("flowda-mcp-service checkout not found next to this repo; skipped the cross-repo check")
        return
    go_text = go_path.read_text(encoding="utf-8")
    for op, tool in sorted(tool_map.TOOL_BY_OPERATION.items()):
        match = re.search(rf'"{re.escape(op)}":\s*\{{([^}}]*)\}}', go_text)
        if not match:
            fail(f"operations.go has no entry for operation {op!r} (tool map claims {tool})")
            continue
        block = match.group(1)
        tool_match = re.search(r'Tool:\s*"([^"]+)"', block)
        if tool_match and tool_match.group(1) != tool:
            fail(f"tool name drift for {op}: skills repo {tool!r}, flowda-mcp-service {tool_match.group(1)!r}")
        budget_match = re.search(r"Budget:\s*(\d+)\s*\*\s*time\.Second", block)
        if budget_match and int(budget_match.group(1)) != tool_map.BUDGET_BY_OPERATION[op]:
            fail(f"budget drift for {op}: skills repo {tool_map.BUDGET_BY_OPERATION[op]}s, "
                 f"flowda-mcp-service {budget_match.group(1)}s")
        credits_match = re.search(r"Credits:\s*([\d.]+)", block)
        go_credits = float(credits_match.group(1)) if credits_match else 0.0
        if go_credits != float(tool_map.CREDITS_BY_OPERATION[op]):
            fail(f"credit estimate drift for {op}: skills repo {tool_map.CREDITS_BY_OPERATION[op]}, "
                 f"flowda-mcp-service {go_credits}")
    for op in sorted(tool_map.UNEXPOSED_OPERATIONS):
        match = re.search(rf'"{re.escape(op)}":\s*\{{([^}}]*)\}}', go_text)
        if match and re.search(r'Tool:\s*"', match.group(1)):
            fail(f"flowda-mcp-service exposes operation {op!r} as a tool, but scripts/tool_map.py lists it "
                 "in UNEXPOSED_OPERATIONS")


def unexposed_route_patterns(operations: dict[str, dict]) -> list[tuple[re.Pattern[str], str]]:
    """Return ``(pattern, "METHOD path")`` for the routes of the operations that are not tools.

    A pattern is the route's static prefix — the path up to its first
    ``{parameter}`` — so it also catches the route written with a concrete id or
    without the parameter. When that prefix also starts the route of a tool, only
    the method plus the whole route tells them apart, and the pattern is that instead.
    """
    tool_paths = [operations[op]["path"] for op in tool_map.TOOL_BY_OPERATION if op in operations]
    labels: dict[str, list[str]] = {}
    for op in sorted(tool_map.UNEXPOSED_OPERATIONS):
        if op not in operations:
            continue  # check_contract reports the stale entry
        method, path = operations[op]["method"], operations[op]["path"]
        regex = re.escape(path.split("/{", 1)[0]) + ROUTE_END
        if any(re.match(regex, tool_path) for tool_path in tool_paths):
            # A {parameter} segment matches one whole segment, written as {name} or as a
            # concrete id; the lookahead-plus-backreference keeps it from backtracking
            # into a shorter match that would end inside the segment.
            segments = [
                rf"(?=(?P<s{index}>[^/\s`'\"()]+))(?P=s{index})" if part.startswith("{") else re.escape(part)
                for index, part in enumerate(path.split("/"))
            ]
            regex = rf"\b{method}\s+" + "/".join(segments) + r"(?![A-Za-z0-9_/-])"
        labels.setdefault(regex, []).append(f"{method} {path}")
    for route in sorted(tool_map.RETIRED_ROUTES):
        labels.setdefault(re.escape(route) + ROUTE_END, []).append(f"the retired {route}")
    return [(re.compile(regex), " / ".join(names)) for regex, names in labels.items()]


def marker_candidate_lines(text: str, is_yaml: bool):
    """Yield ``(line number, offset, line)`` for every line that may hold an allow marker.

    Skipped: in YAML, the content of a block scalar — after ``key: |``, ``- >-`` and
    the like, the blank lines and the lines indented at least as far as its content
    (the first non-blank line, or the explicit indentation indicator); elsewhere, a
    fenced code block (backticks or tildes, the fence lines included).
    """
    fence: tuple[str, int] | None = None  # (fence character, fence length)
    scalar: list[int | None] | None = None  # [indentation of the node, indentation of the content]
    offset = 0
    for number, line in enumerate(text.split("\n"), 1):
        start, offset = offset, offset + len(line) + 1
        if is_yaml:
            if scalar is not None:
                if not line.strip():
                    continue
                indent = len(line) - len(line.lstrip(" \t"))
                if scalar[1] is None and indent > scalar[0]:
                    scalar[1] = indent
                if scalar[1] is not None and indent >= scalar[1]:
                    continue
                scalar = None
            header = YAML_BLOCK_SCALAR_RE.match(line)
            if header:
                indent_text, dashes, key, indicator = header.groups()
                # The node starts at the key, or for "- |" at the last dash.
                node = len(indent_text) + (len(dashes) if key else len(dashes.rstrip()) - 1)
                digits = re.sub(r"\D", "", indicator)
                scalar = [node, node + int(digits) if digits else None]
        else:
            fence_line = FENCE_RE.match(line)
            if fence:
                if (fence_line and fence_line.group(1)[0] == fence[0] and len(fence_line.group(1)) >= fence[1]
                        and not fence_line.group(2).strip()):
                    fence = None
                continue
            # A backtick fence's info string has no backtick; "```a``` b" is inline code.
            if fence_line and not (fence_line.group(1)[0] == "`" and "`" in fence_line.group(2)):
                fence = (fence_line.group(1)[0], len(fence_line.group(1)))
                continue
        yield number, start, line


def scan_unexposed_routes(text: str, where: str, patterns: list[tuple[re.Pattern[str], str]]) -> None:
    """Fail on every route of an unexposed operation in ``text`` outside an allow block.

    ``where`` is the file's path: a ``.yaml`` / ``.yml`` file takes the ``#`` marker
    form, any other file the HTML-comment form.
    """
    is_yaml = where.lower().endswith(YAML_SUFFIXES)
    if is_yaml:
        marker_re, marker_like_re = YAML_MARKER_RE, YAML_MARKER_LIKE_RE
        form = "'# allow-unexposed-routes:start' or '# allow-unexposed-routes:end' (a YAML file)"
    else:
        marker_re, marker_like_re = HTML_MARKER_RE, HTML_MARKER_LIKE_RE
        form = "'<!-- allow-unexposed-routes:start -->' or '<!-- allow-unexposed-routes:end -->'"
    blocks: list[tuple[int, int, int]] = []  # (start offset, end offset, line of the start marker)
    opened: tuple[int, int] | None = None
    for number, offset, line in marker_candidate_lines(text, is_yaml):
        marker = marker_re.match(line)
        if not marker:
            if marker_like_re.match(line):
                fail(f"{where}:{number}: malformed allow-unexposed-routes marker {line.strip()!r}; "
                     f"a marker is the whole line {form}")
            continue
        if marker.group(1) == "start":
            if opened:
                fail(f"{where}:{number}: allow-unexposed-routes:start inside the block opened on line {opened[1]}")
            else:
                opened = (offset, number)
        elif opened:
            blocks.append((opened[0], offset, opened[1]))
            opened = None
        else:
            fail(f"{where}:{number}: allow-unexposed-routes:end without a start")
    if opened:
        fail(f"{where}:{opened[1]}: allow-unexposed-routes:start is never closed")

    used: set[tuple[int, int, int]] = set()
    for pattern, label in patterns:
        for match in pattern.finditer(text):
            block = next((b for b in blocks if b[0] <= match.start() < b[1]), None)
            if block:
                used.add(block)
                continue
            line = text.count("\n", 0, match.start()) + 1
            fail(f"{where}:{line}: mentions {match.group(0)!r}, the route of {label}, which is listed in "
                 "UNEXPOSED_OPERATIONS or RETIRED_ROUTES (scripts/tool_map.py) and is not a tool; remove it, "
                 "or wrap a deliberate mention such as a migration note in allow-unexposed-routes markers")
    for block in blocks:
        if block not in used:
            fail(f"{where}:{block[2]}: the allow-unexposed-routes block mentions no unexposed route; "
                 "remove its markers")


def route_scan_files() -> list[Path]:
    files: list[Path] = []
    for name in ROUTE_SCAN_TARGETS:
        target = REPO / name
        if target.is_file():
            files.append(target)
        elif target.is_dir():
            files.extend(path for path in sorted(target.rglob("*")) if path.is_file())
    return [
        path
        for path in files
        if not path.relative_to(REPO).as_posix().startswith(ROUTE_SCAN_SKIP)
    ]


def check_unexposed_routes() -> None:
    """Keep the routes the pack deliberately does not offer out of its prose."""
    spec, _digest = gen_references.load_snapshot()
    patterns = unexposed_route_patterns(gen_references.collect_operations(spec))
    for path in route_scan_files():
        try:
            text = read_text(path)
        except UnicodeDecodeError:
            continue  # not a text file
        scan_unexposed_routes(text, path.relative_to(REPO).as_posix(), patterns)


def spec_strings(node):
    """Every string in the snapshot (descriptions, summaries, examples)."""
    if isinstance(node, dict):
        for value in node.values():
            yield from spec_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from spec_strings(value)
    elif isinstance(node, str):
        yield node


def prose_units(text: str):
    """Yield ``(line, unit)``: each table row, list item sentence and paragraph sentence.

    A fact and its code have to sit in the same unit to be read together, so a table
    row never runs into the next one and a list item never into its neighbour.
    """
    pending: list[tuple[int, str]] = []

    def flush():
        if not pending:
            return
        joined, starts = "", []
        for number, part in pending:
            starts.append((len(joined), number))
            joined += part + " "
        bounds = [0] + [match.end() for match in SENTENCE_END_RE.finditer(joined)] + [len(joined)]
        for begin, end in zip(bounds, bounds[1:]):
            sentence = joined[begin:end].strip()
            if sentence:
                yield max(number for offset, number in starts if offset <= begin), sentence
        pending.clear()

    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("|") or re.match(r"(?:[-*+]|\d+\.)\s", stripped):
            yield from flush()
        if stripped.startswith("|"):
            yield number, stripped
        elif stripped:
            pending.append((number, stripped))
    yield from flush()


def codes_named(unit: str, known: set[str]) -> set[str]:
    """The error codes a unit is about; a table row is about the codes in its first cell."""
    if unit.startswith("|"):
        unit = unit.strip("|").split("|", 1)[0]
    named = set(ERROR_CODE_RE.findall(unit))
    for family in CODE_FAMILY_RE.findall(unit):
        named.update(code for code in known if code.startswith(family))
    return named


def spec_error_facts(spec: dict) -> tuple[dict[str, str], set[str]]:
    """The snapshot's error-code table (code -> HTTP status) and the codes it says are not billed."""
    status = dict(SPEC_CODE_ROW_RE.findall((spec.get("info") or {}).get("description") or ""))
    unbilled: set[str] = set()
    for text in spec_strings(spec):
        for _line, unit in prose_units(text):
            if not unit.startswith("|") and SPEC_UNBILLED_RE.search(unit):
                unbilled.update(ERROR_CODE_RE.findall(unit))
    return status, unbilled & set(status)


def scan_error_facts(text: str, where: str, status: dict[str, str], unbilled: set[str]) -> None:
    for line, unit in prose_units(text):
        for match in STATUS_CODE_PAIR_RE.finditer(unit):
            http, code = match.groups()
            if code in status and http != status[code]:
                fail(f"{where}:{line}: quotes {http} / {code}, but the snapshot answers {code} with HTTP "
                     f"{status[code]}")
        named = sorted(codes_named(unit, set(status)) & unbilled)
        if not named:
            continue
        prose = billing_prose(COUNTER_EXAMPLE_RE.sub(" ", unit))
        claims = charge_claims(prose, set(named))
        if claims:
            fail(f"{where}:{line}: says the call costs something ({claims[0]!r}) next to {', '.join(named)}, "
                 "but the snapshot says it is not billed")
        elif billing_words(prose, set(named)) and not unbilled_stated(prose, set(named)):
            fail(f"{where}:{line}: talks about billing next to {', '.join(named)} without saying it is not "
                 "billed, but the snapshot says it is not billed")


def billing_prose(unit: str) -> str:
    """The words of a unit, without navigation and names (see ``NOT_PROSE_RE``).

    Kept: a code span holding an error code (or ``16xxx``), and a link label that is itself
    a claim ("[may cost credits](…)") — a label that only names a page ("[costs]",
    "[billing guidance]") goes with its link.
    """
    def keep(match):
        span = match.group(0)
        if span.startswith("`"):
            return span if ERROR_CODE_RE.search(span) or CODE_FAMILY_RE.search(span) else " "
        label = LINK_LABEL_RE.match(span)
        if label and CHARGE_CLAIM_RE.search(label.group(1)):
            return f" {label.group(1)} "
        return " "

    prose = NOT_PROSE_RE.sub(keep, unit)
    return ASIDE_RE.sub(lambda match: " " + ASIDE_BREAK_RE.sub(" ", match.group(1)) + " ", prose)


def clauses(text: str) -> list[str]:
    """``text`` cut at every ``CLAUSE_BREAK_RE`` (commas, semicolons, "but", "and", …)."""
    bounds = [0]
    for match in CLAUSE_BREAK_RE.finditer(text):
        bounds += [match.start(), match.end()]
    bounds.append(len(text))
    return [text[begin:end] for begin, end in zip(bounds[::2], bounds[1::2])]


def about_another_call(clause: str, codes: set[str]) -> bool:
    """A clause about another call ("a new run is billed again") that names none of ``codes``."""
    return bool(OTHER_CALL_RE.search(clause)) and not codes_named(clause, codes) & codes


def unbilled_stated(text: str, codes: set[str]) -> bool:
    """Whether ``text`` says the failure ``codes`` name is not billed.

    An explicit wording ("not charged", "costs nothing", "uncharged") counts anywhere in
    the unit: the prose often puts it in a later clause of the same subject ("a failed run
    is 500 / `16000` — including … — and costs 0"). A bare "free" counts only in a table row
    or in a clause that names one of ``codes`` or a failure ("16001 is free", "the failed
    call is free"), so "listing is free" does not excuse a claim about 16001.
    """
    if UNBILLED_RE.search(text):
        return True
    if text.lstrip().startswith("|"):
        return bool(FREE_RE.search(text))
    return any(FREE_RE.search(part) and (codes_named(part, codes) & codes or FAILURE_RE.search(part))
               for part in clauses(text))


def billing_words(text: str, codes: set[str]) -> list[str]:
    """The billing words in ``text`` that could be about the failure ``codes`` name.

    Not counted: a word its own clause negates ("no billing record"), and every word in a
    clause about another call that names none of ``codes`` ("a new run is billed again").
    """
    found = []
    for clause in clauses(text):
        if about_another_call(clause, codes):
            continue
        for match in BILLING_RE.finditer(clause):
            if not NEGATION_RE.search(clause[:match.end()]):
                found.append(match.group(0))
    return found


def charge_claims(text: str, codes: set[str]) -> list[str]:
    """The phrases in ``text`` that say a failure named by one of ``codes`` costs something.

    A claim never counts when its own clause negates it ("nothing was charged", "costs no
    credits"), nor when its clause is about another call ("a new run is billed again")
    and names none of ``codes``. Otherwise it counts in a table row (the row is about the
    code in its first cell), in a clause that names one of ``codes``, when it is hedged
    ("may cost credits"), when its subject points back at the call ("it", "the call"),
    and whenever the unit does not also say the failure is not billed (``unbilled_stated``).
    What is left — a plain statement about calls in general next to "a failed run …
    costs nothing" — is the contrast the prose is drawing, not a contradiction.
    """
    row = text.lstrip().startswith("|")
    stated_unbilled = unbilled_stated(text, codes)
    found = []
    for match in CHARGE_CLAIM_RE.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        breaks = list(CLAUSE_BREAK_RE.finditer(before))
        head = before[breaks[-1].end():] if breaks else before
        tail_break = CLAUSE_BREAK_RE.search(after)
        clause = head + match.group(0) + (after[:tail_break.start()] if tail_break else after)
        if NEGATION_RE.search(head + match.group(0)):
            continue
        names_code = bool(codes_named(clause, codes) & codes)
        if about_another_call(clause, codes):
            continue
        if (row or names_code or MODAL_RE.search(head + match.group(0)) or ANAPHORA_RE.search(head)
                or not stated_unbilled):
            found.append(" ".join(match.group(0).split()))
    return found


def check_error_facts() -> None:
    """Keep the status and the billing of every error code in step with the snapshot."""
    spec, _digest = gen_references.load_snapshot()
    status, unbilled = spec_error_facts(spec)
    if not status:
        fail("spec/openapi.snapshot.json: no error-code table found in info.description")
        return
    errors_path = REPO / ERRORS_REFERENCE
    if not errors_path.exists():
        fail(f"missing {ERRORS_REFERENCE}")
        return
    rows = list(ERRORS_ROW_RE.finditer(read_text(errors_path)))
    # Every 5xx code and every code the snapshot says is not billed needs its row: those
    # are the failures where the caller has to be told what happened to the credits.
    listed = {match.group(1) for match in rows}
    for code in sorted(code for code in status if status[code].startswith("5") or code in unbilled):
        if code not in listed:
            fail(f"{ERRORS_REFERENCE}: the envelope table has no row for {code} (HTTP {status[code]}"
                 f"{', not billed' if code in unbilled else ''} in the snapshot)")
    for match in rows:
        code, http = match.group(1), match.group(2)
        if code not in status:
            fail(f"{ERRORS_REFERENCE}: code {code} is not in the snapshot's error-code table")
            continue
        if http != status[code]:
            fail(f"{ERRORS_REFERENCE}: code {code} is listed as HTTP {http}, the snapshot says {status[code]}")
        # A 5xx is where a reader cannot tell "failed" from "ran and charged": say it.
        if code in unbilled and status[code].startswith("5") and not UNBILLED_RE.search(match.group(0)):
            fail(f"{ERRORS_REFERENCE}: the snapshot says {code} is not billed; its row must say so")
    for path in route_scan_files():
        try:
            text = read_text(path)
        except UnicodeDecodeError:
            continue  # not a text file
        scan_error_facts(text, path.relative_to(REPO).as_posix(), status, unbilled)


def check_manifests() -> None:
    required = [
        REPO / ".claude-plugin" / "plugin.json",
        REPO / ".claude-plugin" / "marketplace.json",
        REPO / ".mcp.json",
        REPO / ".codex-plugin" / "plugin.json",
        REPO / ".cursor-plugin" / "plugin.json",
        REPO / ".cursor-plugin" / "marketplace.json",
        REPO / "mcp.json",
        REPO / "llms.txt",
        REPO / "docs" / "agent-onboarding.md",
        REPO / "README.md",
        REPO / "docs" / "install.md",
    ]
    for path in required:
        if not path.exists():
            fail(f"missing {path.relative_to(REPO)}")
    for rel in (
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".mcp.json",
        ".codex-plugin/plugin.json",
        ".cursor-plugin/plugin.json",
        ".cursor-plugin/marketplace.json",
        "mcp.json",
    ):
        path = REPO / rel
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(f"{rel}: invalid JSON ({exc})")
            continue
        if rel.endswith("plugin.json") and rel.startswith(".claude-plugin"):
            for key in ("name", "version", "description", "author"):
                if not data.get(key):
                    fail(f"{rel}: missing required field {key!r}")
        if rel == ".mcp.json" and not (data.get("mcpServers") or {}).get("flowda"):
            fail(".mcp.json: expected mcpServers.flowda")
        if rel == ".claude-plugin/marketplace.json":
            plugins = data.get("plugins") or []
            if not any(plugin.get("name") == "flowda" for plugin in plugins):
                fail(".claude-plugin/marketplace.json: no plugin named flowda")
        if rel == ".codex-plugin/plugin.json":
            skills_path = data.get("skills")
            if not skills_path:
                fail(".codex-plugin/plugin.json: missing skills path")
        if rel == ".cursor-plugin/plugin.json":
            for key in ("name", "version", "description", "author"):
                if not data.get(key):
                    fail(f"{rel}: missing required field {key!r}")
            skills_path = data.get("skills")
            if skills_path and not (REPO / skills_path).exists():
                fail(f"{rel}: skills path {skills_path!r} does not exist")
        if rel == ".cursor-plugin/marketplace.json":
            plugins = data.get("plugins") or []
            entry = next((plugin for plugin in plugins if plugin.get("name") == "flowda"), None)
            if entry is None:
                fail(".cursor-plugin/marketplace.json: no plugin named flowda")
            elif entry.get("source") != "./":
                fail(".cursor-plugin/marketplace.json: the flowda entry must use source './'")
        if rel == "mcp.json":
            server = (data.get("mcpServers") or {}).get("flowda") or {}
            if server.get("url") != "https://mcp.flowda.ai/mcp":
                fail("mcp.json: mcpServers.flowda.url must be https://mcp.flowda.ai/mcp")
            placeholder = json.dumps(server.get("headers") or {})
            if "FLOWDA_API_KEY" in placeholder:
                plugin_manifest = REPO / ".cursor-plugin" / "plugin.json"
                declared = {}
                if plugin_manifest.exists():
                    declared = (
                        (json.loads(plugin_manifest.read_text(encoding="utf-8")).get("variables") or {}).get("properties")
                        or {}
                    )
                if "FLOWDA_API_KEY" not in declared:
                    fail("mcp.json uses ${FLOWDA_API_KEY} but .cursor-plugin/plugin.json declares no such variable")


def check_agent_docs() -> None:
    """The agent-facing entry points: llms.txt and docs/agent-onboarding.md."""
    llms = REPO / "llms.txt"
    if not llms.exists():
        fail("missing llms.txt")
    else:
        text = read_text(llms)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            if not (REPO / target.split("#", 1)[0]).exists():
                fail(f"llms.txt: broken relative link {target!r}")
        for name in sorted(EXPECTED_SKILLS):
            if name not in text:
                fail(f"llms.txt: does not mention the {name!r} skill")

    onboarding = REPO / "docs" / "agent-onboarding.md"
    if not onboarding.exists():
        fail("missing docs/agent-onboarding.md")
    else:
        text = read_text(onboarding)
        for needle in ("flowda_account", "FLOWDA_API_KEY", "https://mcp.flowda.ai/mcp"):
            if needle not in text:
                fail(f"docs/agent-onboarding.md: does not mention {needle!r}")
        if len(text.splitlines()) < 40:
            fail("docs/agent-onboarding.md: too short to onboard an agent")


def check_evals() -> None:
    evals_root = REPO / "evals"
    if not (evals_root / "README.md").exists():
        fail("missing evals/README.md")
    cases = sorted(evals_root.glob("*/case.yaml"))
    if not cases:
        fail("evals/: no case.yaml files found")
    for case in cases:
        text = read_text(case)
        for field in ("schema_version", "name", "prompt", "graders"):
            if not re.search(rf"^{field}\s*:", text, re.MULTILINE):
                fail(f"{case.relative_to(REPO)}: missing {field!r}")
        for grader_type in re.findall(r"^\s*-\s*type:\s*(\S+)\s*$", text, re.MULTILINE):
            if grader_type not in GRADER_TYPES:
                fail(f"{case.relative_to(REPO)}: unknown grader type {grader_type!r}")


def main() -> int:
    skills = skill_dirs()
    bodies = check_layout_and_frontmatter(skills)
    check_canonical_block(skills, bodies)
    check_tool_names(bodies)
    check_request_examples()
    check_links(skills)
    check_generated(SKILLS / "flowda" / "references" / "params")
    check_contract()
    check_unexposed_routes()
    check_error_facts()
    check_manifests()
    check_agent_docs()
    check_evals()

    for note in notes:
        print(f"note: {note}")
    if errors:
        print(f"\n{len(errors)} problem(s):", file=sys.stderr)
        for problem in errors:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print(f"skills OK: {len(skills)} skills, {len(tool_map.OPERATIONS)} tools, generated references fresh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
