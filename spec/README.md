# `spec/` — the contract snapshot

`openapi.snapshot.json` is a copy of the OpenAPI document that the developer API
serves at <https://openapi.flowda.ai/v1/openapi.json>. The document itself is
generated from `flowda-web-openapi/internal/router/assets/developer-openapi.yaml`.

It is committed here because two scripts depend on it and neither should need the
network at review time:

- `scripts/gen_references.py` renders `skills/flowda/references/params/*.md` from it;
- `scripts/validate_skills.py` checks `scripts/tool_map.py` against it.

The snapshot is the **whole** published document, verbatim — nothing is cut out of
it. Operations the skill pack deliberately does not offer as tools stay in the file
and are listed, each with its reason, in `UNEXPOSED_OPERATIONS` in
`scripts/tool_map.py` (the same list the MCP gateway keeps as `unexposedOperations`).
The generator renders nothing for them, and the validator fails when a snapshot
operation is neither a tool nor listed there, and when the skills, `docs/`, `evals/`,
`README.md` or `llms.txt` mention the route of a listed operation — or a route in
`RETIRED_ROUTES`, one that left the document — outside an `allow-unexposed-routes`
block (see `docs/authoring.md`, section 6).

`SOURCE.json` records where the copy came from, when it was fetched, and its
SHA-256; every generated reference file embeds the first 16 hex characters of that
digest, so a diff of a generated file points at the document revision that caused
it. The digest is taken over the bytes on disk, so `.gitattributes` pins the
snapshot to LF line endings: a CRLF checkout (for example `core.autocrlf=true` on
Windows) would otherwise change the digest and fail the release gate.

## Refreshing

```powershell
python scripts/sync_contract.py            # fetch https://openapi.flowda.ai/v1/openapi.json
python scripts/sync_contract.py --check    # compare only; exit 1 when the live document moved
python scripts/gen_references.py           # regenerate the field tables
python scripts/validate_skills.py          # release gate
```

Do not edit either JSON file by hand. If the API changed, also check
`scripts/tool_map.py` (tool names, budgets, credit estimates, and
`UNEXPOSED_OPERATIONS` for any new operation that is not a tool) and any prose that
quotes a limit.
