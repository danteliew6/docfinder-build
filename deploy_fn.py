"""Deploy the SQL functions and re-grant.

CREATE OR REPLACE FUNCTION wipes existing grants, so the grants are re-applied every time -
skipping this takes the app down with INSUFFICIENT_PERMISSIONS.
"""
import pathlib
import dbconn as finder

S = finder.SCHEMA
APP_SP = finder.APP_SP   # the app's service principal; set DOCFINDER_APP_SP (see env.example.sh)
if not APP_SP and finder.APP_NAME:
    try:
        APP_SP = finder.W.apps.get(finder.APP_NAME).service_principal_client_id or ""
        print(f"resolved app service principal from app '{finder.APP_NAME}'")
    except Exception as e:
        print(f"app '{finder.APP_NAME}' not deployed yet ({type(e).__name__}); grants will be skipped")

for f in ["sql/find_links_v2.sql", "sql/build_links.sql"]:
    body = pathlib.Path(f).read_text().replace("{S}", S)
    finder.sql(body)
    print("deployed", f)

# On a first bundle deploy the app may not exist yet, so there is no principal to grant to. Warn
# rather than fail - but never let this pass silently, because the app is dead without these.
if APP_SP:
    finder.sql(f"GRANT SELECT ON SCHEMA {S} TO `{APP_SP}`")
    for fn in ("find_links_v2", "build_links"):
        finder.sql(f"GRANT EXECUTE ON FUNCTION {S}.{fn} TO `{APP_SP}`")
    print(f"granted SELECT on schema and EXECUTE on both functions to {APP_SP}")
else:
    print("WARNING: DOCFINDER_APP_SP not set - grants skipped. The app will return "
          "INSUFFICIENT_PERMISSIONS until this runs again with the app service principal.")
