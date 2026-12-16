"""Create synthetic Acme doc-finder tables in acme_catalog.docfinder."""
import json, random
from databricks.sdk import WorkspaceClient

random.seed(8)
W = WorkspaceClient(profile="REPLACE_CLI_PROFILE")
WH = "REPLACE_WAREHOUSE_ID"
S = "acme_catalog.docfinder"


def sql(stmt):
    r = W.statement_execution.execute_statement(statement=stmt, warehouse_id=WH, wait_timeout="50s")
    while r.status.state.value in ("PENDING", "RUNNING"):
        import time; time.sleep(2); r = W.statement_execution.get_statement(r.statement_id)
    if r.status.state.value != "SUCCEEDED":
        raise RuntimeError(f"{r.status.error}\n{stmt[:300]}")
    return r


def q(s):
    return "'" + str(s).replace("'", "''") + "'"


# ---------------- vessels (source dataset #1) ----------------
prefix = ["Gulf", "Pacific", "Atlantic", "Nordic", "Coral", "Amber", "Cobalt", "Jade", "Onyx", "Sapphire",
          "Meridian", "Horizon", "Aurora", "Zenith", "Vega", "Polar"]
suffix = ["Star", "Spirit", "Harmony", "Trader", "Pioneer", "Voyager", "Legend", "Glory", "Dawn", "Crest"]
types = [("Product Tanker MR", 50000, "Clean Petroleum Products"), ("Product Tanker LR2", 110000, "Clean Petroleum Products"),
         ("Chemical Tanker", 37000, "Specialty Chemicals"), ("Aframax Crude", 105000, "Crude Oil"),
         ("Suezmax", 158000, "Crude Oil"), ("Gas Carrier", 40000, "LPG")]
flags = ["Marshall Islands", "Liberia", "Singapore", "Panama", "Hong Kong", "Malta"]
classes = ["DNV", "ABS", "Lloyd's Register", "BV", "ClassNK"]
managers = ["Acme Ship Management Singapore", "Acme Ship Management Dubai", "Acme Ship Management London"]
names, vessels = set(), []
imo = 9400000
while len(vessels) < 120:
    n = f"{random.choice(prefix)} {random.choice(suffix)}"
    if n in names: continue
    names.add(n); imo += random.randint(3, 900)
    t = random.choice(types)
    vessels.append(dict(vessel_id=f"V{len(vessels)+1:04d}", imo=str(imo), vessel_name="Acme " + n if len(vessels) % 3 == 0 else n,
                        vessel_type=t[0], dwt=int(t[1] * random.uniform(.95, 1.05)), cargo_class=t[2],
                        flag=random.choice(flags), class_society=random.choice(classes),
                        manager=random.choice(managers), built_year=random.randint(2008, 2024),
                        fleet=random.choice(["Acme Product Tankers", "Acme Chemicals", "Acme Crude", "Acme Gas"]),
                        status=random.choices(["In service", "Drydock", "Laid up"], [88, 9, 3])[0],
                        sms_vessel_ref=f"SMS-{random.randint(10000,99999)}"))

sql(f"CREATE OR REPLACE TABLE {S}.vessels (vessel_id STRING, imo STRING, vessel_name STRING, vessel_type STRING, dwt INT, "
    "cargo_class STRING, flag STRING, class_society STRING, manager STRING, built_year INT, fleet STRING, status STRING, "
    "sms_vessel_ref STRING) COMMENT 'Vessel master (param source: imo, vessel_name, sms_vessel_ref ...)'")
rows = ",".join("(" + ",".join(q(v[k]) if k not in ("dwt", "built_year") else str(v[k]) for k in
                  ["vessel_id", "imo", "vessel_name", "vessel_type", "dwt", "cargo_class", "flag", "class_society",
                   "manager", "built_year", "fleet", "status", "sms_vessel_ref"]) + ")" for v in vessels)
sql(f"INSERT INTO {S}.vessels VALUES {rows}")

# ------------- other source datasets (#2 class/cert refs, #3 PMS ids) -------------
cert = ",".join(f"({q(v['vessel_id'])},{q('CERT-' + v['imo'][-5:] + '-' + v['class_society'][:3].upper())},{q(v['class_society'])})" for v in vessels)
sql(f"CREATE OR REPLACE TABLE {S}.class_certificates (vessel_id STRING, class_cert_ref STRING, class_society STRING) "
    "COMMENT 'Class society certificate references (param source: class_cert_ref)'")
sql(f"INSERT INTO {S}.class_certificates VALUES {cert}")
pms = ",".join(f"({q(v['vessel_id'])},{q('PMS' + str(random.randint(100000, 999999)))})" for v in vessels)
sql(f"CREATE OR REPLACE TABLE {S}.pms_assets (vessel_id STRING, pms_asset_id STRING) "
    "COMMENT 'Planned maintenance system asset ids (param source: pms_asset_id)'")
sql(f"INSERT INTO {S}.pms_assets VALUES {pms}")

# ---------------- param source registry ----------------
sql(f"CREATE OR REPLACE TABLE {S}.link_param_sources (param_name STRING, source_table STRING, key_column STRING, "
    "value_column STRING, description STRING) COMMENT 'Where each URL-template parameter is resolved from; keyed by vessel_id'")
sql(f"""INSERT INTO {S}.link_param_sources VALUES
 ('imo','{S}.vessels','vessel_id','imo','IMO number'),
 ('vessel_name','{S}.vessels','vessel_id','vessel_name','Vessel name'),
 ('sms_ref','{S}.vessels','vessel_id','sms_vessel_ref','SMS vessel reference'),
 ('class_cert_ref','{S}.class_certificates','vessel_id','class_cert_ref','Class certificate reference'),
 ('pms_asset_id','{S}.pms_assets','vessel_id','pms_asset_id','PMS asset id')""")

# ---------------- link catalog ----------------
L = []
def add(title, desc, kw, cat, url, scope="vessel", aud="All staff"):
    L.append(dict(title=title, desc=desc, kw=kw, cat=cat, url=url, scope=scope, aud=aud))

B = "https://portal.acme.example"
# Safety & SMS
add("Vessel Safety Management System (SMS) Manual", "Controlled copy of the Safety Management System manual for a specific vessel, including ISM Code procedures and master's responsibility.", ["SMS", "ISM", "safety manual", "procedures", "master's authority"], "Safety & Compliance", f"{B}/sms/{{sms_ref}}/manual")
add("Emergency Response Plan - Vessel", "Vessel-specific emergency response and contingency plans: fire, collision, grounding, oil spill, abandon ship and man overboard.", ["emergency", "ERP", "contingency", "fire", "SOPEP", "abandon ship"], "Safety & Compliance", f"{B}/sms/{{sms_ref}}/emergency-plan")
add("Shipboard Oil Pollution Emergency Plan (SOPEP)", "SOPEP / SMPEP document for the vessel covering oil spill response, reporting contacts and equipment lists.", ["SOPEP", "oil spill", "pollution", "MARPOL Annex I"], "Environmental", f"{B}/env/sopep?imo={{imo}}")
add("Incident and Near-Miss Reports", "Browse incident, near-miss and non-conformity reports logged for the vessel, with investigation status and corrective actions.", ["incident", "near miss", "NCR", "accident", "investigation", "corrective action"], "Safety & Compliance", f"{B}/hsqe/incidents?imo={{imo}}")
add("Internal Audit and Inspection Findings", "Internal ISM audit, superintendent inspection and PSC deficiency findings with closure status for the vessel.", ["audit", "inspection", "deficiency", "findings", "PSC", "ISM audit"], "Safety & Compliance", f"{B}/hsqe/audits?imo={{imo}}")
add("Port State Control Inspection History", "History of Port State Control inspections, detentions and deficiencies for a vessel across Paris MoU, Tokyo MoU and USCG.", ["PSC", "port state control", "detention", "Paris MoU", "Tokyo MoU", "USCG"], "Safety & Compliance", f"{B}/hsqe/psc?imo={{imo}}")
add("Vetting and SIRE 2.0 Inspection Reports", "Oil major vetting reports and SIRE 2.0 inspection observations and responses for the vessel.", ["SIRE", "vetting", "oil major", "OCIMF", "CDI", "observations"], "Commercial & Vetting", f"{B}/vetting/sire?imo={{imo}}")
add("Risk Assessments Register", "Task-based and generic risk assessments applicable to vessel operations, including permit-to-work templates.", ["risk assessment", "permit to work", "PTW", "hazard", "JSA"], "Safety & Compliance", f"{B}/sms/{{sms_ref}}/risk-assessments")
add("Drug and Alcohol Policy", "Company policy on drugs and alcohol onboard, testing procedures and disciplinary framework.", ["drug", "alcohol", "policy", "testing", "disciplinary"], "Safety & Compliance", f"{B}/policies/drug-alcohol", "global")
add("Company HSQE Policy", "Health, Safety, Quality and Environmental policy statement signed by senior management.", ["HSQE", "policy", "quality", "environment", "ISO 9001", "ISO 14001"], "Safety & Compliance", f"{B}/policies/hsqe", "global")
# Class & statutory
add("Class Certificates and Survey Status", "Class certificates, survey due dates, conditions of class and memoranda for the vessel as issued by the class society.", ["class", "survey", "certificate", "special survey", "condition of class", "memoranda", "annual survey"], "Class & Statutory", f"{B}/class/{{class_cert_ref}}/status")
add("Statutory Certificates (Flag)", "Flag state statutory certificates: Safety Construction, Safety Equipment, Load Line, IOPP, ISM DOC/SMC, ISPS, MLC.", ["statutory", "flag", "SMC", "DOC", "ISPS", "MLC", "load line", "IOPP", "certificate expiry"], "Class & Statutory", f"{B}/statutory/certs?imo={{imo}}")
add("Certificate Expiry Tracker - Fleet", "Fleet-wide tracker of certificates approaching expiry in the next 30, 60 and 90 days.", ["expiry", "expiring", "renewal", "tracker", "certificates due"], "Class & Statutory", f"{B}/statutory/expiry-tracker", "fleet", "Technical")
add("Drydock Specification and Planning", "Drydock specifications, yard quotations, scope of work and schedule for planned dockings of a vessel.", ["drydock", "dry dock", "docking", "yard", "repair specification", "scope of work"], "Technical", f"{B}/tech/drydock?imo={{imo}}", "vessel", "Technical")
add("Ship Particulars and General Arrangement", "Principal particulars, general arrangement plan, tank capacity plan and stability booklet for the vessel.", ["particulars", "general arrangement", "GA plan", "tank capacity", "stability", "ship plans"], "Technical", f"{B}/tech/particulars?imo={{imo}}")
# Technical
add("Planned Maintenance (PMS) Job List", "Overdue and upcoming planned maintenance jobs for the vessel's machinery and equipment.", ["PMS", "planned maintenance", "overdue jobs", "running hours", "maintenance schedule"], "Technical", f"{B}/pms/assets/{{pms_asset_id}}/jobs", "vessel", "Technical")
add("Defect List and Open Repairs", "Open machinery and hull defects, urgency and repair status for the vessel.", ["defect", "repair", "breakdown", "open defects", "machinery", "damage"], "Technical", f"{B}/pms/assets/{{pms_asset_id}}/defects", "vessel", "Technical")
add("Spare Parts Catalogue and Requisitions", "Equipment spare parts catalogue, stock on board and requisition status for the vessel.", ["spare parts", "spares", "requisition", "stores", "ROB", "inventory"], "Procurement", f"{B}/procurement/spares?imo={{imo}}", "vessel", "Technical")
add("Engine Performance Reports", "Main engine and auxiliary performance trends, exhaust temperatures, scavenge and fuel index readings.", ["engine performance", "main engine", "ME", "auxiliary engine", "fuel index", "exhaust", "trending"], "Technical", f"{B}/tech/engine-performance?imo={{imo}}", "vessel", "Technical")
add("Hull and Propeller Performance", "Hull fouling and propeller performance analysis, speed-power curves and cleaning recommendations.", ["hull performance", "propeller", "fouling", "speed power", "hull cleaning", "polishing"], "Technical", f"{B}/tech/hull-performance?imo={{imo}}", "vessel", "Technical")
add("Ballast Water Management Records", "Ballast water management plan, BWTS logs and D-2 compliance records.", ["ballast water", "BWM", "BWTS", "D-2", "ballast"], "Environmental", f"{B}/env/ballast?imo={{imo}}")
add("Oil Record Book Extracts", "Oil Record Book Part I and II electronic extracts for the vessel.", ["oil record book", "ORB", "bilge", "sludge", "MARPOL"], "Environmental", f"{B}/env/orb?imo={{imo}}")
add("Garbage Management Plan", "Shipboard garbage management plan and garbage record book (MARPOL Annex V).", ["garbage", "waste", "MARPOL Annex V", "garbage record book"], "Environmental", f"{B}/env/garbage?imo={{imo}}")
# Environmental emissions
add("CII Rating and Attained Values", "Carbon Intensity Indicator (CII) rating, attained vs required values and SEEMP Part III for the vessel.", ["CII", "carbon intensity", "SEEMP", "rating", "IMO DCS", "emissions"], "Environmental", f"{B}/env/cii?imo={{imo}}")
add("EU ETS Emissions and Allowances", "EU Emissions Trading System reporting, verified emissions and allowance surrender status per vessel.", ["EU ETS", "emissions trading", "allowances", "MRV", "FuelEU", "carbon"], "Environmental", f"{B}/env/eu-ets?imo={{imo}}")
add("Fuel Consumption and Bunker Reports", "Daily fuel consumption, bunker delivery notes and fuel quality (ISO 8217) results for the vessel.", ["bunker", "fuel consumption", "BDN", "ISO 8217", "VLSFO", "MGO", "fuel quality"], "Environmental", f"{B}/ops/bunkers?imo={{imo}}", "vessel", "Operations")
add("Fleet Emissions Dashboard", "Fleet-level emissions, EEOI and CII distribution dashboard for sustainability reporting.", ["emissions dashboard", "EEOI", "fleet CII", "sustainability", "ESG", "decarbonisation"], "Environmental", f"{B}/env/fleet-emissions", "fleet", "Management")
# Operations & commercial
add("Noon Reports and Voyage Performance", "Daily noon reports, speed, consumption and ETA tracking for the current voyage of the vessel.", ["noon report", "voyage", "ETA", "speed", "consumption", "position"], "Operations", f"{B}/ops/noon-reports?imo={{imo}}", "vessel", "Operations")
add("Charter Party and Voyage Orders", "Charter party terms, voyage orders, speed and consumption warranties for the vessel's current employment.", ["charter party", "CP", "voyage orders", "warranty", "time charter", "TCE"], "Commercial & Vetting", f"{B}/commercial/charter?imo={{imo}}", "vessel", "Commercial")
add("Off-hire and Performance Claims", "Off-hire events, performance claims and laytime/demurrage statements for a vessel.", ["off-hire", "claims", "demurrage", "laytime", "despatch", "performance claim"], "Commercial & Vetting", f"{B}/commercial/claims?imo={{imo}}", "vessel", "Commercial")
add("Cargo Compatibility and Tank Coating Guide", "Cargo compatibility chart and tank coating resistance guide for chemical and product tankers.", ["cargo compatibility", "tank coating", "chemical", "tank cleaning", "previous cargo", "IBC code"], "Operations", f"{B}/ops/cargo-compat?imo={{imo}}", "vessel", "Operations")
add("Port and Terminal Information Guide", "Port restrictions, terminal requirements, draft limits and agent contacts for ports served by the fleet.", ["port info", "terminal", "draft", "agent", "port restrictions", "berth"], "Operations", f"{B}/ops/ports", "fleet", "Operations")
add("Sanctions Screening and Compliance Guidelines", "Company sanctions policy, cargo and counterparty screening procedure and escalation path.", ["sanctions", "OFAC", "screening", "KYC", "compliance", "counterparty"], "Commercial & Vetting", f"{B}/compliance/sanctions", "global", "Commercial")
# Crew
add("Crew List and Certificates", "Current crew list with ranks, nationalities, STCW certificates, medicals and joining dates for the vessel.", ["crew list", "crew", "STCW", "medical", "rank", "seafarer", "joining"], "Crew", f"{B}/crew/vessel/{{sms_ref}}/crew-list", "vessel", "Crew")
add("Crew Change Planning", "Planned crew changes, relief schedule, flights and port agent arrangements for the vessel.", ["crew change", "relief", "sign on", "sign off", "travel", "repatriation"], "Crew", f"{B}/crew/vessel/{{sms_ref}}/crew-change", "vessel", "Crew")
add("Seafarer Training Matrix", "Training matrix, competency assessments and upcoming mandatory courses by rank for the vessel.", ["training", "competency", "matrix", "courses", "CBT", "assessment"], "Crew", f"{B}/crew/vessel/{{sms_ref}}/training", "vessel", "Crew")
add("MLC Hours of Rest Records", "Hours of work and rest records and non-conformities for the vessel under MLC 2006.", ["hours of rest", "MLC", "work hours", "rest hours", "fatigue"], "Crew", f"{B}/crew/vessel/{{sms_ref}}/hours-of-rest", "vessel", "Crew")
add("Crew Welfare and Wage Scale Guide", "Company wage scales, allowances, CBA terms and welfare programs for seafarers.", ["wage scale", "CBA", "salary", "welfare", "allowances", "contract"], "Crew", f"{B}/crew/wage-scales", "global", "Crew")
# Procurement / Finance / IT
add("Purchase Requisition Process", "How to raise and approve purchase requisitions, approval limits and preferred suppliers.", ["purchase", "requisition", "PO", "approval limits", "supplier", "procurement"], "Procurement", f"{B}/procurement/how-to", "global", "All staff")
add("Vessel Budget vs Actual (OPEX)", "Operating expenses budget versus actual for the vessel, by account code, month and year-to-date.", ["opex", "budget", "actuals", "cost", "expenses", "variance", "daily running cost"], "Finance", f"{B}/finance/opex?imo={{imo}}", "vessel", "Finance")
add("Approved Supplier List", "List of approved and audited suppliers by category, with evaluation scores.", ["supplier", "approved vendor", "AVL", "evaluation", "audit"], "Procurement", f"{B}/procurement/suppliers", "global")
add("Insurance Certificates and P&I Entries", "P&I, H&M and war risk insurance certificates, blue cards and entry details for the vessel.", ["insurance", "P&I", "H&M", "blue card", "war risk", "club"], "Finance", f"{B}/finance/insurance?imo={{imo}}", "vessel", "Finance")
add("IT Service Desk and Onboard Connectivity", "Raise IT tickets, VSAT connectivity status and onboard email/software support for ships and office.", ["IT", "service desk", "VSAT", "connectivity", "email", "password reset", "software"], "IT", f"{B}/it/servicedesk", "global")
add("Cyber Security Policy and Onboard Guidelines", "Cyber risk management policy per IMO MSC.428(98), phishing guidance and USB/removable media rules.", ["cyber", "security", "phishing", "USB", "IMO 428", "ransomware"], "IT", f"{B}/it/cyber", "global")
add("Management of Change Procedure", "Procedure and forms for management of change (MoC) for vessels, equipment and organisation.", ["MoC", "management of change", "change request", "form", "procedure"], "Safety & Compliance", f"{B}/sms/moc", "global")
add("Cargo Operations Checklists (ISGOTT)", "Pre-arrival, pre-transfer and cargo handling checklists aligned to ISGOTT and the vessel's SMS.", ["ISGOTT", "checklist", "cargo operations", "pre-transfer", "loading", "discharging"], "Operations", f"{B}/sms/{{sms_ref}}/cargo-checklists", "vessel", "Operations")
add("Mooring Equipment Management Plan", "Mooring line inventory, MBL certificates, winch brake test records and line management plan.", ["mooring", "winch", "brake test", "MBL", "mooring lines", "OCIMF MEG4"], "Technical", f"{B}/tech/mooring?imo={{imo}}", "vessel", "Technical")
add("Ship Security Plan (SSP) and SSAS", "Ship Security Plan, security level procedures and SSAS test records for the vessel.", ["SSP", "SSAS", "ISPS", "security plan", "piracy", "ship security officer"], "Safety & Compliance", f"{B}/sms/{{sms_ref}}/security-plan", "vessel", "Technical")
add("Fleet Performance Scorecard", "Monthly KPI scorecard across the fleet: LTIF, PSC detentions, vetting, off-hire days, opex variance.", ["KPI", "scorecard", "LTIF", "fleet performance", "monthly report", "management report"], "Management", f"{B}/mgmt/scorecard", "fleet", "Management")

import re
rows = []
for i, l in enumerate(L, 1):
    req = sorted(set(re.findall(r"\{(\w+)\}", l["url"])))
    rows.append(f"({q(f'L{i:03d}')},{q(l['title'])},{q(l['desc'])},array({','.join(q(k) for k in l['kw'])}),{q(l['cat'])},"
                f"{q(l['scope'])},{q(l['aud'])},{q(l['url'])},array({','.join(q(r) for r in req)}),true,current_timestamp())")
sql(f"CREATE OR REPLACE TABLE {S}.doc_links (link_id STRING, title STRING, description STRING, keywords ARRAY<STRING>, "
    "category STRING, scope STRING COMMENT 'vessel | fleet | global', audience STRING, url_template STRING, "
    "required_params ARRAY<STRING>, is_active BOOLEAN, updated_at TIMESTAMP) "
    "COMMENT 'Source-of-truth catalog of documentation links with dynamic URL templates' "
    "TBLPROPERTIES (delta.enableChangeDataFeed = true)")
sql(f"INSERT INTO {S}.doc_links VALUES {','.join(rows)}")
print(len(vessels), "vessels;", len(L), "links")
