"""Structural fixes: a real `title` column, and a relevance window in the matcher."""
import json
import dbconn as finder
S = finder.SCHEMA
q = lambda s: "'" + str(s).replace("'", "''") + "'"

TITLES = {
 "L050":"Vessel information summary","L034":"Crew list & certificates","L035":"Crew change planning",
 "L006":"Port State Control history","L007":"Vetting & SIRE 2.0 reports","L011":"Class certificates & survey status",
 "L012":"Statutory (flag) certificates","L014":"Drydock specification & planning","L016":"Planned maintenance (PMS) jobs",
 "L017":"Defect list & open repairs","L019":"Engine performance reports","L024":"CII rating & attained values",
 "L025":"EU ETS emissions & allowances","L026":"Bunker & fuel consumption reports","L039":"Purchase requisition process",
 "L043":"IT service desk & connectivity","L044":"Cyber security policy","L051":"Voyage details",
 "L052":"Statement of Facts & laytime","L053":"Cargo documents (B/L, manifest)",
}
finder.sql(f"ALTER TABLE {S}.navigation_links ADD COLUMNS (title STRING COMMENT 'Human-facing link title shown to users')")
# derive a clean default: first clause, first letter capitalised only (preserves acronyms like STCW/SOPEP)
finder.sql(f"""UPDATE {S}.navigation_links SET title = concat(
  upper(substr(trim(regexp_extract(description, '^([^:.,]{{6,58}})', 1)), 1, 1)),
  substr(trim(regexp_extract(description, '^([^:.,]{{6,58}})', 1)), 2))""")
for lid, t in TITLES.items():
    finder.sql(f"UPDATE {S}.navigation_links SET title = {q(t)} WHERE link_id = {q(lid)}")
print("titles:", finder.sql(f"SELECT link_id, title FROM {S}.navigation_links ORDER BY link_id LIMIT 4"))

# matcher: use the real title + apply a relevance window
s = open('/tmp/fn_v2.sql').read()
s = s.replace('SELECT r.link_id, r.strong, r.total, r.terms, r.rnk, n.description,',
              'SELECT r.link_id, r.strong, r.total, r.terms, r.rnk, n.title, n.description,')
s = s.replace('  WHERE r.rnk <= 5\n)',
              '  WHERE r.rnk <= 5\n),\ntop AS (SELECT max(strong) AS best FROM j)')
s = s.replace('  initcap(regexp_extract(description, "^([^:.]{6,60})", 1)) AS title, description, category,',
              '  title, description, category,')
s = s.replace('FROM j ORDER BY rnk',
              'FROM j CROSS JOIN top\nWHERE j.strong >= greatest(3.0, 0.2 * top.best) AND j.rnk <= 3\nORDER BY rnk')
open('/tmp/fn_v2.sql','w').write(s)
finder.sql(s.replace("{S}", S))
print("function updated")
