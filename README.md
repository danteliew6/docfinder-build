# Document Finder — build, SQL and docs

Chat-based retrieval of internal documentation links, where links are **dynamic**: they carry query
parameters (a vessel, a port, a voyage) that must be resolved from other source datasets and
substituted into a URL **deterministically** — never written by a language model.

Built on Databricks: a curated pattern index in Unity Catalog answers the common case in about a
second with no model inference at all, and a Genie space handles analytical questions and phrasings
the index does not recognise.

> **Anonymised mirror.** This repository is generated from a working copy by `anonymise.py`. Customer
> name, workspace identifiers and the deployed app's details are replaced with `REPLACE_*` placeholders
> and a fictional `acme` namespace. Do not expect `REPLACE_WAREHOUSE_ID` to be a real value — set your
> own, see below. Edits made directly here are overwritten on the next regeneration.

## The idea in one table

| Finding the document | Filling in the record |
|---|---|
| `link_terms` — IDF-weighted inverted index over keywords, curated aliases, title, description | `param_entities` — alias → canonical value, for every parameter domain |
| Fuzzy, ranked, vocabulary-driven | Exact, keyed, schema-driven |
| Knows nothing about parameters | Knows nothing about documents |

Keeping those apart is what makes a new parameter domain a **data** change. No parameter name appears
anywhere in the code — recognition rules live in `param_config`, dependent defaults in `param_derived`.
Proven across two unrelated domains (`vesselId`, `portCode`) plus a derived one (`voyageId`); adding the
second changed zero lines of function logic.

## Layout

```
sql/find_links_v2.sql   retrieval + parameter resolution + URL build   <- source of truth
sql/build_links.sql     follow-up path: re-point shown links when a parameter moves
setup_params.py         param_config, param_entities, param_derived, source data, domain links
build_index_v2.py       link_terms (the inverted index + curated alias layer)
deploy_fn.py            deploy both functions and RE-GRANT (see gotcha)
update_genie.py         Genie space configuration (escalation target)
test_params.py          17-case check across both parameter domains
setup_data.py           synthetic source datasets
setup_nav.py            the link registry
restructure.py          one-off: added the title column
build_index.py          v1 index (superseded, kept for history)
eval_search.py          v1 retrieval eval (superseded)
APP_CONTEXT.md          full technical context: data model, routing, measurements, gotchas
SLIDE_CONTEXT.md        customer-deck content and talking points
diagrams/architecture.* D2 source and rendered architecture diagram
```

The deployed app (FastAPI + chat UI) is a **separate repository** — it has to be, because the workspace
can only deploy Apps from Git. This repo holds everything else.

## Running it

```bash
cp env.example.sh env.local.sh    # then fill in your own values
source env.local.sh

python3 setup_params.py     # parameter layer + source data + links
python3 build_index_v2.py   # link_terms  (needs the links to exist first)
python3 deploy_fn.py        # both SQL functions + re-grant to the app service principal
python3 update_genie.py     # Genie space config
python3 test_params.py      # verify
```

Order matters: the index is built from the links, and the functions read both.

## Gotchas worth knowing before you change anything

- **`CREATE OR REPLACE FUNCTION` silently wipes `EXECUTE` grants.** `deploy_fn.py` re-grants every
  time; skipping it takes the app down with `INSUFFICIENT_PERMISSIONS`.
- **Genie cannot register a function that takes a `MAP`** — *"certified answer argument type is not
  supported: map"*. It fails at query time with the space marked invalid, not when you save it. The
  conversation context is therefore a JSON string parsed with `from_json`.
- **Normalise dictionary aliases exactly the way query text is normalised.** Storing `voy-2026-0018`
  while the normaliser produced `voy 2026 0018` made known ids fall through to the bare-literal path and
  report "not in master data" — a wrong answer, not an error.
- `serialized_space` requires `data_sources.tables` sorted by `identifier` *and* `column_configs` sorted
  by `column_name`.
- A **non-foldable** regex works in `RLIKE` (pattern taken from a column), and higher-order function
  lambdas can reference outer columns. That is what lets recognition rules live in a table.

## Status

Synthetic data throughout. Accuracy figures in the docs (routing 27/27, resolution 17/17) are from a
**self-written** test set, not real user logs — the architecture claim is solid, the accuracy number is
not yet evidence. See `APP_CONTEXT.md` §11 for what is deliberately not done, including the
access-control work that becomes blocking before any personal-data parameter domain.
