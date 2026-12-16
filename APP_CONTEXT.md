# Acme Document Finder — technical context

Status: deployed and working on `REPLACE_CLI_PROFILE`, single code path, **synthetic data**.
App: https://docfinder-REPLACE_WORKSPACE_ID.cloud.databricksapps.com
Repo: `github.com/REPLACE_GH_ORG/docfinder-app` (public — the workspace cannot deploy Apps from a private repo)
Local: `~/projects/docfinder`

---

## 1. The requirement

Acme internal users need Google-like retrieval of internal documentation links through a chat
interface. Four constraints from the customer:

1. Source links live in a Delta table.
2. Key metadata is description, keywords and category.
3. Links are **dynamic** — they carry parameters that target a specific record's documentation.
4. Those parameter values come from **other source datasets**.

Acme were testing Genie for this. Genie answers questions *about data* by generating SQL; this is a
*retrieval* problem with *deterministic URL construction*, which is why Genie alone struggled.

**Vessel is only one parameter domain.** The design separates *finding the link* (never parameter-aware)
from *resolving its parameters* (entirely table-driven), so a new domain — port, employee, contract,
cost centre — is rows in three config tables, not new code. Proven here with `portCode`: a geographic
entity from a different source table, a different value shape (5-character UN/LOCODE), and no
bare-literal fallback. Adding it changed **zero lines** of function logic.

---

## 2. Current architecture

```
user message
   │
   ├─ AGG regex veto ─────────── aggregate phrasing ("how many", "which vessels") ──┐
   │                                                                                │
   ├─ find_links_v2(query_text, ctx_params)   ← ONE SQL call, ~1s                   │
   │     ├─ entity recognition   param_entities  (alias → value, ALL domains)       │
   │     ├─ bare literals        param_config    (per-parameter pattern + triggers) │
   │     ├─ strip matched aliases from the query                                    │
   │     ├─ term matching        link_terms      (IDF-weighted inverted index)      │
   │     ├─ dependent defaults   param_derived   (keyed on the parent's value)      │
   │     └─ URL build            transform(parameters, p -> p=resolved[p])          │
   │                                                                                │
   ├─ confidence ≥ 10 ────────────────────► answer directly (fast path)             │
   ├─ weak + last_links + param moved ────► build_links(...)  (follow-up carry)     │
   └─ otherwise ───────────────────────────────────────────────────────────────────►│
                                                                          Genie space
                                                     (data questions + unmatched phrasings;
                                                      holds history for escalated turns)
```

**Nothing on the fast path calls an LLM or an embedding model.** The app has no model-serving
resource at all. URLs are only ever built in SQL from `navigation_links`.

**No parameter name appears in any code** — not in the SQL functions, not in `finder.py`, not in the UI.
Each layer carries an opaque name→value map and asks the config tables what to do with it.

---

## 3. Data model

### `navigation_links` (57 rows) — the customer's shape
`link_id, url, description, parameters ARRAY<STRING>, url_template, keywords ARRAY<STRING>, category, title`

- `url` is the base; `parameters` lists the query-string keys; `url_template` is `url?key1&key2` (keys only).
- `link_id` and `title` were added: `link_id` as a stable key, `title` because deriving a title per query
  with `initcap` mangled acronyms ("Stcw Certificat").

### `link_terms` (931 rows) — inverted index, **parameter-agnostic**
`link_id, term, term_type, base_weight, doc_freq, n_words, weight`

| term_type | base weight | source |
|---|---|---|
| `alias` | 3.0 | **curated by hand** — the layer link owners maintain |
| `keyword` | 2.0 | `navigation_links.keywords` |
| `title` | 1.2 | leading clause, tokenised |
| `desc` | 0.35 | description body, tokenised |
| `category` | 0.5 | category |

`weight = base_weight * ln(1 + n_links / doc_freq)` — IDF computed once at build time.
Matching: single-word terms must equal a query token; multi-word terms match as a substring of the
space-padded normalised query. No n-gram generation needed.

This table **has no parameter concept at all** — which is why finding the right link was already
domain-agnostic before any of the generalisation work.

### The parameter layer (three tables, no code)

**`param_config`** — one row per parameter: how to recognise it, what it depends on.

| column | purpose |
|---|---|
| `trigger_words` | regex alternation; a bare literal is only believed near one of these words |
| `value_pattern` | regex a bare token must match to be accepted. **NULL = dictionary only** |
| `requires_trigger` | FALSE when the pattern is self-identifying (`VOY-2026-0018`) |
| `value_case` | canonical casing to restore after lowercased matching |
| `depends_on` | parent parameter, for derived defaults |
| `prompt_text` | what to ask the user when it is missing |

| param_name | trigger_words | value_pattern | depends_on |
|---|---|---|---|
| `vesselId` | `vessel\|ship\|imo\|mv\|vsl` | `^(v[0-9]{3,}\|[0-9]{2,})$` | — |
| `portCode` | `port\|terminal\|berth\|anchorage\|locode` | NULL (closed set) | — |
| `voyageId` | `voyage\|leg\|trip\|itinerary` | `^voy-[0-9]{4}-[0-9]{4}$` | `vesselId` |

**`param_entities`** (811 rows) — entity dictionary, `param_name, canonical_value, alias, alias_type,
label, precision_rank`. 120 vessels (`id\|imo\|name\|name_short`), 20 ports (`locode\|name\|alias`),
360 voyages. Longest alias wins **within each parameter**, so one join resolves every domain at once.
Aliases are stored pre-normalised the same way query text is.

**`param_derived`** (120 rows) — materialised defaults for dependent parameters:
`param_name, parent_param, parent_value, value, basis`. Currently "the latest voyage for vessel X".
This replaced a voyages-specific CTE inside the function, so resolution is now a pure join.

### Parameter source datasets
`vessels` (120), `voyages` (360), `ports` (20), `class_certificates`, `pms_assets`.

---

## 4. Functions (both pure SQL)

Source of truth: `sql/find_links_v2.sql`, `sql/build_links.sql`. Deploy with `deploy_fn.py`
(which re-grants — see the gotcha below).

**`find_links_v2(query_text, ctx_params STRING DEFAULT NULL)`** — the single entry point.
Pass the user's words **verbatim**; it does its own entity recognition for every domain. `ctx_params` is
a JSON object of parameters established earlier, e.g. `'{"vesselId":"V0006","portCode":"SGSIN"}'`.
Applies a relevance window (`strong >= greatest(3.0, 0.2 * best)`, max 3 rows).

Returns `confidence` — the sum of alias/keyword/title weights — which **doubles as the routing signal**;
`resolved_params` / `resolved_labels` as maps restricted to the parameters that link actually takes;
`missing_params`; `status` (`ready` or `needs_input: <prompt_text>`); and `note`, generated from the
resolution flags rather than written per parameter.

**`build_links(link_ids, query_text, ctx_params)`** — follow-up path. Re-points the previous turn's
links at whatever parameter the new message moved, so "what about vessel V0010" *and* "and at Houston"
both stay on the fast path.

Resolution order per parameter: **dictionary match > bare literal > carried context > derived default.**

Why a JSON string and not `MAP<STRING,STRING>`: Genie refuses to register a function with a MAP
argument (`certified answer argument type is not supported: map`). The map version worked perfectly
from SQL and the app, and broke only the Genie escalation path.

---

## 5. Routing

1. **`AGG` regex veto** — aggregate/analytical phrasing goes to Genie regardless of score, and skips
   the SQL call entirely.
2. Otherwise `find_links_v2`; top `confidence >= CONF_MIN` (10) → answer directly.
3. Weak score + `last_links` + **any** parameter resolving to a new value → `build_links` (carry-over).
4. Anything else → Genie.

**Why the veto exists:** across a 27-query sweep, link requests scored 12.0–27.9 (median 20.7) and data
questions 0–12.0. The single collision at 11.97 — "who is onboard vessel V0010" (link) vs "how many
vessels are in drydock" (data) — cannot be separated by score. The regex separates it.

---

## 6. Measured results (live, deployed)

| | Genie-native (previous) | Current |
|---|---|---|
| Link request | 14–24s | **1.5–2.8s** |
| Follow-up ("what about vessel V0010") | 6.8s, **failed** (Genie had no history of the turn) | **2.0s**, correct |
| Data question | 12–20s | 16.5s (unchanged — still Genie) |
| Routing | prompt-taught; 2 observed failures | 27/27 on a self-written sweep |
| Backend size | 461 lines, LLM + embeddings + VS | 181 lines, SQL only |

### Generalisation check (second domain, live)

| Query | Resolved | URL |
|---|---|---|
| port restrictions at Rotterdam | `portCode=NLRTM` | `/ports/restrictions?portCode=NLRTM` |
| who is the port agent in SGSIN | `portCode=SGSIN` | `/ports/agency?portCode=SGSIN` |
| port restrictions at Mina Al Ahmadi | `portCode=KWMAA` | multi-word alias |
| **port call checklist for Gulf Star at Singapore** | `vesselId=V0064` + `portCode=SGSIN` | **two domains, one sentence** |
| port call checklist for Rotterdam | `portCode` only | `needs_input: which vessel?` — url NULL |
| port call schedule | — | `needs_input: which port? give a name or UN/LOCODE` |
| voyage details for Gulf Star | `vesselId` + derived `voyageId` | note: "defaulted to … (latest voyage by departure date)" |
| follow-up "and at Houston" | `portCode` moved, `vesselId` carried | both parameters correct |

16/16 cases correct, including the false-positive guards ("berth information for vessel V0006" does not
turn `berth` into a port code). **No function logic changed between the vessel-only and two-domain
versions** — the diff was rows in `param_config` / `param_entities` plus five new links.

Latency decomposition that drove the redesign: Genie's NL→SQL orchestration was **85–90%** of every
turn (12–22s of 14–24s). The old function was 2.3s, of which the `ai_query` embedding alone was 2.0s —
slower than the Vector Search index it was substituting for (0.6s).

---

## 7. API

```
POST /api/chat
  { message, conversation_id?, context?, last_links? }
→ { answer, results[ { link_id, title, description, category, url, status, confidence,
                       note, parameters[ {name, value, label, source, verified, missing} ] } ],
                     // parameters is whatever the link needs - the client never names a domain
    data?{columns, rows},            // present only for escalated data questions
    context, last_links, conversation_id, mode: fast|genie|escalation-failed,
    routed: links|data, latency_s }
```

`context` and `last_links` are the app-managed conversation state. `conversation_id` is created lazily,
only when a turn escalates.

---

## 8. Environment

| Item | Value |
|---|---|
| Profile / catalog | `REPLACE_CLI_PROFILE` / `acme_catalog.docfinder` |
| SQL warehouse | `REPLACE_WAREHOUSE_ID` (Serverless Starter) |
| Genie space | `REPLACE_GENIE_SPACE_ID` "Acme Fleet, Voyage & Port Lookup" — registers `find_links_v2`, 6 example SQLs, 1 text instruction, tables `vessels` / `voyages` / `ports` |
| App SP | `REPLACE_APP_SERVICE_PRINCIPAL_ID` — EXECUTE on both functions, SELECT on the schema, CAN_USE warehouse, CAN_RUN on the space |
| App resources | `sql-warehouse` only |

Rebuild order after a change:

```
python3 setup_params.py      # ports, param_config, param_entities, param_derived, domain links
python3 build_index_v2.py    # link_terms (needs the links to exist)
python3 deploy_fn.py         # both SQL functions + re-grant
python3 update_genie.py      # Genie space config
python3 test_params.py       # 16-case check across both domains
```

`restructure.py` seeded the `title` column (one-off).

---

## 9. Considerations

**Governance — and why it gets harder per domain.** The app runs as its own service principal, so every
user sees every link. Production needs on-behalf-of auth so link visibility and parameter lookups
respect each user's permissions. `navigation_links.audience` exists but is unused — it could become an
index filter or a UC row filter.

This is a *nice-to-have* for vessels and ports and **blocking** for any person-shaped domain. If
`employeeId` is added, `param_entities` becomes a staff directory that anyone can enumerate by typing
prefixes, independent of whether they can open the resulting link. Such a domain needs:
a UC row filter on `param_entities` keyed on `current_user()`; OBO auth so the resolution query runs as
the user; and a third status beyond `ready` / `needs_input` — "exists but not visible to you" — because
today an unresolvable parameter silently escalates to Genie instead of saying no.
**Recommendation: prove the pattern on non-personal domains first, then do the access-control work
once, before the first PII domain lands.**

**Index freshness.** `link_terms`, `param_entities` and `param_derived` are built by scripts, not a job.
They go stale the moment links, vessels, ports or voyages change. `param_derived` is the most
time-sensitive — "latest voyage" is wrong the day after a departure. This is the first thing to
productionise.

**Parameter-domain cost.** Each domain adds rows, not latency: recognition is one join against
`param_entities` regardless of how many domains exist. The real limit is **alias collisions** between
domains — a port called "Houston" and a vessel called "Houston Spirit" would both match "houston". The
longest-alias-wins rule is per-parameter, so both would resolve and the link's own `parameters` column
decides which is used. That is correct for a single-domain link and ambiguous for a two-domain one;
worth a collision report over `param_entities` before go-live.

**Scale.** Matching is a join plus a group-by over 931 term rows — it does not depend on corpus size the
way a per-query embedding call does. At Acme's real link count (unknown; this is 53) the structure
should hold, but the relevance window and `CONF_MIN` are single scalars tuned on 27 queries and will
need retuning.

**Cost.** The fast path is one serverless SQL query per turn, no model inference. Escalated turns pay
for Genie's LLM plus a warehouse run.

**Coverage vs novelty.** The index is excellent on vocabulary someone has curated and blind to
phrasing nobody anticipated. That is precisely why Genie remains the escalation target rather than
being removed.

**Dropped.** The v1/v2 remnants are gone: Vector Search endpoint `docfinder-vs` and both indexes,
tables `doc_links`, `doc_links_search`, `navigation_links_emb`, `navigation_links_search`,
`link_param_sources`, `parameter_definitions`, and the function `find_links`. The schema is now ten
tables: `navigation_links`; the four retrieval/parameter structures (`link_terms`, `param_config`,
`param_entities`, `param_derived`); the three parameter sources (`vessels`, `voyages`, `ports`); and
`class_certificates` / `pms_assets`, kept for future links.

---

## 10. Learnings

**Measure before optimising.** Three rounds of tuning search quality were aimed at the wrong 10% of the
latency budget. One decomposition measurement redirected the whole design.

**A curated index beats embeddings for a curated corpus.** Link owners know the vocabulary; an alias
table lets them encode it as data. Adding a phrasing users get wrong is one row, not a prompt change.
Embeddings earn their place for *unanticipated* phrasing — a fallback, not the primary path.

**A retrieval score makes a good router.** No separate classifier was needed: the index's own
confidence separates link requests from data questions, with a cheap regex for the one overlap.

**Give an LLM fewer decisions.** The Genie-native design asked one model to decide intent, search text,
vessel and voyage per turn — four chances to err, each costing seconds. The current design asks it
nothing on the common path.

**Determinism is a feature.** The pattern path returns the same answer for the same question and is
testable offline without calling Genie, which is what made a 27-query sweep possible at all.

**Separate "which document" from "which record".** The two halves of this problem have nothing in
common: retrieval is fuzzy, ranked and vocabulary-driven; parameter resolution is exact, keyed and
schema-driven. Keeping them in separate tables is what made a second domain free. The original build
had the data model right and the *logic* vessel-hardcoded — nine references plus a trigger regex — which
only surfaced when someone asked whether a different domain would work. Worth auditing for rather than
assuming, because a correct schema hides an incorrect implementation.

**Config tables should encode what varies, including the awkward bits.** `value_pattern = NULL` for
ports ("closed set, never guess a literal") and `requires_trigger = FALSE` for voyages ("the pattern
identifies itself") are both judgements that would otherwise be buried in code. Putting them in a row
makes them reviewable by whoever owns the domain.

### Platform gotchas (verified on this workspace)
- `vector_search()` works inside a UC function in a normal query but **403s when Genie calls it** — the
  function receives a narrower token. That forced the `ai_query` workaround, which measurement then
  retired.
- **`CREATE OR REPLACE FUNCTION` silently wipes EXECUTE grants.** Re-grant to the app SP after every
  change; this caused one outage mid-build.
- Genie passes the **string `'NULL'`** for a null argument — functions must normalise it.
- `start_conversation(...).result()` in the Python SDK waits and swallows the real error. Use
  `.response` and poll `get_message` to see why a turn failed.
- Databricks SQL does not escape quotes as `''` the way the function body needed — pass SQL text as
  bound parameters. A swallowed error here silently sent every lookup to Genie for an hour.
- `serialized_space` requires `column_configs` sorted by `column_name` and all id-keyed arrays sorted by id.
- Apps on this workspace **must** deploy from Git, and there is no Git credential, so the repo is public.
- SQL table functions cannot reference a parameter in a CTE's `ORDER BY`, and scalar subqueries over
  CTEs produce an opaque `toAttribute` error — use flat joins.
- **Genie cannot register a function that takes a `MAP`**: `Validation error in space configuration …
  certified answer argument type is not supported: map`. The function itself works fine; only the Genie
  registration fails, and it fails at *query* time with the space marked invalid, not when you save it.
  Pass a JSON string and `from_json` it.
- `serialized_space` also requires `data_sources.tables` sorted by `identifier`, not just the
  `column_configs` sort.
- Normalise dictionary aliases **the same way query text is normalised**. Storing `voy-2026-0018` while
  the query normaliser produced `voy 2026 0018` meant known voyage ids silently fell through to the
  bare-literal path and were reported as "not in master data" — a wrong answer, not an error.
- A non-foldable regex works in `RLIKE` (pattern taken from a column), which is what lets recognition
  rules live in a table. Higher-order function lambdas can also reference outer columns.

---

## 11. Not done

1. **Benchmark from real phrasings.** 27/27 routing and 16/16 resolution are self-graded — I wrote both
   the queries and the aliases.
2. **Index refresh job** for `link_terms` / `param_entities` / `param_derived`.
3. **On-behalf-of auth** and per-user link visibility — see the governance note; blocking before any
   person-shaped parameter domain.
4. **Real data cutover** — point at Acme's own tables and confirm the real URL and parameter names.
5. **Alias collision report** across `param_entities` before adding further domains.
6. **MLflow tracing** on routing decisions and a feedback loop (thumbs, click-through) to grow the alias table.
7. **DAB packaging** for reproducible deployment.
8. **A third domain that is not an id** — e.g. a date range or cost centre — to test the assumption that
   every parameter resolves to a single canonical token.
