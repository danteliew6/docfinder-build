-- Acme document finder: link retrieval + parameter resolution + URL construction, in one SQL call.
--
-- Fully parameter-agnostic. No parameter name (vesselId, portCode, voyageId, ...) appears anywhere
-- below: recognition rules come from param_config, values from param_entities, dependent defaults
-- from param_derived. Adding a domain is a data change, not a code change.
CREATE OR REPLACE FUNCTION {S}.find_links_v2(
  query_text STRING COMMENT "The user's request, passed through verbatim (e.g. 'crew list for Gulf Star', 'port restrictions at Rotterdam', 'my vessel information, the id is 123'). Do NOT pre-extract entities or strip words - this function does its own entity recognition.",
  ctx_params STRING DEFAULT NULL COMMENT "Parameters already established earlier in the conversation, as a JSON object: '{\"vesselId\":\"V0006\"}' or '{\"portCode\":\"SGSIN\",\"vesselId\":\"V0006\"}'. Any parameter name in param_config is valid. Used only for parameters the current message does not name. Pass NULL if none."
)
RETURNS TABLE (link_id STRING, title STRING, description STRING, category STRING, url STRING, status STRING,
               confidence DOUBLE, matched_terms ARRAY<STRING>, resolved_params MAP<STRING,STRING>,
               resolved_labels MAP<STRING,STRING>, missing_params ARRAY<STRING>, note STRING)
COMMENT "Finds Acme portal links by deterministic pattern matching over a curated term index, resolves whatever parameters the matched links need from an entity dictionary, and builds the final URL. ALWAYS use this for any request for a link, page, document, policy, process, or for a record's information/details/profile. Pass the user's words straight through. Never write URLs yourself: copy the url column. status=ready means the url is complete. confidence below 4 means the match is weak - say so rather than asserting it."
RETURN
WITH
norm AS (
  SELECT concat(" ", regexp_replace(lower(query_text), "[^a-z0-9]+", " "), " ") AS q,
         -- separate tokenisation that keeps hyphens, so punctuated ids survive (VOY-2026-0018)
         split(trim(regexp_replace(lower(query_text), "[^a-z0-9-]+", " ")), " ") AS t
),
cfg AS (SELECT * FROM {S}.param_config),

-- 1. entity recognition across every parameter domain at once; longest alias wins within each
ent AS (
  SELECT e.param_name, e.canonical_value, e.label, e.alias,
         row_number() OVER (PARTITION BY e.param_name
                            ORDER BY length(e.alias) DESC, e.precision_rank DESC) AS r
  FROM {S}.param_entities e CROSS JOIN norm n
  WHERE instr(n.q, concat(" ", e.alias, " ")) > 0
),
ent_best AS (SELECT param_name, canonical_value, label, alias FROM ent WHERE r = 1),

-- 2. bare literals the dictionary does not know - only for parameters whose config allows them,
--    only near that parameter's own trigger words, and never a word the term index already knows
cand AS (
  SELECT c.param_name, c.tok, c.value_case,
         row_number() OVER (PARTITION BY c.param_name ORDER BY c.tok) AS r
  FROM (
    SELECT cfg.param_name, cfg.value_case,
           explode(filter(n.t, x -> x RLIKE cfg.value_pattern
                                AND NOT x RLIKE concat("^(", cfg.trigger_words, ")$"))) AS tok
    FROM cfg CROSS JOIN norm n
    WHERE cfg.value_pattern IS NOT NULL
      AND (NOT cfg.requires_trigger OR n.q RLIKE concat(" (", cfg.trigger_words, ") "))
  ) c
  LEFT JOIN ent_best eb ON eb.param_name = c.param_name
  LEFT JOIN (SELECT DISTINCT term FROM {S}.link_terms WHERE n_words = 1) kt ON kt.term = c.tok
  WHERE eb.canonical_value IS NULL AND kt.term IS NULL
),
-- the token was lowercased for matching; put it back into the parameter's canonical casing
lit AS (
  SELECT param_name,
         CASE value_case WHEN "upper" THEN upper(tok) WHEN "lower" THEN lower(tok) ELSE tok END
           AS canonical_value
  FROM cand WHERE r = 1
),

-- 3. parameters carried from earlier in the conversation, for anything the message does not name
labels AS (SELECT DISTINCT param_name, canonical_value, label FROM {S}.param_entities),
ctxp AS (
  SELECT x.k AS param_name, x.v AS canonical_value, lb.label
  -- a JSON object rather than a MAP: Genie's certified-answer registration rejects MAP arguments
  FROM (SELECT explode(from_json(
          CASE WHEN upper(trim(coalesce(ctx_params, ""))) IN ("NULL", "NONE", "") THEN NULL ELSE ctx_params END,
          "map<string,string>")) AS (k, v)) x
  LEFT JOIN ent_best eb ON eb.param_name = x.k
  LEFT JOIN lit l ON l.param_name = x.k
  LEFT JOIN labels lb ON lb.param_name = x.k AND lb.canonical_value = x.v
  WHERE eb.canonical_value IS NULL AND l.canonical_value IS NULL
    AND x.v IS NOT NULL AND upper(trim(x.v)) NOT IN ("NULL", "NONE", "")
),
base AS (
  SELECT param_name, canonical_value, label, alias, CAST(NULL AS STRING) AS flag FROM ent_best
  UNION ALL SELECT param_name, canonical_value, CAST(NULL AS STRING), CAST(NULL AS STRING), "unverified" FROM lit
  UNION ALL SELECT param_name, canonical_value, label, CAST(NULL AS STRING), "carried" FROM ctxp
),

-- 4. dependent parameters: materialised defaults, looked up by the parent's resolved value
base_map AS (SELECT map_from_entries(collect_list(struct(param_name, canonical_value))) AS m FROM base),
der AS (
  SELECT pd.param_name, pd.value AS canonical_value, CAST(NULL AS STRING) AS label,
         CAST(NULL AS STRING) AS alias, concat("derived:", pd.basis) AS flag
  FROM {S}.param_derived pd CROSS JOIN base_map bm
  LEFT JOIN base b ON b.param_name = pd.param_name
  WHERE b.param_name IS NULL AND bm.m[pd.parent_param] = pd.parent_value
),
allp AS (SELECT * FROM base UNION ALL SELECT * FROM der),
res AS (
  SELECT map_from_entries(collect_list(struct(param_name, canonical_value))) AS m,
         map_from_entries(collect_list(struct(param_name, coalesce(label, canonical_value)))) AS lbl,
         array_agg(struct(param_name, canonical_value, label, flag)) AS det
  FROM allp
),

-- 5. strip every recognised entity surface form, then score the remainder against the term index
aliases AS (SELECT collect_list(alias) AS al FROM base WHERE alias IS NOT NULL),
residual AS (
  SELECT aggregate(a.al, n.q, (acc, x) -> replace(acc, concat(" ", x, " "), " ")) AS q
  FROM norm n CROSS JOIN aliases a
),
toks AS (SELECT q, split(trim(q), " ") AS t FROM residual),
hits AS (
  SELECT lt.link_id,
         round(sum(CASE WHEN lt.term_type IN ("alias","keyword","title") THEN lt.weight ELSE 0 END), 3) AS strong,
         round(sum(lt.weight), 3) AS total,
         array_agg(lt.term) AS terms
  FROM {S}.link_terms lt CROSS JOIN toks
  WHERE (lt.n_words = 1 AND array_contains(toks.t, lt.term))
     OR (lt.n_words > 1 AND instr(toks.q, concat(" ", lt.term, " ")) > 0)
  GROUP BY lt.link_id
),
ranked AS (SELECT *, row_number() OVER (ORDER BY strong DESC, total DESC) AS rnk FROM hits),
prompts AS (SELECT map_from_entries(collect_list(struct(param_name, prompt_text))) AS p FROM cfg),

-- 6. join the links, work out what each one still needs, and build the URL from its own parameter list
j AS (
  SELECT r.link_id, r.strong, r.total, r.terms, r.rnk, n.title, n.description, n.category,
         n.url AS base_url, n.parameters,
         filter(n.parameters, p -> res.m[p] IS NULL) AS missing,
         res.m, res.lbl, res.det
  FROM ranked r JOIN {S}.navigation_links n ON n.link_id = r.link_id CROSS JOIN res
  WHERE r.rnk <= 5
),
top AS (SELECT max(strong) AS best FROM j)
SELECT j.link_id, j.title, j.description, j.category,
  CASE WHEN size(j.missing) > 0 THEN NULL
       WHEN size(j.parameters) = 0 THEN j.base_url
       ELSE concat(j.base_url, "?", array_join(
            transform(j.parameters, p -> concat(p, "=", url_encode(j.m[p]))), "&")) END AS url,
  CASE WHEN size(j.missing) > 0
       THEN concat("needs_input: ", array_join(transform(j.missing, p -> coalesce(pr.p[p], p)), "; "))
       ELSE "ready" END AS status,
  j.strong AS confidence, j.terms AS matched_terms,
  map_filter(j.m,   (k, v) -> array_contains(j.parameters, k)) AS resolved_params,
  map_filter(j.lbl, (k, v) -> array_contains(j.parameters, k)) AS resolved_labels,
  j.missing AS missing_params,
  array_join(transform(
    filter(j.det, d -> d.flag IS NOT NULL AND array_contains(j.parameters, d.param_name)),
    d -> CASE WHEN d.flag = "unverified"
                THEN concat(d.param_name, " ", d.canonical_value, " is not in master data - please double-check")
              WHEN d.flag = "carried"
                THEN concat("using ", coalesce(d.label, d.canonical_value), " from earlier in the conversation")
              ELSE concat(d.param_name, " defaulted to ", d.canonical_value,
                          " (", replace(d.flag, "derived:", ""), ")") END), "; ") AS note
FROM j CROSS JOIN top CROSS JOIN prompts pr
WHERE j.strong >= greatest(3.0, 0.2 * top.best) AND j.rnk <= 3
ORDER BY j.rnk
