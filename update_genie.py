"""Patch the Genie space for the generic parameter layer: add ports, fix the new map argument."""
import os, json, subprocess, sys, pathlib

SPACE = os.environ["DOCFINDER_GENIE_SPACE"]
PROFILE = os.environ["DATABRICKS_CONFIG_PROFILE"]   # never auto-selected
S = os.environ.get("DOCFINDER_SCHEMA", "main.docfinder")
p = pathlib.Path("genie_agent_v3.json")
d = json.loads(p.read_text())

# 1. ports becomes a queryable data source for genuine port data questions
tables = d["data_sources"]["tables"]
tables = [t for t in tables if not t["identifier"].endswith(".ports")]
tables.append({
    "identifier": f"{S}.ports",
    "column_configs": sorted([  # Genie requires column_configs sorted by column_name
        {"column_name": "country", "enable_entity_matching": True},
        {"column_name": "port_code", "description": ["5-character UN/LOCODE, the portCode used in portal URLs"],
         "synonyms": ["LOCODE", "UN/LOCODE", "port code"]},
        {"column_name": "port_name", "enable_entity_matching": True, "enable_format_assistance": True,
         "synonyms": ["port", "terminal"]},
    ], key=lambda c: c["column_name"]),
})
d["data_sources"]["tables"] = sorted(tables, key=lambda t: t["identifier"])  # Genie requires this order

# 2/3. the second argument is now a JSON object of any parameters, not a vessel id
CARRY_CALL = ("find_links_v2('and the crew list for that vessel', '{\"vesselId\": \"V0006\"}')")
sqls = d["instructions"]["example_question_sqls"]
for e in sqls:
    e["sql"] = [s.replace("find_links_v2('where do I find the engine performance report for Nordic Dawn', NULL)",
                          "find_links_v2('where do I find the engine performance report for Nordic Dawn')")
                 .replace("find_links_v2('and the crew list for that vessel', 'V0006')", CARRY_CALL)
                 .replace("find_links_v2('and the crew list for that vessel', map('vesselId', 'V0006'))", CARRY_CALL)
                for s in e["sql"]]
for e in sqls:
    if "second argument" in " ".join(e.get("usage_guidance", [])):
        e["usage_guidance"] = ['Follow-up that names no entity: pass the parameters established earlier as a '
                               'JSON object, e.g. \'{"vesselId":"V0006"}\' or \'{"portCode":"SGSIN"}\'. '
                               'Any parameter name in param_config is valid.']

# 4. one link example and one data example for the port domain
have = {e["id"] for e in sqls}
for new in [
    {"id": "20000000000000000000000000000005",
     "question": ["port restrictions at Rotterdam"],
     "sql": [f"SELECT * FROM {S}.find_links_v2('port restrictions at Rotterdam')"],
     "usage_guidance": ["Link request naming a port: same function, words passed through verbatim. "
                        "The function recognises ports, vessels and voyages alike."]},
    {"id": "20000000000000000000000000000006",
     "question": ["which ports did vessel V0006 discharge at in 2026"],
     "sql": [f"SELECT v.voyage_id, v.load_port, v.discharge_port, v.departure_date FROM {S}.voyages AS v "
             "WHERE v.vessel_id = 'V0006' AND year(v.departure_date) = 2026 "
             "ORDER BY v.departure_date DESC LIMIT 10"],
     "usage_guidance": ["Data question about ports: plain SQL over voyages, no function."]},
]:
    if new["id"] not in have:
        sqls.append(new)

# 5. instructions
ti = d["instructions"]["text_instructions"][0]
ti["content"] = ["""## PURPOSE
- Answer analytical questions about Acme vessels, voyages and ports (lists, counts, filters, comparisons) with plain SQL.
- Find portal links for requests the calling application could not match itself.

## DISAMBIGUATION
- A request for a link, page, document, policy, process, or a record's information/details/profile: call find_links_v2 with the user's words passed through VERBATIM. Never write or edit URLs yourself; copy the url column. Never say the function is unavailable.
- A request for a LIST, COUNT, COMPARISON or FILTERED SET across records: plain SQL over vessels, voyages and ports, at most 10 rows unless asked for all.
- find_links_v2 does its own entity recognition for every parameter domain (vessels, ports, voyages). Do NOT extract entities yourself and do not strip words from the question.
- When the current message names no entity, pass what was established earlier as the second argument, a JSON object of parameter name to value: '{"vesselId":"V0006"}', '{"portCode":"SGSIN"}', or both keys together.

## DATA QUALITY NOTES
- vessels.vessel_id is the vesselId used in portal URLs; vessels.imo is the 7-digit IMO number.
- ports.port_code is the portCode used in portal URLs (5-character UN/LOCODE, e.g. SGSIN for Singapore).
- find_links_v2 returns resolved_params (what it filled in) and missing_params (what it still needs). If missing_params is non-empty the url is NULL - ask for the missing parameter using the status column, never invent a value.
- It flags a value that is not in the master data in its note column rather than rejecting it.

## Instructions you must follow when providing summaries
- State the vessel name alongside the vessel_id, and the port name alongside the port_code, whenever you report one.
- Do not claim a count you did not compute; report the number of rows actually returned."""]

# 6. a port sample question
sq = d["config"]["sample_questions"]
if not any("port" in " ".join(x["question"]).lower() for x in sq):
    sq.append({"id": "10000000000000000000000000000004",
               "question": ["Which ports did the fleet discharge at most often in 2026?"]})

p.write_text(json.dumps(d, indent=1))
r = subprocess.run(["databricks", "genie", "update-space", SPACE,
                    "--serialized-space", json.dumps(d), "--profile", PROFILE],
                   capture_output=True, text=True)
print(r.stdout[-400:] or r.stderr[-800:])
sys.exit(r.returncode)
