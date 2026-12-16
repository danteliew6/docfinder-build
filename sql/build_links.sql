-- Follow-up handler: rebuild links already shown, against whatever parameters the new message names.
-- Same parameter-agnostic resolution as find_links_v2, without the retrieval step.
CREATE OR REPLACE FUNCTION {S}.build_links(
  link_ids ARRAY<STRING> COMMENT "Links already shown to the user, to be rebuilt for newly named parameters.",
  query_text STRING COMMENT "The follow-up message, e.g. 'what about vessel V0010' or 'and at Singapore' - entity recognition runs on it.",
  ctx_params STRING DEFAULT NULL COMMENT "Parameters from earlier in the conversation, as a JSON object: '{\"vesselId\":\"V0006\"}'. Used for anything the follow-up does not name."
)
RETURNS TABLE (link_id STRING, title STRING, description STRING, category STRING, url STRING, status STRING,
               confidence DOUBLE, matched_terms ARRAY<STRING>, resolved_params MAP<STRING,STRING>,
               resolved_labels MAP<STRING,STRING>, missing_params ARRAY<STRING>, note STRING)
COMMENT "Rebuilds already-identified links for newly named parameters. Used for follow-ups like 'what about vessel V0010' where the topic is unchanged but a parameter moved."
RETURN
WITH
norm AS (
  SELECT concat(" ", regexp_replace(lower(query_text), "[^a-z0-9]+", " "), " ") AS q,
         split(trim(regexp_replace(lower(query_text), "[^a-z0-9-]+", " ")), " ") AS t
),
cfg AS (SELECT * FROM {S}.param_config),
ent AS (
  SELECT e.param_name, e.canonical_value, e.label, e.alias,
         row_number() OVER (PARTITION BY e.param_name
                            ORDER BY length(e.alias) DESC, e.precision_rank DESC) AS r
  FROM {S}.param_entities e CROSS JOIN norm n
  WHERE instr(n.q, concat(" ", e.alias, " ")) > 0
),
ent_best AS (SELECT param_name, canonical_value, label, alias FROM ent WHERE r = 1),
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
lit AS (
  SELECT param_name,
         CASE value_case WHEN "upper" THEN upper(tok) WHEN "lower" THEN lower(tok) ELSE tok END
           AS canonical_value
  FROM cand WHERE r = 1
),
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
  SELECT param_name, canonical_value, label, CAST(NULL AS STRING) AS flag FROM ent_best
  UNION ALL SELECT param_name, canonical_value, CAST(NULL AS STRING), "unverified" FROM lit
  UNION ALL SELECT param_name, canonical_value, label, "carried" FROM ctxp
),
base_map AS (SELECT map_from_entries(collect_list(struct(param_name, canonical_value))) AS m FROM base),
der AS (
  SELECT pd.param_name, pd.value AS canonical_value, CAST(NULL AS STRING) AS label,
         concat("derived:", pd.basis) AS flag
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
prompts AS (SELECT map_from_entries(collect_list(struct(param_name, prompt_text))) AS p FROM cfg),
j AS (
  SELECT n.link_id, n.title, n.description, n.category, n.url AS base_url, n.parameters,
         filter(n.parameters, p -> res.m[p] IS NULL) AS missing,
         res.m, res.lbl, res.det, array_position(link_ids, n.link_id) AS rnk
  FROM {S}.navigation_links n CROSS JOIN res
  WHERE array_contains(link_ids, n.link_id)
)
SELECT j.link_id, j.title, j.description, j.category,
  CASE WHEN size(j.missing) > 0 THEN NULL
       WHEN size(j.parameters) = 0 THEN j.base_url
       ELSE concat(j.base_url, "?", array_join(
            transform(j.parameters, p -> concat(p, "=", url_encode(j.m[p]))), "&")) END AS url,
  CASE WHEN size(j.missing) > 0
       THEN concat("needs_input: ", array_join(transform(j.missing, p -> coalesce(pr.p[p], p)), "; "))
       ELSE "ready" END AS status,
  CAST(NULL AS DOUBLE) AS confidence, array("carried over") AS matched_terms,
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
FROM j CROSS JOIN prompts pr
ORDER BY j.rnk
