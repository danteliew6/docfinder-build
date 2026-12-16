from databricks.sdk import WorkspaceClient
W = WorkspaceClient(profile="REPLACE_CLI_PROFILE")
IDX="acme_catalog.docfinder.doc_links_idx"
EVAL=[("where can I see the engine room fire plan for the vessel","L002"),("when is the next special survey due","L011"),
("which certificates are expiring soon across the fleet","L013"),("how did we do on port state inspections","L006"),
("SIRE 2.0 observations","L007"),("what are the carbon intensity ratings","L024"),("show me bunker delivery notes","L026"),
("how many crew onboard and their medicals","L034"),("who is relieving the chief engineer next month","L035"),
("are there overdue maintenance jobs","L016"),("I need the tank capacity plan","L015"),("how do I raise a PO for spare parts","L039"),
("my laptop can't connect to VSAT","L043"),("what's our policy on alcohol onboard","L009"),("monthly KPIs LTIF fleet","L049"),
("demurrage claim statement","L030"),("what cargo can go in the tanks after a previous cargo","L031"),("oil spill response plan","L003"),
("hull cleaning recommendation fouling","L020"),("EU ETS allowances surrender","L025"),("ISM audit findings closed out","L005"),
("drydock quotation from yards","L014"),("is the BWTS compliant","L021"),("insurance blue card","L042"),("mooring winch brake test","L047"),
("budget variance for this vessel","L040"),("piracy security plan SSAS","L048"),("fatigue hours of rest violations","L037"),
("main engine exhaust temperature trend","L019"),("OFAC screening of counterparty","L033"),("open defects on the vessel","L017"),
("charter party speed warranty","L029"),("seafarer wage scale","L038"),("ISGOTT pre transfer checklist","L046"),("phishing awareness","L044")]
def run(mode):
    h1=h3=0
    for q,exp in EVAL:
        r=W.vector_search_indexes.query_index(index_name=IDX,columns=["link_id"],query_text=q,query_type=mode,num_results=5)
        ids=[x[0] for x in r.result.data_array]
        h1+=ids[:1]==[exp]; h3+=exp in ids[:3]
        if exp not in ids[:3]: print(f"  [{mode}] MISS {q!r} exp {exp} got {ids[:3]}")
    n=len(EVAL); print(mode,f"recall@1={h1/n:.2f} recall@3={h3/n:.2f}")
for m in ("ANN","HYBRID"): run(m)
