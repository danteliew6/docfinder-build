# Document Finder — deployable prototype

Chat-based retrieval of internal documentation links, where the links are **dynamic**: they carry
parameters (a vessel, a port, a voyage) that must be resolved from other datasets and substituted
into a URL **deterministically** — never written by a language model.

This bundle deploys the prototype into your own workspace: synthetic data, the SQL functions, and a
Genie space wired to them. You test it by asking the Genie space questions.

> Everything here is **synthetic sample data** against a fake portal host, so the links do not
> resolve. The point is to see that the right link is found and the right parameters are filled in.

## Deploy

Requires the [Databricks CLI](https://docs.databricks.com/dev-tools/cli/install.html) and a profile
with rights to create a schema, a job and a Genie space.

```bash
# 1. data and functions first - Genie validates a space's tables at creation time,
#    so the space cannot exist until the tables do
databricks bundle deploy -t dev -p <profile> \
  --var="catalog=<your_catalog>" --select docfinder_schema --select provision

# 2. build the synthetic data, the term index and the two SQL functions
databricks bundle run provision -t dev -p <profile> --var="catalog=<your_catalog>"

# 3. create the Genie space, now that its tables exist
databricks bundle deploy -t dev -p <profile> --var="catalog=<your_catalog>"
```

Defaults: schema `docfinder`, warehouse looked up by the name `Serverless Starter Warehouse`.
Override with `--var="schema=..."` and `--var="warehouse_id=..."`. In `-t dev` the schema name is
prefixed per user, which is why everything references the schema resource rather than the variable.

Remove everything again with `databricks bundle destroy -t dev -p <profile>`.

## Test it

Open the Genie space (**Fleet, Voyage & Port Lookup**) and ask:

| Ask | What it shows |
|---|---|
| `crew list for Gulf Star` | vessel name resolved to an id, URL built |
| `port restrictions at Rotterdam` | a **second, unrelated** parameter domain |
| `port call checklist for Gulf Star at Singapore` | **two domains resolved from one sentence**, one URL |
| `what's my current vessel information, the id is 123` | a bare id accepted, and flagged as not in master data |
| `port call schedule` | parameter missing → it asks, and returns **no URL** |
| `voyage details for Gulf Star` | a dependent parameter defaulted to the latest voyage |
| `how many vessels are in drydock` | a data question: plain SQL, no link lookup |

The `url` column is the deliverable. `status` is `ready` or `needs_input: …`, `resolved_params` shows
what was filled in, and `missing_params` what was not. A link with a missing parameter returns a NULL
url on purpose — the system never invents a value to make a URL look complete.

You can also call the function directly:

```sql
SELECT * FROM <catalog>.<schema>.find_links_v2('port restrictions at Rotterdam');
SELECT * FROM <catalog>.<schema>.find_links_v2('and the crew list', '{"vesselId":"V0006"}');
```

## What gets created

| Object | Purpose |
|---|---|
| `navigation_links` | the link registry: url, parameters, url_template, keywords, category, title |
| `link_terms` | inverted term index (keywords, curated aliases, title, description), IDF-weighted |
| `param_config` | per-parameter recognition rules: trigger words, value pattern, dependencies |
| `param_entities` | alias → canonical value, for every parameter domain |
| `param_derived` | materialised defaults for dependent parameters (e.g. latest voyage per vessel) |
| `vessels`, `voyages`, `ports` | synthetic source datasets the parameters resolve against |
| `find_links_v2` | find the link, resolve its parameters, build the URL — one SQL call |
| `build_links` | re-point already-shown links when a follow-up moves a parameter |
| Genie space | analytical questions, plus link lookup through the registered function |

## Why it is built this way

Finding the document and filling in the record are separate problems, so they are separate tables:

| Finding the document | Filling in the record |
|---|---|
| `link_terms` — fuzzy, ranked, vocabulary-driven | `param_entities` — exact, keyed, schema-driven |
| Knows nothing about parameters | Knows nothing about documents |

Because of that split, **no parameter name appears anywhere in the code**. Recognition rules are rows
in `param_config`, values are rows in `param_entities`. Adding a parameter domain is a data change:
`portCode` was added to a vessel-only system without changing a line of function logic.

## White-labelling

Sample data is unbranded by default. To brand it and point links at a real portal:

```bash
--var="brand=Acme" --var="portal_host=https://portal.acme.com" --var="space_title=Acme Lookup"
```

## Layout

```
databricks.yml                  bundle definition and variables
resources/docfinder.schema.yml  the Unity Catalog schema
resources/docfinder.genie.yml   the Genie space, including its full configuration
resources/*.job.yml             the provisioning job
src/provision.py                runs the build steps in order
sql/find_links_v2.sql           retrieval + parameter resolution + URL build
sql/build_links.sql             follow-up path
setup_data.py, setup_nav.py     synthetic datasets and the link registry
setup_params.py                 parameter registry and the port domain
build_index_v2.py               the term index
deploy_fn.py                    deploys both functions (and re-grants - see below)
test_params.py                  17-case check across both parameter domains
APP_CONTEXT.md                  full technical context, measurements and gotchas
```

Scripts also run standalone: `cp env.example.sh env.local.sh`, fill it in, `source` it, then run them
in the order listed in `src/provision.py`.

## Gotchas worth knowing

- **`CREATE OR REPLACE FUNCTION` silently wipes `EXECUTE` grants.** `deploy_fn.py` re-grants every
  time. Anything calling these functions loses access otherwise.
- **Genie rejects a space whose tables do not exist, and a space with no tables at all** — hence the
  three-step deploy above.
- **Genie cannot register a function that takes a `MAP`** (*"certified answer argument type is not
  supported: map"*), and it fails at query time with the space marked invalid, not when you save it.
  Conversation context is therefore a JSON string parsed with `from_json`.
- **Normalise dictionary aliases the way query text is normalised.** Storing `voy-2026-0018` while the
  normaliser produced `voy 2026 0018` made known ids fall through to the literal path and get reported
  as "not in master data" — a wrong answer, not an error.
- `serialized_space` requires `data_sources.tables` sorted by `identifier` and `column_configs` sorted
  by `column_name`.
- A serverless Python task has no `__file__`; the job passes `${workspace.file_path}` instead.

## Not included

A chat UI. The prototype is exercised through Genie and direct SQL. Accuracy figures quoted in
`APP_CONTEXT.md` come from a **self-written** test set, not real user logs — the architecture claim is
solid, the accuracy number is not yet evidence.
