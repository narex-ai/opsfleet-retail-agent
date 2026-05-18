"""BigQuery runner with read-only query execution controls."""

from __future__ import annotations

import logging
from typing import Any


class BigQueryRunner:
    """Execute read-only queries against the public thelook_ecommerce dataset."""

    def __init__(
        self,
        project_id: str | None = None,
        dataset_id: str = "bigquery-public-data.thelook_ecommerce",
        max_query_bytes: int = 1_000_000_000,
    ) -> None:
        try:
            from google.cloud import bigquery
        except ImportError as exc:
            raise RuntimeError("google-cloud-bigquery is required for BigQuery mode. Run `pip install -r requirements.txt`.") from exc

        self._bigquery = bigquery
        self.client = bigquery.Client(project=project_id)
        self.dataset_id = dataset_id
        self.max_query_bytes = max_query_bytes
        logging.info("BigQuery client initialized for dataset %s", dataset_id)

    def execute_query(self, sql_query: str, max_rows: int = 100) -> Any:
        job_config = self._bigquery.QueryJobConfig(
            maximum_bytes_billed=self.max_query_bytes,
            use_query_cache=True,
        )
        query_job = self.client.query(sql_query, job_config=job_config)
        dataframe = query_job.result(max_results=max_rows).to_dataframe()
        logging.info("BigQuery query completed with %s rows", len(dataframe))
        return dataframe

    def dry_run(self, sql_query: str) -> int:
        job_config = self._bigquery.QueryJobConfig(dry_run=True, use_query_cache=False)
        query_job = self.client.query(sql_query, job_config=job_config)
        return int(query_job.total_bytes_processed or 0)

    def get_table_schema(self, table_name: str) -> list[dict[str, str]]:
        table = self.client.get_table(f"{self.dataset_id}.{table_name}")
        return [
            {
                "name": field.name,
                "type": field.field_type,
                "mode": field.mode,
                "description": field.description or "",
            }
            for field in table.schema
        ]
