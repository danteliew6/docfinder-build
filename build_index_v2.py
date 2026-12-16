"""Inverted term index (link_terms): term -> link, Glean-style. No embeddings on the hot path.

Domain-agnostic by construction - nothing here knows what a vessel or a port is. The parameter
layer (param_config / param_entities / param_derived) is built by setup_params.py; run that first
when links for a new domain have been added."""
import json
import dbconn as finder
S = finder.SCHEMA
q = lambda s: "'" + str(s).replace("'", "''") + "'"

# ---- curated aliases: the go-link layer link owners control by hand ----
ALIASES = {
 "L050": ["vessel information", "vessel info", "vessel details", "vessel profile", "vessel summary", "my vessel", "ship details"],
 "L034": ["crew list", "crewlist", "crew manifest", "who is onboard", "crew onboard"],
 "L035": ["crew change", "crew rotation", "reliever", "sign on sign off"],
 "L006": ["psc", "port state control", "psc history", "detentions"],
 "L007": ["sire", "vetting", "sire 2.0", "oil major inspection"],
 "L011": ["class status", "survey status", "special survey", "class certificates"],
 "L012": ["statutory certificates", "flag certificates", "certificate expiry"],
 "L014": ["drydock", "dry dock", "dd", "docking"],
 "L016": ["pms", "planned maintenance", "overdue jobs", "maintenance jobs"],
 "L017": ["defects", "open defects", "defect list"],
 "L019": ["engine performance", "me performance", "fuel index"],
 "L024": ["cii", "carbon intensity"],
 "L025": ["eu ets", "ets", "emissions trading"],
 "L026": ["bunkers", "bdn", "bunker delivery note", "fuel consumption"],
 "L039": ["po", "purchase order", "purchase requisition", "raise a po"],
 "L043": ["it helpdesk", "service desk", "it support", "vsat"],
 "L044": ["cyber", "cyber security", "phishing"],
 "L051": ["voyage details", "voyage info", "current voyage", "itinerary"],
 "L052": ["sof", "statement of facts", "laytime"],
 "L053": ["cargo documents", "bill of lading", "bl", "cargo manifest"],
 # port domain - same mechanism, no code change was needed to add it
 "L054": ["port call schedule", "port calls", "port schedule", "berthing schedule"],
 "L055": ["port restrictions", "port requirements", "local requirements", "draft restriction", "port limits"],
 "L056": ["port agent", "port agency", "agency contacts", "husbandry"],
 "L057": ["disbursement account", "port costs", "port charges", "port da", "da benchmark"],
 "L058": ["port call checklist", "pre arrival checklist", "arrival checklist"],
}
STOP = ["the","a","an","for","of","to","in","on","my","is","are","what","whats","where","how","do","does","i","find",
        "me","show","get","see","can","need","want","give","please","and","or","with","from","this","that","it","its",
        "you","be","am","we","our","us","there","any","at","as","by","s","t","was","were","has","have","had","about"]

# ---------------- link_terms: inverted index ----------------
rows = []
for lid, al in ALIASES.items():
    for a in al: rows.append((lid, a.lower(), "alias", 3.0))
alias_sql = ",".join(f"({q(l)},{q(t)},{q(ty)},{w})" for l, t, ty, w in rows)

finder.sql(f"""CREATE OR REPLACE TABLE {S}.link_terms_raw (link_id STRING, term STRING, term_type STRING, base_weight DOUBLE)""")
finder.sql(f"INSERT INTO {S}.link_terms_raw VALUES {alias_sql}")

STOP_ARR = "array(" + ",".join(q(w) for w in STOP) + ")"
finder.sql(f"""INSERT INTO {S}.link_terms_raw
-- curated keywords (phrases kept whole)
SELECT link_id, lower(trim(kw)) AS term, 'keyword', 2.0
FROM {S}.navigation_links LATERAL VIEW explode(keywords) k AS kw
WHERE length(trim(kw)) > 1
UNION ALL
-- leading phrase of the description ("title"), tokenised
SELECT link_id, tok, 'title', 1.2 FROM (
  SELECT link_id, explode(filter(split(regexp_replace(lower(regexp_extract(description, '^([^:.]{{6,60}})', 1)), '[^a-z0-9]+', ' '), ' '),
         x -> length(x) > 1 AND NOT array_contains({STOP_ARR}, x))) AS tok
  FROM {S}.navigation_links)
UNION ALL
-- remaining description body, tokenised (weak signal)
SELECT link_id, tok, 'desc', 0.35 FROM (
  SELECT link_id, explode(filter(split(regexp_replace(lower(description), '[^a-z0-9]+', ' '), ' '),
         x -> length(x) > 2 AND NOT array_contains({STOP_ARR}, x))) AS tok
  FROM {S}.navigation_links)
UNION ALL
SELECT link_id, lower(category), 'category', 0.5 FROM {S}.navigation_links""")

# collapse duplicates (keep strongest signal per term+link), then IDF-weight
finder.sql(f"""CREATE OR REPLACE TABLE {S}.link_terms
COMMENT 'Inverted index: term -> link. weight = base signal strength x IDF. Rebuilt from navigation_links; no embeddings.' AS
WITH best AS (
  SELECT link_id, term, max(base_weight) AS base_weight,
         max_by(term_type, base_weight) AS term_type
  FROM {S}.link_terms_raw GROUP BY link_id, term
),
df AS (SELECT term, count(DISTINCT link_id) AS doc_freq FROM best GROUP BY term),
n AS (SELECT count(*) AS n_links FROM {S}.navigation_links)
SELECT b.link_id, b.term, b.term_type, b.base_weight, d.doc_freq,
       size(split(b.term, ' ')) AS n_words,
       round(b.base_weight * ln(1 + n.n_links / d.doc_freq), 4) AS weight
FROM best b JOIN df d ON d.term = b.term CROSS JOIN n""")
finder.sql(f"DROP TABLE {S}.link_terms_raw")

print("link_terms :", finder.sql(f"SELECT count(*), count(DISTINCT term), count(DISTINCT link_id) FROM {S}.link_terms"))
print("sample     :", finder.sql(f"SELECT term, term_type, weight FROM {S}.link_terms WHERE link_id='L058' ORDER BY weight DESC LIMIT 6"))
