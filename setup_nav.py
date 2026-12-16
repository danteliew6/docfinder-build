"""Rebuild the link catalog in the customer's shape (url, description, parameters, url_template, keywords) + voyages."""
import random, re, time, json
from datetime import date, timedelta
from brand import BRAND, PORTAL, branded
import dbconn as finder

random.seed(11)
S = finder.SCHEMA
B = PORTAL
sql = finder.sql
q = lambda s: "'" + str(s).replace("'", "''") + "'"
arr = lambda xs: "array(" + ",".join(q(x) for x in xs) + ")"

# ---- voyages (source dataset for voyageId; Genie target) ----
ports = ["Fujairah", "Singapore", "Rotterdam", "Houston", "Ras Tanura", "Jebel Ali", "Antwerp", "Yeosu", "Mumbai", "Sikka", "Port Said", "Durban"]
cargos = ["Gasoil", "Naphtha", "Jet A-1", "Methanol", "Vegetable Oil", "Crude Oil", "Fuel Oil", "LPG", "Ethanol", "Caustic Soda"]
vids = [r[0] for r in sql(f"SELECT vessel_id FROM {S}.vessels ORDER BY 1")]
rows, n = [], 0
for v in vids:
    d = date(2026, 1, 1) + timedelta(days=random.randint(0, 20))
    for k in range(3):
        n += 1; lp, dp = random.sample(ports, 2); dep = d; d = d + timedelta(days=random.randint(25, 55))
        st = "Completed" if k < 2 else random.choice(["In progress", "In progress", "Planned"])
        rows.append(f"({q(f'VOY-2026-{n:04d}')},{q(v)},{q(lp)},{q(dp)},{q(random.choice(cargos))},DATE'{dep}',{q(st)})")
sql(f"CREATE OR REPLACE TABLE {S}.voyages (voyage_id STRING COMMENT 'Voyage identifier, format VOY-YYYY-NNNN', vessel_id STRING COMMENT 'FK to vessels.vessel_id', "
    "load_port STRING COMMENT 'Port where cargo is loaded', discharge_port STRING COMMENT 'Port where cargo is discharged', cargo STRING, "
    "departure_date DATE COMMENT 'Departure from load port', status STRING COMMENT 'Completed | In progress | Planned') COMMENT 'Voyages per vessel'")
sql(f"INSERT INTO {S}.voyages VALUES {','.join(rows)}")
sql(f"COMMENT ON TABLE {S}.vessels IS 'Vessel master: vessel_id is the vesselId used in portal URLs; imo is the 7-digit IMO number'")

# ---- navigation_links in the customer's shape ----
old = sql(f"SELECT link_id, description, to_json(keywords), url_template, to_json(required_params), category FROM {S}.doc_links WHERE is_active ORDER BY link_id")
links = []
for lid, desc, kw, tpl, req, cat in old:
    base = re.sub(r"/\{\w+\}", "", re.sub(r"\?.*$", "", tpl))
    links.append((lid, base, desc, ["vesselId"] if json.loads(req) else [], json.loads(kw), cat))
extra = [
 ("Vessel information summary: particulars, current status, flag, class society, manager, fleet and ownership details for a vessel.", f"{B}/vessel", ["vesselId"],
  ["vessel information", "vessel details", "vessel profile", "my vessel", "ship info", "particulars", "vessel summary"], "Technical"),
 ("Voyage details for a specific voyage of a vessel: itinerary, load and discharge ports, cargo, ETA and status.", f"{B}/ops/voyage", ["vesselId", "voyageId"],
  ["voyage", "voyage details", "itinerary", "ETA", "load port", "discharge port", "current voyage", "last voyage"], "Operations"),
 ("Statement of Facts and laytime calculation for a voyage, including NOR, hoses connected/disconnected and delays.", f"{B}/commercial/sof", ["voyageId"],
  ["statement of facts", "SOF", "laytime", "NOR", "demurrage", "voyage timesheet"], "Commercial & Vetting"),
 ("Cargo documents for a voyage: bills of lading, cargo manifest, certificates of quality and quantity.", f"{B}/ops/voyage/cargo-documents", ["voyageId"],
  ["bill of lading", "BL", "cargo manifest", "certificate of quality", "cargo documents", "COQ"], "Operations"),
]
for i, (d, u, p, k, c) in enumerate(extra, 1): links.append((f"L{49+i:03d}", u, d, p, k, c))
vals = []
for lid, url, desc, params, kw, cat in links:
    tpl = url + ("?" + "&".join(params) if params else "")
    vals.append(f"({q(lid)},{q(url)},{q(desc)},{arr(params)},{q(tpl)},{arr(kw)},{q(cat)})")
sql(f"CREATE OR REPLACE TABLE {S}.navigation_links (link_id STRING COMMENT 'Surrogate key (added for the vector index)', url STRING COMMENT 'Base URL', "
    "description STRING, parameters ARRAY<STRING> COMMENT 'Query-string keys the URL needs', url_template STRING COMMENT 'url + ?key1&key2 (keys only, no values)', "
    "keywords ARRAY<STRING>, category STRING) COMMENT 'Navigation links in the customer link-registry shape' TBLPROPERTIES (delta.enableChangeDataFeed = true)")
sql(f"INSERT INTO {S}.navigation_links VALUES {','.join(vals)}")
sql(f"""CREATE OR REPLACE TABLE {S}.navigation_links_search TBLPROPERTIES (delta.enableChangeDataFeed = true) AS
SELECT link_id, category, description, concat_ws(', ', keywords) AS keywords_text, concat_ws(', ', parameters) AS parameters_text,
 concat_ws('. ', description, concat('Keywords: ', concat_ws(', ', keywords)), concat('Category: ', category)) AS search_text FROM {S}.navigation_links""")

# ---- parameter definitions (Tier 1 resolvers; Genie fallback configured later) ----
sql(f"""CREATE OR REPLACE TABLE {S}.parameter_definitions (param_name STRING COMMENT 'Matches navigation_links.parameters', description STRING,
 value_pattern STRING COMMENT 'Regex a literal value must match', depends_on ARRAY<STRING>, resolver_sql STRING COMMENT 'Named-param SQL returning (value,label); :hint plus any depends_on param',
 sql_hint_pattern STRING COMMENT 'If the user hint matches this regex the SQL resolver is used, otherwise Genie', validate_sql STRING COMMENT 'SELECT 1 ... WHERE x = :value to verify a literal exists',
 genie_space_id STRING, genie_question STRING)""")
sql(f"""INSERT INTO {S}.parameter_definitions VALUES
('vesselId','Unique vessel identifier used by the portal, e.g. V0006 or 123',  '^[A-Za-z0-9_-]{{1,20}}$', array(),
 'SELECT vessel_id AS value, concat(vessel_name,'' (IMO '',imo,'')'') AS label FROM {S}.vessels WHERE vessel_id = :hint OR imo = :hint OR lower(vessel_name) = lower(:hint) OR lower(vessel_name) LIKE concat(''%'',lower(:hint),''%'') ORDER BY (lower(vessel_name)=lower(:hint)) DESC LIMIT 6',
 '.+', 'SELECT 1 FROM {S}.vessels WHERE vessel_id = :value', NULL, 'What is the vessel_id of the vessel described as: {{hint}}? Return vessel_id and vessel_name.'),
('voyageId','Voyage identifier, format VOY-YYYY-NNNN', '^VOY-\\\\d{{4}}-\\\\d{{4}}$', array('vesselId'),
 'SELECT voyage_id AS value, concat(load_port,'' -> '',discharge_port,'' ('',status,'', dep. '',departure_date,'')'') AS label FROM {S}.voyages WHERE vessel_id = :vesselId ORDER BY departure_date DESC LIMIT 1',
 '^(latest|current|last|recent|active|ongoing|present)?$', 'SELECT 1 FROM {S}.voyages WHERE voyage_id = :value', NULL,
 'For vessel_id {{vesselId}}, which voyage matches: {{hint}}? Return voyage_id plus load_port, discharge_port, departure_date and status.')""")
print(sql(f"SELECT count(*) FROM {S}.voyages")[0], sql(f"SELECT count(*) FROM {S}.navigation_links")[0], sql(f"SELECT param_name, value_pattern FROM {S}.parameter_definitions"))


# --------------------------------------------------------------- title column
# A real title column, rather than deriving one per query: initcap() mangled acronyms
# ("Stcw Certificat"), so the default keeps the original casing and only capitalises the
# first letter. The 20 highest-traffic links get a hand-written title.
TITLES = {
 "L050": "Vessel information summary", "L034": "Crew list & certificates", "L035": "Crew change planning",
 "L006": "Port State Control history", "L007": "Vetting & SIRE 2.0 reports",
 "L011": "Class certificates & survey status", "L012": "Statutory (flag) certificates",
 "L014": "Drydock specification & planning", "L016": "Planned maintenance (PMS) jobs",
 "L017": "Defect list & open repairs", "L019": "Engine performance reports",
 "L024": "CII rating & attained values", "L025": "EU ETS emissions & allowances",
 "L026": "Bunker & fuel consumption reports", "L039": "Purchase requisition process",
 "L043": "IT service desk & connectivity", "L044": "Cyber security policy", "L051": "Voyage details",
 "L052": "Statement of Facts & laytime", "L053": "Cargo documents (B/L, manifest)",
}
try:
    sql(f"ALTER TABLE {S}.navigation_links ADD COLUMNS (title STRING COMMENT 'Human-facing link title shown to users')")
except RuntimeError as e:
    if "already exists" not in str(e).lower():
        raise
sql(f"""UPDATE {S}.navigation_links SET title = concat(
  upper(substr(trim(regexp_extract(description, '^([^:.,]{{6,58}})', 1)), 1, 1)),
  substr(trim(regexp_extract(description, '^([^:.,]{{6,58}})', 1)), 2))""")
for lid, title in TITLES.items():
    sql(f"UPDATE {S}.navigation_links SET title = {q(title)} WHERE link_id = {q(lid)}")
print("titles set:", sql(f"SELECT count(*) FROM {S}.navigation_links WHERE title IS NOT NULL"))
