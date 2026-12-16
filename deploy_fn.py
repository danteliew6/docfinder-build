"""Deploy the SQL functions and re-grant.

CREATE OR REPLACE FUNCTION wipes existing grants, so the grants are re-applied every time -
skipping this takes the app down with INSUFFICIENT_PERMISSIONS.
"""
import pathlib
import dbconn as finder

S = finder.SCHEMA
APP_SP = finder.APP_SP   # the app's service principal; set DOCFINDER_APP_SP (see env.example.sh)
if not APP_SP:
    raise SystemExit("DOCFINDER_APP_SP is not set - the app loses EXECUTE on every function replace")

for f in ["sql/find_links_v2.sql", "sql/build_links.sql"]:
    body = pathlib.Path(f).read_text().replace("{S}", S)
    finder.sql(body)
    print("deployed", f)

finder.sql(f"GRANT SELECT ON SCHEMA {S} TO `{APP_SP}`")
for fn in ("find_links_v2", "build_links"):
    finder.sql(f"GRANT EXECUTE ON FUNCTION {S}.{fn} TO `{APP_SP}`")
print("granted to app SP")
