"""Provisioning entry point for the bundle's job.

Runs the build steps in dependency order. Each step is the same script used interactively, so there
is one implementation of each, not a job copy that drifts.

  1 setup_data     synthetic source datasets (vessels, voyages, certificates, assets)
  2 setup_nav      the link registry
  3 setup_params   parameter registry: param_config, param_entities, param_derived, ports, port links
  4 build_index    link_terms - the inverted term index (needs the links to exist)
  5 deploy_fn      both SQL functions, and re-grant to the app service principal
"""
import argparse, os, pathlib, runpy, sys

ap = argparse.ArgumentParser()
ap.add_argument("--schema", required=True, help="catalog.schema that will hold everything")
ap.add_argument("--warehouse-id", required=True)
ap.add_argument("--app-name", default="", help="app whose service principal gets the grants; resolved at runtime so this job does not depend on the app existing")
ap.add_argument("--brand", default="", help="fleet operator name for the synthetic data; empty = unbranded")
ap.add_argument("--portal-host", default="https://portal.example.com")
ap.add_argument("--space-title", default="Fleet, Voyage & Port Lookup")
ap.add_argument("--base-dir", default="", help="bundle root; the job passes ${workspace.file_path} "
                "because a serverless python task has no __file__")
ap.add_argument("--only", default="", help="comma-separated step names, for re-running part of it")
a = ap.parse_args()

os.environ.update(
    DOCFINDER_SCHEMA=a.schema,
    DATABRICKS_WAREHOUSE_ID=a.warehouse_id,
    DOCFINDER_APP_NAME=a.app_name,
    DOCFINDER_BRAND=a.brand,
    DOCFINDER_PORTAL=a.portal_host,
    DOCFINDER_SPACE_TITLE=a.space_title,
)

# scripts and sql/ live at the bundle root, one level up from src/. A serverless python task is
# exec()'d without __file__, so the job passes the root in explicitly.
BASE = (pathlib.Path(a.base_dir) if a.base_dir
        else pathlib.Path(globals()["__file__"]).resolve().parent.parent)
os.chdir(BASE)                 # deploy_fn.py reads sql/*.sql relative to the working directory
sys.path.insert(0, str(BASE))  # so `import dbconn` / `import brand` resolve

STEPS = [
    ("setup_data", "setup_data.py"),
    ("setup_nav", "setup_nav.py"),
    ("setup_params", "setup_params.py"),
    ("build_index", "build_index_v2.py"),
    ("deploy_fn", "deploy_fn.py"),
]
wanted = {s.strip() for s in a.only.split(",") if s.strip()}

for name, script in STEPS:
    if wanted and name not in wanted:
        print(f"-- skip {name}")
        continue
    print(f"\n=== {name} ({script}) ===", flush=True)
    runpy.run_path(str(BASE / script), run_name="__main__")

print("\nprovisioning complete")
if not a.app_name:
    print("NOTE: no --app-name given, so no grants were applied. Set the app_name variable if a "
          "front end needs SELECT on the schema and EXECUTE on the functions.")
