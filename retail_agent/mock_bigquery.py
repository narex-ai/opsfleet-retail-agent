"""Deterministic BigQuery-like runner used by tests and offline evaluation."""

from __future__ import annotations

from retail_agent.data_table import DataTable
from retail_agent.schemas import STATIC_SCHEMAS


class MockBigQueryRunner:
    dataset_id = "bigquery-public-data.thelook_ecommerce"

    def execute_query(self, sql_query: str, max_rows: int = 100) -> DataTable:
        normalized = sql_query.lower()
        if "date_trunc" in normalized or "month" in normalized:
            return DataTable(
                columns=["month", "orders", "revenue", "average_item_price"],
                rows=[
                    {"month": "2024-12-01", "orders": 1842, "revenue": 153240.55, "average_item_price": 83.19},
                    {"month": "2024-11-01", "orders": 1760, "revenue": 146810.20, "average_item_price": 83.41},
                    {"month": "2024-10-01", "orders": 1695, "revenue": 139500.10, "average_item_price": 82.30},
                ][:max_rows],
            )
        if "products" in normalized or "product_name" in normalized:
            return DataTable(
                columns=["product_id", "product_name", "category", "brand", "units_sold", "revenue", "gross_margin_estimate"],
                rows=[
                    {"product_id": 18291, "product_name": "Classic Hoodie", "category": "Outerwear", "brand": "Allegra", "units_sold": 832, "revenue": 49120.40, "gross_margin_estimate": 18010.20},
                    {"product_id": 7219, "product_name": "Slim Denim", "category": "Jeans", "brand": "DenimWorks", "units_sold": 615, "revenue": 38925.00, "gross_margin_estimate": 12144.50},
                    {"product_id": 4431, "product_name": "Everyday Tee", "category": "Tops", "brand": "Northstar", "units_sold": 1044, "revenue": 31320.00, "gross_margin_estimate": 9700.00},
                ][:max_rows],
            )
        if "state" in normalized:
            return DataTable(
                columns=["state", "order_count", "revenue", "average_order_value"],
                rows=[
                    {"state": "California", "order_count": 1203, "revenue": 98425.50, "average_order_value": 81.82},
                    {"state": "Texas", "order_count": 902, "revenue": 73110.00, "average_order_value": 81.05},
                    {"state": "New York", "order_count": 870, "revenue": 71200.75, "average_order_value": 81.84},
                ][:max_rows],
            )
        return DataTable(
            columns=["customer_id", "order_count", "total_spend", "average_item_price", "last_purchase_date"],
            rows=[
                {"customer_id": 10933, "order_count": 18, "total_spend": 2842.40, "average_item_price": 157.91, "last_purchase_date": "2024-12-12"},
                {"customer_id": 8842, "order_count": 15, "total_spend": 2511.95, "average_item_price": 167.46, "last_purchase_date": "2024-11-28"},
                {"customer_id": 3911, "order_count": 13, "total_spend": 2320.10, "average_item_price": 178.47, "last_purchase_date": "2024-12-02"},
            ][:max_rows],
        )

    def get_table_schema(self, table_name: str) -> list[dict[str, str]]:
        return [
            {"name": name, "type": field_type, "mode": "NULLABLE", "description": description}
            for name, field_type, description in STATIC_SCHEMAS[table_name]
        ]
