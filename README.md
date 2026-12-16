# Document Finder — prototype

Chat-based retrieval of internal documentation links, where the links are **dynamic**: they carry
parameters (a vessel, a port, a voyage) that have to be resolved from other datasets and substituted
into a URL **deterministically** — never written by a language model.

This bundle deploys the prototype into your own workspace: synthetic data, two SQL functions, and a
Genie space wired to them. You test it by asking the Genie space questions.

> Synthetic sample data against a fake portal host, so the links themselves do not resolve. The point
> is that the right link is found and the right parameters are filled in.

## Deploy

Needs the [Databricks CLI](https://docs.databricks.com/dev-tools/cli/install.html) and a profile that
can create a schema, a job and a Genie space.

```bash
./deploy.sh <cli-profile> <catalog>          # optional 3rd arg: schema name, defaults to docfinder
```

That is three `databricks bundle` commands in order, and the script prints each one. Run them by hand
if you prefer:

```bash
databricks bundle deploy -t dev -p <profile> --var="catalog=<catalog>" \
    --select docfinder_schema --select provision   # 1  schema + provisioning job
databricks bundle run    provision -t dev -p <profile> --var="catalog=<catalog>"   # 2  data + functions
databricks bundle deploy           -t dev -p <profile> --var="catalog=<catalog>"   # 3  Genie space
```

**Why three and not one:** Genie validates a space's tables when the space is created, and rejects a
space with no tables at all. The tables therefore have to exist before the space can be created, and
they are built by the job in step 2.

Teardown: `databricks bundle destroy -t dev -p <profile> --var="catalog=<catalog>"`

The warehouse is looked up by the name `Serverless Starter Warehouse`; override with
`--var="warehouse_id=..."`. In the `dev` target the schema name is prefixed per user, which is why
every reference points at the schema resource rather than at the variable.

## Test it

Open the Genie space **Fleet, Voyage & Port Lookup** and ask:

| Ask | What it shows |
|---|---|
| `crew list for Gulf Star` | a vessel name resolved to an id, URL built |
| `port restrictions at Rotterdam` | a second, unrelated parameter domain |
| `port call checklist for Gulf Star at Singapore` | **two domains resolved from one sentence**, one URL |
| `what's my current vessel information, the id is 123` | a bare id accepted, flagged as not in master data |
| `port call schedule` | parameter missing → it asks, and returns **no URL** |
| `voyage details for Gulf Star` | a dependent parameter defaulted to the latest voyage |
| `how many vessels are in drydock` | a data question: plain SQL, no link lookup |

The `url` column is the deliverable. `status` is `ready` or `needs_input: …`, `resolved_params` shows
what was filled in and `missing_params` what was not. A link with an unresolved parameter returns a
NULL url on purpose — the system never invents a value to make a URL look complete.

Or call the functions directly:

```sql
SELECT * FROM <catalog>.<schema>.find_links_v2('port restrictions at Rotterdam');
SELECT * FROM <catalog>.<schema>.find_links_v2('and the crew list', '{"vesselId":"V0006"}');
```

## What gets created

| Object | Purpose |
|---|---|
| `navigation_links` | link registry: url, parameters, url_template, keywords, category, title |
| `link_terms` | inverted term index over keywords, curated aliases, title and description, IDF-weighted |
| `param_config` | per-parameter recognition rules: trigger words, value pattern, dependencies |
| `param_entities` | alias → canonical value, for every parameter domain |
| `param_derived` | materialised defaults for dependent parameters (latest voyage per vessel) |
| `vessels`, `voyages`, `ports` | synthetic source datasets the parameters resolve against |
| `find_links_v2` | find the link, resolve its parameters, build the URL — one SQL call |
| `build_links` | re-point already-shown links when a follow-up moves a parameter |
| Genie space | analytical questions, plus link lookup through the registered function |

## How it is built

Finding the document and filling in the record are separate problems, so they are separate tables:

| Finding the document | Filling in the record |
|---|---|
| `link_terms` — fuzzy, ranked, vocabulary-driven | `param_entities` — exact, keyed, schema-driven |
| Knows nothing about parameters | Knows nothing about documents |

Because of that split, **no parameter name appears anywhere in the code**. Recognition rules are rows
in `param_config`, values are rows in `param_entities`. Adding a parameter domain is a data change,
not a code change — `portCode` was added to a vessel-only system without altering a line of function
logic.

Nothing on the lookup path calls a language model or an embedding model. URLs are built in SQL from
the link registry's own `parameters` column.

## White-labelling

Sample data is unbranded by default. To brand it and point the sample links at a real portal:

```bash
databricks bundle deploy -t dev -p <profile> --var="catalog=<catalog>" \
  --var="brand=Acme" --var="portal_host=https://portal.acme.com" --var="space_title=Acme Lookup"
```

Both variables only affect the **generated** sample data. `navigation_links.url` already carries the
full URL, and the lookup function reads the host back out of that column — it never sees
`portal_host`. Point the bundle at your own link catalog (same columns: `link_id, url, description,
parameters, url_template, keywords, category, title`) and both variables become irrelevant.

## Layout

```
deploy.sh                       the three deploy commands, in order
databricks.yml                  bundle definition and variables
resources/docfinder.schema.yml  the Unity Catalog schema
resources/docfinder.genie.yml   the Genie space, including its full configuration
resources/*.job.yml             the provisioning job
src/provision.py                runs the build steps in order
sql/find_links_v2.sql           retrieval + parameter resolution + URL build
sql/build_links.sql             follow-up path
setup_data.py, setup_nav.py     synthetic datasets and the link registry
setup_params.py                 parameter registry, ports, and the port-domain links
build_index_v2.py               the term index
deploy_fn.py                    deploys both SQL functions
dbconn.py, brand.py             warehouse connection and white-label settings
```

## Gotchas, if you extend it

- **`CREATE OR REPLACE FUNCTION` silently wipes `EXECUTE` grants.** `deploy_fn.py` re-grants each
  time; anything calling these functions loses access otherwise. Set the `app_name` variable if a
  front end needs `SELECT` on the schema and `EXECUTE` on the functions.
- **Genie cannot register a function that takes a `MAP`** (*"certified answer argument type is not
  supported: map"*), and it fails at query time with the space marked invalid rather than when you
  save it. Conversation context is a JSON string parsed with `from_json` for that reason.
- **Normalise dictionary aliases the way query text is normalised.** Storing `voy-2026-0018` while the
  normaliser produced `voy 2026 0018` made known ids fall through to the bare-literal path and be
  reported as "not in master data" — a wrong answer rather than an error.
- `serialized_space` requires `data_sources.tables` sorted by `identifier`, and `column_configs`
  sorted by `column_name`.
- A serverless Python task has no `__file__`; the job passes `${workspace.file_path}` instead.
- Rebuild the index and the derived parameter defaults whenever links or source data change — both
  are snapshots. Re-run step 2, or a single step with
  `databricks bundle run provision ... -- --only build_index,deploy_fn`.

## Scope

No chat UI: the prototype is exercised through Genie and direct SQL. Retrieval accuracy has only been
measured against a self-written test set, not real user phrasings — the architecture is sound, the
accuracy number is not yet evidence. Access control is not addressed: everything is readable by
whoever can read the schema.
