# Acme Document Finder — slide context

Content and talking points for a customer-facing deck. **Not slides** — build the deck from this.
Audience: Acme (business + IT/data). Working demo: https://docfinder-REPLACE_WORKSPACE_ID.cloud.databricksapps.com

> **Honesty markers to keep in the deck.** The demo runs on **synthetic data** (57 links, 120 vessels,
> 20 ports, a fake `portal.acme.example` host, so links do not resolve). The 27/27 routing and 16/16
> parameter-resolution figures are from a **self-written** test set, not Acme user logs. Scale is
> unverified at Acme's real link volume. These matter: the architecture claim is solid, the accuracy
> number is not yet evidence.

---

## Slide 1 — The requirement, as Acme stated it

Internal users need to find documentation links the way they'd use Google, through a chat interface.

1. Source links live in a Delta table
2. Metadata is description, keywords, category
3. Links are **dynamic** — parameters target a specific record's documentation
4. Parameter values come from **other source datasets**

**Say this:** requirements 3 and 4 are the hard part and the reason this isn't just search. The answer
isn't a document — it's a *correctly constructed URL* for the right record.

**And the follow-up question Acme asked:** vessel is only *one* parameter. There will be ports,
employees, contracts, cost centres. Slide 8 answers that directly — with a second domain built and
measured, not asserted.

---

## Slide 2 — Why Genie alone didn't fit

Not a criticism of Genie — a mismatch of job to tool.

| What Genie does | What this problem needs |
|---|---|
| Answers questions *about data* by generating SQL | *Retrieves* a link by meaning |
| Matches on column values | Matches on intent, however the user phrases it |
| An LLM composes the output | A URL must be constructed **exactly**, never improvised |
| NL→SQL on every question | Sub-second response for a routine lookup |

**Say this:** letting a language model assemble a URL is the risk we designed out first. In the final
architecture, URLs are only ever built in SQL from the link table — a model never writes one.

---

## Slide 3 — We built and measured two architectures

**Approach A — Agent-led (Genie owns the conversation).**
The link lookup is registered as a governed function; Genie decides intent, extracts the vessel, calls
the function, keeps the history.

**Approach B — Index-led (the application routes).**
A curated pattern index matches the request directly; Genie is kept for analytical questions and for
phrasings the index doesn't recognise.

**Say this:** we didn't pick on theory. We built A, measured it, and the measurement is what produced B.

---

## Slide 4 — The comparison (core slide)

| | **A — Agent-led** | **B — Index-led** ✅ chosen |
|---|---|---|
| Decides intent | Genie (LLM) | Match score + a cheap phrase rule |
| Retrieval | Embeddings, computed per query | Curated inverted index (keywords + aliases, IDF-weighted) |
| **Link request latency** | **14–24s** | **1.5–2.8s** |
| Repeatability | Same question can give different answers | Deterministic |
| How you improve it | Edit prompts and examples in the Genie space | **Add a row to an alias table** |
| Who can improve it | Whoever owns the Genie space | **The link owners, as data** |
| Testable offline | No — needs live Genie calls | Yes — plain SQL |
| Conversation memory | Free (Genie holds it) | App-managed (small amount of state) |
| Unanticipated phrasing | Handles it by reasoning | Misses it → escalates |
| Cost per turn | LLM inference + warehouse | Warehouse only |

**Say this:** A isn't wrong — it's better at wording nobody predicted. That's exactly why it survives as
the escalation path rather than being deleted. The win is using each for what it's good at.

---

## Slide 5 — The chosen architecture

```
user message
   │
   ├── aggregate phrasing? ("how many", "which vessels")  ──────────────┐
   │
   ├── ONE SQL call:  find_links_v2(message, context)                   │
   │      entity recognition → term matching → parameter resolution
   │      → URL built in SQL                                            │
   │                                                                    │
   ├── confident match ────────────► answer  (~1–2s)                    │
   ├── follow-up, param moved ─────► rebuild previous links (~2s)       │
   └── otherwise ──────────────────────────────────────────────────────►│
                                                                     Genie
                                                    (analytics + unmatched phrasing)
```

Four components — note the split down the middle:

| Finding the document | Filling in the record |
|---|---|
| **Term index** — every link's keywords, curated aliases, title and description, weighted so distinctive words count more than common ones | **Entity dictionary** — every way a record can be named (ID, IMO, full name, port name, LOCODE…) mapped to one canonical value |
| Fuzzy, ranked, vocabulary-driven | Exact, keyed, schema-driven |
| Knows nothing about parameters | Knows nothing about documents |

Plus a **parameter registry** (recognition rules per parameter) and **two SQL functions** — one to find
and build, one to re-point links when a follow-up moves a parameter.

**Say this:** the fast path touches no AI model at all — that's why it's fast, repeatable and cheap. And
keeping those two columns separate is what makes the next slide possible.

---

## Slide 6 — How dynamic parameters are handled (requirements 3 & 4)

A link is stored as a base URL plus the parameter keys it needs. Values are resolved in priority order:

1. **Named in the request** — "crew list for *Gulf Star*" → `vesselId=V0064`
2. **A bare value near the right words** — "the id is 123" counts as a vessel id; the same digits with
   no vessel word nearby do not
3. **Carried from the conversation** — "and the PSC history" reuses the record already established
4. **Derived from a source dataset** — a voyage-scoped link defaults to that vessel's *latest* voyage
5. **Passed through but flagged** — an ID that isn't in the master data still builds, with a warning
6. **Asked for** — if a required parameter can't be resolved, the app asks, using wording the parameter
   registry supplies ("which port? give a name or UN/LOCODE")

**Say this:** step 5 matters operationally. We don't block a user because our copy of the master data is
incomplete — we build the link and tell them we couldn't verify the ID. And step 6 is the opposite
guarantee: **we never invent a parameter value to make a URL look complete.** A link with an
unresolvable parameter comes back with no URL and a question.

Worked example: *"what's my current vessel information, the id is 123"*
→ `portal.acme.example/vessel?vesselId=123` + "vesselId 123 is not in master data — please double-check"

---

## Slide 7 — Results (measured on the deployed app)

| | Before (Agent-led) | After (Index-led) |
|---|---|---|
| Link request | 14–24s | **1.5–2.8s** |
| Follow-up ("what about vessel V0010") | 6.8s and **failed** | **2.0s**, correct |
| Analytical question | 12–20s | 16.5s (unchanged, still Genie) |
| Backend code | 461 lines, 3 AI dependencies | **178 lines, SQL only** |

**Where the time was going** — the measurement that drove the redesign:

- Genie's NL→SQL reasoning: **85–90%** of every turn
- The search itself: ~10%
- Within the search, generating one embedding was **2.0s** — slower than the vector index it replaced (0.6s)

**Say this:** we spent three rounds tuning search quality when search was never the bottleneck. One
decomposition measurement changed the architecture.

---

## Slide 8 — Vessel is only one parameter: proving it generalises (core slide)

Acme's question: *"vessel is just one of the parameters — there could be totally different contexts,
like employee details. Is this still the architecture?"*

We answered it by **building a second, deliberately unrelated domain**: `portCode`.

| | vesselId | portCode |
|---|---|---|
| Source dataset | `vessels` | `ports` — different table, geographic not asset |
| Value shape | `V0064`, IMO `9432054` | `SGSIN` — 5-character UN/LOCODE |
| Naming | ID, IMO, full name, short name | LOCODE, port name, informal alias |
| Bare values allowed? | **Yes** — users type IMOs we don't hold | **No** — closed set, never guess |

**What it cost to add:** rows in two config tables, five new links. **Zero lines of function logic.**

Live results:

| Asked | Resolved |
|---|---|
| "port restrictions at Rotterdam" | `portCode=NLRTM` |
| "who is the port agent in SGSIN" | `portCode=SGSIN` |
| "port restrictions at Mina Al Ahmadi" | `portCode=KWMAA` (multi-word name) |
| **"port call checklist for Gulf Star at Singapore"** | **`vesselId=V0064` + `portCode=SGSIN`** |
| "port call checklist for Rotterdam" | port only → *"which vessel?"*, no URL |
| follow-up: "and at Houston" | port moved, vessel kept |

**Say this:** that fourth row is the real proof — **two unrelated parameter domains resolved from one
sentence**, into one URL, deterministically. And the fifth row is the safety property: a partially
resolvable link returns a question, not a guess.

**Why it works:** finding the link never touches parameters, and resolving parameters never touches
documents. Adding a domain is three kinds of row:

| To add… | You change… |
|---|---|
| A new link | One row in the link table |
| A phrasing users get wrong | One row in the alias table — **no code, no prompt** |
| **A new parameter domain** (port, contract, cost centre) | **One row in the parameter registry + its alias rows** |
| A parameter derived from another (voyage from vessel) | One row in the derived-defaults table |

**Be straight about this too:** the *first* version of this build had the data model right and the
logic vessel-hardcoded — nine hardcoded references. It only surfaced because Acme asked. We fixed it
and then proved the fix, rather than asserting the design was general.

**Fit with a wider agent strategy.** This is designed to be *one tool* among several. It takes a
message plus context and returns links with status, resolved parameters and a confidence score — so a
supervisor agent can own routing later and call this as a capability. The durable assets (the link
table, the index, the entity dictionary, the registry, the functions) survive that change unaltered.

---

## Slide 9 — Considerations before production

| Area | Status | What's needed |
|---|---|---|
| **Access control** | Runs as one service identity — everyone sees every link | On-behalf-of auth so link visibility and lookups follow each user's permissions |
| **Personal-data domains** | Not attempted | **Blocking before an `employeeId`-style domain** — see below |
| **Index freshness** | Built by script; goes stale when links change | A scheduled refresh job *(first priority)*; derived defaults like "latest voyage" are wrong the day after a departure |
| **Accuracy evidence** | Self-written test set | A labelled set from real user phrasings |
| **Scale** | Verified at 57 links, 3 parameter domains | Re-tune thresholds at Acme's real volume; the structure itself scales (a join, not a per-query model call) |
| **Alias collisions** | Not yet an issue | A port and a vessel sharing a name would both match — run a collision report before adding domains |
| **Cost** | Fast path: one SQL query, no inference | Escalations cost LLM + warehouse — worth tracking the escalation rate |
| **Governance** | Links, index and functions all in Unity Catalog | Lineage and audit come for free; add row-level filters for audience |

### The one thing that genuinely does *not* generalise for free

Vessels and ports are commercial data. **Employees are not.** If a person-shaped parameter is added:

- The entity dictionary becomes a **staff directory**. Anyone could enumerate colleagues by typing
  prefixes — independently of whether they can open the resulting link.
- Resolution must run **as the user**, not as the app's service identity, with a Unity Catalog row
  filter on the dictionary keyed on `current_user()`.
- The app needs a **third outcome**: today a parameter it can't resolve falls through to Genie. For
  personal data it must be able to say *"that exists but isn't visible to you"* — which is a different
  answer from *"I don't know what you mean"*.

**Say this:** the retrieval architecture generalises to any domain. The *governance* work is
domain-specific, it lands once, and the sensible sequencing is to prove the pattern on non-personal
domains — exactly as we did with ports — and do the access-control work before the first personal one.

**Say this honestly:** the architecture is proven across two domains; the accuracy number is not yet
evidence. Closing that gap needs Acme's own query logs.

---

## Slide 10 — What we learned (transferable)

1. **Measure before optimising.** The obvious thing to tune was the wrong 10% of the budget.
2. **For a *curated* corpus, a curated index beats embeddings.** Link owners know the vocabulary —
   give them a table to put it in. Embeddings are for wording nobody anticipated.
3. **A retrieval score is a good router.** No separate classifier: confidence separated link requests
   (12–28) from data questions (0–12) cleanly, with one cheap rule for the single overlap.
4. **Give a language model fewer decisions.** Four decisions per turn meant four chances to err, each
   costing seconds. The common path now asks it nothing.
5. **Determinism is a feature**, not a limitation — it's what made the system testable at all.
6. **Separate "which document" from "which record".** One is fuzzy and ranked, the other exact and
   keyed. Keeping them apart is what made a whole second parameter domain cost zero code.
7. **A correct schema can hide an incorrect implementation.** Ours had a `param_name` column from day
   one and still hardcoded one value in nine places. Worth auditing for, not assuming.

---

## Slide 11 — Proposed next steps

**Needed from Acme**
1. A sample of **real user phrasings** (even 30–50 from search logs or a quick survey) — the single
   highest-value input, and what turns accuracy into evidence
2. The **real link table** and confirmation of actual parameter names
3. **The full list of parameter domains** you expect to support, and which are personal data — this
   determines sequencing more than anything else
4. The **source datasets** behind those parameters
5. A view on **access control** — should link visibility vary by role, vessel or fleet?

**We would then**
1. Build the benchmark and publish a real accuracy number
2. Stand up the index refresh job
3. Cut over to real data and validate the URL patterns
4. Add on-behalf-of auth and per-user visibility
5. Add tracing plus a feedback loop so the alias table grows from actual usage

**Suggested close:** the fastest path to a decision is a two-week pilot on the real link table with a
benchmark from real queries — that replaces every estimate in this deck with a measurement.

---

## Appendix — demo script (9 turns, ~45s)

| # | Type | Shows |
|---|---|---|
| 1 | `what's my current vessel information, the id is 123.` | Dynamic parameter + unverified-ID warning |
| 2 | `crew list for Gulf Star` | Name → vessel ID, no LLM |
| 3 | `what about vessel V0010` | Follow-up keeps the topic, swaps the vessel |
| 4 | `and the PSC history` | Vessel carried from context |
| 5 | `port restrictions at Rotterdam` | **A second, unrelated parameter domain** |
| 6 | `port call checklist for Gulf Star at Singapore` | **Two domains, one sentence, one URL** |
| 7 | `and at Houston` | One parameter moves, the other is kept |
| 8 | `how do I raise a PO` | A link with no parameters at all |
| 9 | `what other vessel ids are there` | Escalation to Genie, returns a table |

Turns 1–8 run in 1.5–3s each (sub-second on a warm warehouse). Turn 9 takes ~16–20s — **point that
out**, it's the honest demonstration of why the routing split exists.

Optional tenth turn if someone challenges the safety claim: `port call schedule` with no port named —
it comes back with *"which port? give a name or UN/LOCODE"* and **no URL**.
