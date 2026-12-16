# Copy to env.local.sh (gitignored), fill in, then `source env.local.sh` before running any script.
export DATABRICKS_CONFIG_PROFILE=your-cli-profile          # never auto-selected; pass it explicitly
export DATABRICKS_WAREHOUSE_ID=your-sql-warehouse-id
export DOCFINDER_SCHEMA=your_catalog.docfinder
export DOCFINDER_GENIE_SPACE=your-genie-space-id            # escalation target
export DOCFINDER_APP_SP=your-app-service-principal-id       # re-granted after every function replace
