import time
from databricks.sdk import WorkspaceClient
W = WorkspaceClient(profile="REPLACE_CLI_PROFILE")
WH="REPLACE_WAREHOUSE_ID"; S="acme_catalog.docfinder"
def sql(s):
    r=W.statement_execution.execute_statement(statement=s,warehouse_id=WH,wait_timeout="50s")
    while r.status.state.value in("PENDING","RUNNING"): time.sleep(2); r=W.statement_execution.get_statement(r.statement_id)
    assert r.status.state.value=="SUCCEEDED", r.status.error
sql(f"""CREATE OR REPLACE TABLE {S}.doc_links_search TBLPROPERTIES (delta.enableChangeDataFeed = true) AS
SELECT link_id, category, scope, audience, title, description, concat_ws(', ', keywords) AS keywords_text,
  concat_ws('. ', title, description, concat('Keywords: ', concat_ws(', ', keywords)), concat('Category: ', category)) AS search_text
FROM {S}.doc_links WHERE is_active""")
sql(f"ALTER TABLE {S}.doc_links_search SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
try:
    W.vector_search_indexes.create_index(name=f"{S}.doc_links_idx", endpoint_name="docfinder-vs", primary_key="link_id",
      index_type="DELTA_SYNC", delta_sync_index_spec={"source_table":f"{S}.doc_links_search","pipeline_type":"TRIGGERED",
      "embedding_source_columns":[{"name":"search_text","embedding_model_endpoint_name":"databricks-gte-large-en"}],
      "columns_to_sync":["link_id","category","scope","audience","title","description","keywords_text"]})
except Exception as e: print(e)
for _ in range(60):
    i=W.vector_search_indexes.get_index(f"{S}.doc_links_idx"); print(i.status.ready, i.status.message); 
    if i.status.ready: break
    time.sleep(20)
