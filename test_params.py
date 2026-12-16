"""End-to-end check that the parameter layer is domain-agnostic: vessel, port, and both at once."""
import json
import dbconn as finder

S, FN, FC = finder.SCHEMA, finder.FN, finder.FN_CARRY
SEL = ("SELECT link_id, title, url, status, confidence, resolved_params, resolved_labels, "
       "missing_params, note FROM")


def show(label, stmt):
    try:
        rows = finder.sql(stmt)
    except Exception as e:
        print(f"  {label}\n     ERROR {repr(e)[:260]}")
        return
    if not rows:
        print(f"  {label}\n     (no match)")
        return
    lid, title, url, status, conf, rp, rl, miss, note = rows[0]
    print(f"  {label}")
    print(f"     -> [{lid}] {title}  (conf {float(conf or 0):.1f})")
    print(f"        url    : {url or '(not built)'}")
    print(f"        params : {rp}   missing: {miss}")
    if note:
        print(f"        note   : {note}")


def ask(msg, ctx=None):
    c = "NULL" if not ctx else json.dumps(json.dumps(ctx))
    show(f'"{msg}"' + (f"   ctx={ctx}" if ctx else ""), f"{SEL} {FN}({json.dumps(msg)}, {c})")


def carry(ids, msg, ctx=None):
    c = "NULL" if not ctx else json.dumps(json.dumps(ctx))
    arr = "array(" + ",".join(json.dumps(i) for i in ids) + ")"
    show(f'follow-up "{msg}"   ctx={ctx}', f"{SEL} {FC}({arr}, {json.dumps(msg)}, {c})")


print("\n=== domain 1: vessel (unchanged behaviour) ===")
ask("crew list for Gulf Star")
ask("what's my current vessel information, the id is 123")
ask("PSC history for IMO 9411160")

print("\n=== domain 2: port (added as DATA only - no function code changed) ===")
ask("port restrictions at Rotterdam")
ask("who is the port agent in SGSIN")
ask("disbursement account for Fujairah")
ask("port call schedule")                      # parameter missing -> should ask, not guess
ask("port restrictions at Mina Al Ahmadi")     # multi-word alias

print("\n=== both domains resolved from one sentence ===")
ask("port call checklist for Gulf Star at Singapore")
ask("port call checklist for Rotterdam")       # vessel missing -> partial

print("\n=== dependent parameter (voyageId depends on vesselId, via param_derived) ===")
ask("voyage details for Gulf Star")            # derived default
ask("statement of facts for VOY-2026-0018")    # explicit, self-identifying pattern

print("\n=== conversation carry, per domain ===")
carry(["L055"], "what about Singapore", {"portCode": "NLRTM"})
carry(["L034"], "what about vessel V0010", {"vesselId": "V0064"})
carry(["L058"], "and at Houston", {"vesselId": "V0064", "portCode": "SGSIN"})

print("\n=== false-positive guards ===")
ask("berth information for vessel V0006")      # 'berth' must not become a portCode
ask("how do I raise a PO")                     # no parameters at all
