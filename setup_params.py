"""Generic parameter layer: param_config + param_entities + param_derived.

This replaces the hardcoded vessel/voyage logic that used to live inside the SQL functions.
Adding a parameter domain is now a DATA change (rows in these three tables), not a code change.

  param_config    one row per parameter: how to spot it in a sentence, how a bare literal looks,
                  what it depends on, and what to ask for when it is missing.
  param_entities  surface alias -> canonical value, for every domain. Drives entity recognition.
  param_derived   materialised defaults for dependent parameters, keyed on the parent's value.
                  (e.g. "the latest voyage for vessel V0006")

Second domain proved here: portCode - a geographic entity, different source table, different
value shape (UN/LOCODE, 5 alpha) and no bare-literal fallback at all.
"""
from brand import BRAND, PORTAL
import dbconn as finder

S = finder.SCHEMA
q = lambda s: "'" + str(s).replace("'", "''") + "'"
arr = lambda xs: "array(" + ",".join(q(x) for x in xs) + ")"

# --------------------------------------------------------------- ports (new source dataset)
PORTS = [
    # locode,  name,              country,         aliases
    ("SGSIN", "Singapore",        "Singapore",     ["spore"]),
    ("NLRTM", "Rotterdam",        "Netherlands",   ["rtm", "europoort"]),
    ("BEANR", "Antwerp",          "Belgium",       ["antwerpen"]),
    ("USHOU", "Houston",          "United States", []),
    ("USCRP", "Corpus Christi",   "United States", ["corpus"]),
    ("AEFJR", "Fujairah",         "UAE",           ["fjr"]),
    ("AEJEA", "Jebel Ali",        "UAE",           ["jebelali"]),
    ("SARTA", "Ras Tanura",       "Saudi Arabia",  ["rastanura"]),
    ("EGPSD", "Port Said",        "Egypt",         []),
    ("ZADUR", "Durban",           "South Africa",  []),
    ("INSIK", "Sikka",            "India",         []),
    ("INBOM", "Mumbai",           "India",         ["bombay"]),
    ("KRYOS", "Yeosu",            "South Korea",   []),
    ("CNSHA", "Shanghai",         "China",         []),
    ("JPCHB", "Chiba",            "Japan",         []),
    ("GBSOU", "Southampton",      "United Kingdom", []),
    ("ESALG", "Algeciras",        "Spain",         []),
    ("MYPKG", "Port Klang",       "Malaysia",      ["klang"]),
    ("OMSOH", "Sohar",            "Oman",          []),
    ("KWMAA", "Mina Al Ahmadi",   "Kuwait",        ["ahmadi"]),
]
finder.sql(f"""CREATE OR REPLACE TABLE {S}.ports (
  port_code STRING, port_name STRING, country STRING, aliases ARRAY<STRING>)
COMMENT 'Port master data (UN/LOCODE). Source dataset for the portCode parameter domain.'""")
finder.sql(f"INSERT INTO {S}.ports VALUES " + ",".join(
    f"({q(c)},{q(n)},{q(ct)},{arr(al)})" for c, n, ct, al in PORTS))

# --------------------------------------------------------------- param_config
# trigger_words  : regex alternation; a bare literal is only believed near one of these words
# value_pattern  : regex a bare token must match to be accepted as a value. NULL = dictionary only.
# requires_trigger: FALSE when value_pattern is self-identifying (e.g. VOY-2026-0018)
CONFIG = [
    # param_name, label,    trigger_words,
    #   value_pattern, requires_trigger, value_case, depends_on, prompt_text, entity_source
    ("vesselId", "vessel", "vessel|vessels|ship|ships|imo|mv|vsl",
     "^(v[0-9]{3,}|[0-9]{2,})$", True, "upper", None,
     "which vessel? give an id, IMO or name", f"{S}.vessels"),
    ("portCode", "port", "port|ports|terminal|berth|anchorage|locode|calling",
     None, True, "upper", None,
     "which port? give a name or UN/LOCODE", f"{S}.ports"),
    ("voyageId", "voyage", "voyage|voyages|leg|trip|itinerary",
     "^voy-[0-9]{4}-[0-9]{4}$", False, "upper", "vesselId",
     "which voyage?", f"{S}.voyages"),
]
finder.sql(f"""CREATE OR REPLACE TABLE {S}.param_config (
  param_name STRING, label STRING, trigger_words STRING, value_pattern STRING,
  requires_trigger BOOLEAN, value_case STRING, depends_on STRING, prompt_text STRING, entity_source STRING)
COMMENT 'Per-parameter recognition rules. The link functions read this instead of hardcoding parameter names.'""")
finder.sql(f"INSERT INTO {S}.param_config VALUES " + ",".join(
    f"({q(p)},{q(l)},{q(t)},{'NULL' if v is None else q(v)},{str(rt).upper()},{q(vc)},"
    f"{'NULL' if d is None else q(d)},{q(pr)},{q(src)})" for p, l, t, v, rt, vc, d, pr, src in CONFIG))

# --------------------------------------------------------------- new links for the port domain
# L058 deliberately needs TWO parameters from TWO unrelated domains, resolved from one sentence.
LINKS = [
    ("L054", "ports/schedule", ["portCode"], "Port Call Schedule",
     "Scheduled and historical port calls at the port, with ETA, ETB, ETD and the appointed agent.",
     ["port call schedule", "port calls", "ETA", "ETB", "berthing"], "Port Operations"),
    ("L055", "ports/restrictions", ["portCode"], "Port Restrictions And Local Requirements",
     "Local restrictions for the port: draft and LOA limits, pilotage and tug rules, night navigation, "
     "ballast water and bunkering restrictions.",
     ["port restrictions", "draft limit", "LOA limit", "pilotage", "night navigation"], "Port Operations"),
    ("L056", "ports/agency", ["portCode"], "Port Agency Contacts",
     "Appointed agency and husbandry contacts for the port, with 24-hour numbers and escalation path.",
     ["port agent", "port agency", "husbandry", "agent contact"], "Port Operations"),
    ("L057", "ports/da-benchmark", ["portCode"], "Port Disbursement Account Benchmark",
     "Disbursement account benchmark for the port: historical DA by cost head against the fleet average.",
     ["disbursement account", "port costs", "port charges", "DA benchmark"], "Finance"),
    ("L058", "ports/checklist", ["vesselId", "portCode"], "Port Call Checklist",
     "Pre-arrival checklist for a specific vessel at a specific port, combining the vessel's certificate "
     "status with that port's local requirements.",
     ["port call checklist", "pre-arrival checklist", "arrival checklist"], "Port Operations"),
]
# L032 was a static, parameterless "Port restrictions" page; L055 supersedes it per-port.
# Leaving both in would split the term index across two links for the same intent.
finder.sql(f"DELETE FROM {S}.navigation_links WHERE link_id IN ('L032','L054','L055','L056','L057','L058')")
finder.sql(f"INSERT INTO {S}.navigation_links (link_id, url, description, parameters, url_template, keywords, category, title) VALUES " +
           ",".join(
               f"({q(lid)},{q(PORTAL + '/' + path)},{q(desc)},{arr(params)},"
               f"{q(PORTAL + '/' + path + '?' + '&'.join(params))},{arr(kw)},{q(cat)},{q(title)})"
               for lid, path, params, title, desc, kw, cat in LINKS))

# --------------------------------------------------------------- param_entities (all domains)
# Aliases are stored already normalised the same way the query text is (lowercase, every run of
# non-alphanumerics collapsed to a single space). Without this, a punctuated id such as
# VOY-2026-0018 becomes "voy 2026 0018" in the query and never matches a hyphenated alias.
# When the data is branded ("<Brand> Gulf Star"), people say the short name - so index that too.
# Unbranded data has no prefix to strip, and this union is omitted entirely.
SHORT_NAME_ALIAS = ("" if not BRAND else f"""
UNION ALL SELECT 'vesselId', vessel_id,
       lower(regexp_replace(vessel_name, '(?i)^{BRAND} ', '')), 'name_short',
       concat(vessel_name, ' (IMO ', imo, ')'), 1.0
FROM {S}.vessels WHERE vessel_name RLIKE '(?i)^{BRAND} '""")

finder.sql(f"""CREATE OR REPLACE TABLE {S}.param_entities
COMMENT 'Entity dictionary: normalised surface alias -> canonical parameter value, for every parameter domain. Deterministic recognition, no LLM and no embeddings.' AS
SELECT param_name, canonical_value, alias, min(alias_type) AS alias_type,
       min(label) AS label, max(precision_rank) AS precision_rank
FROM (
  SELECT param_name, canonical_value,
         trim(regexp_replace(lower(alias), '[^a-z0-9]+', ' ')) AS alias,
         alias_type, label, precision_rank
  FROM (
-- vesselId
  SELECT 'vesselId' AS param_name, vessel_id AS canonical_value, lower(vessel_id) AS alias,
         'id' AS alias_type, concat(vessel_name, ' (IMO ', imo, ')') AS label, 3.0 AS precision_rank
  FROM {S}.vessels
UNION ALL SELECT 'vesselId', vessel_id, imo, 'imo', concat(vessel_name, ' (IMO ', imo, ')'), 3.0 FROM {S}.vessels
UNION ALL SELECT 'vesselId', vessel_id, lower(vessel_name), 'name', concat(vessel_name, ' (IMO ', imo, ')'), 2.0 FROM {S}.vessels
{SHORT_NAME_ALIAS}
-- portCode
UNION ALL SELECT 'portCode', port_code, lower(port_code), 'locode', concat(port_name, ', ', country), 3.0 FROM {S}.ports
UNION ALL SELECT 'portCode', port_code, lower(port_name), 'name', concat(port_name, ', ', country), 2.0 FROM {S}.ports
UNION ALL SELECT 'portCode', port_code, lower(a), 'alias', concat(port_name, ', ', country), 1.0
       FROM {S}.ports LATERAL VIEW explode(aliases) x AS a
-- voyageId
UNION ALL SELECT 'voyageId', voyage_id, lower(voyage_id), 'id',
       concat(voyage_id, ' (', load_port, ' to ', discharge_port, ')'), 3.0 FROM {S}.voyages
  )
) WHERE length(alias) > 1
GROUP BY param_name, canonical_value, alias""")

# --------------------------------------------------------------- param_derived
# Dependent-parameter defaults, materialised so resolution stays a pure join.
# This is what replaced the voyages-specific "latest voyage" CTE inside the function.
finder.sql(f"""CREATE OR REPLACE TABLE {S}.param_derived
COMMENT 'Materialised defaults for dependent parameters, keyed on the parent parameter value. Refreshed with the index.' AS
SELECT 'voyageId' AS param_name, 'vesselId' AS parent_param, vessel_id AS parent_value,
       voyage_id AS value, 'latest voyage by departure date' AS basis
FROM (SELECT vessel_id, voyage_id, row_number() OVER (PARTITION BY vessel_id ORDER BY departure_date DESC) AS r
      FROM {S}.voyages) WHERE r = 1""")

for t, qy in [("ports", "SELECT count(*) n FROM {S}.ports"),
              ("param_config", "SELECT param_name, depends_on, value_pattern FROM {S}.param_config"),
              ("param_entities", "SELECT param_name, count(*) aliases, count(DISTINCT canonical_value) vals "
                                 "FROM {S}.param_entities GROUP BY param_name ORDER BY param_name"),
              ("param_derived", "SELECT count(*) n FROM {S}.param_derived"),
              ("links", "SELECT count(*) n FROM {S}.navigation_links")]:
    print(f"{t:15}", finder.sql(qy.replace("{S}", S)))
