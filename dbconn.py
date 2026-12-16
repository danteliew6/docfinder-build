"""Warehouse connection + schema config for the build scripts.

Standalone on purpose: the build scripts used to import the app's finder.py, which couples this
repo to the separately-deployed app. Everything is read from the environment so no customer or
workspace identifier is committed - see env.example.sh.
"""
import os, re, time
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem

SCHEMA = os.environ.get("DOCFINDER_SCHEMA", "main.docfinder")
FN = os.environ.get("DOCFINDER_FN", f"{SCHEMA}.find_links_v2")
FN_CARRY = os.environ.get("DOCFINDER_FN_CARRY", f"{SCHEMA}.build_links")
GENIE_SPACE = os.environ.get("DOCFINDER_GENIE_SPACE", "")
WH = os.environ.get("DATABRICKS_WAREHOUSE_ID", "")
APP_SP = os.environ.get("DOCFINDER_APP_SP", "")
APP_NAME = os.environ.get("DOCFINDER_APP_NAME", "")

if not WH:
    raise SystemExit("DATABRICKS_WAREHOUSE_ID is not set - copy env.example.sh and source it")

W = WorkspaceClient()


def sql(stmt, params=None):
    plist = [StatementParameterListItem(name=k, value=None if v is None else str(v))
             for k, v in (params or {}).items() if re.search(rf":{k}\b", stmt)]
    r = W.statement_execution.execute_statement(statement=stmt, warehouse_id=WH, wait_timeout="50s",
                                                parameters=plist or None)
    while r.status.state.value in ("PENDING", "RUNNING"):
        time.sleep(1)
        r = W.statement_execution.get_statement(r.statement_id)
    if r.status.state.value != "SUCCEEDED":
        raise RuntimeError(str(r.status.error))
    return r.result.data_array if r.result and r.result.data_array else []
