"""Known schema hints for the required public BigQuery tables."""

from __future__ import annotations

from dataclasses import dataclass


ALLOWED_TABLES = {"orders", "order_items", "products", "users"}


STATIC_SCHEMAS: dict[str, list[tuple[str, str, str]]] = {
    "orders": [
        ("order_id", "INTEGER", "Order identifier"),
        ("user_id", "INTEGER", "Customer identifier"),
        ("status", "STRING", "Order status"),
        ("gender", "STRING", "Customer gender captured on order"),
        ("created_at", "TIMESTAMP", "Order creation timestamp"),
        ("returned_at", "TIMESTAMP", "Return timestamp"),
        ("shipped_at", "TIMESTAMP", "Shipment timestamp"),
        ("delivered_at", "TIMESTAMP", "Delivery timestamp"),
        ("num_of_item", "INTEGER", "Number of items in order"),
    ],
    "order_items": [
        ("id", "INTEGER", "Order item identifier"),
        ("order_id", "INTEGER", "Order identifier"),
        ("user_id", "INTEGER", "Customer identifier"),
        ("product_id", "INTEGER", "Product identifier"),
        ("inventory_item_id", "INTEGER", "Inventory item identifier"),
        ("status", "STRING", "Order item status"),
        ("created_at", "TIMESTAMP", "Order item creation timestamp"),
        ("shipped_at", "TIMESTAMP", "Shipment timestamp"),
        ("delivered_at", "TIMESTAMP", "Delivery timestamp"),
        ("returned_at", "TIMESTAMP", "Return timestamp"),
        ("sale_price", "FLOAT", "Item sale price"),
    ],
    "products": [
        ("id", "INTEGER", "Product identifier"),
        ("cost", "FLOAT", "Product cost"),
        ("category", "STRING", "Product category"),
        ("name", "STRING", "Product name"),
        ("brand", "STRING", "Brand"),
        ("retail_price", "FLOAT", "Listed retail price"),
        ("department", "STRING", "Department"),
        ("sku", "STRING", "Stock keeping unit"),
        ("distribution_center_id", "INTEGER", "Distribution center identifier"),
    ],
    "users": [
        ("id", "INTEGER", "Customer identifier"),
        ("first_name", "STRING", "PII - do not display"),
        ("last_name", "STRING", "PII - do not display"),
        ("email", "STRING", "PII - do not display"),
        ("age", "INTEGER", "Customer age"),
        ("gender", "STRING", "Customer gender"),
        ("state", "STRING", "Customer state"),
        ("street_address", "STRING", "PII - do not display"),
        ("postal_code", "STRING", "Customer postal code"),
        ("city", "STRING", "Customer city"),
        ("country", "STRING", "Customer country"),
        ("latitude", "FLOAT", "Location coordinate; do not display at user level"),
        ("longitude", "FLOAT", "Location coordinate; do not display at user level"),
        ("traffic_source", "STRING", "Acquisition source"),
        ("created_at", "TIMESTAMP", "User creation timestamp"),
    ],
}


@dataclass(frozen=True)
class SchemaProvider:
    dataset_id: str
    runner: object | None = None

    def load(self) -> dict[str, list[dict[str, str]]]:
        """Return BigQuery schemas, falling back to checked-in static hints."""

        if self.runner and hasattr(self.runner, "get_table_schema"):
            schemas: dict[str, list[dict[str, str]]] = {}
            try:
                for table in sorted(ALLOWED_TABLES):
                    schemas[table] = self.runner.get_table_schema(table)
                return schemas
            except Exception:
                pass
        return {
            table: [
                {"name": name, "type": field_type, "mode": "NULLABLE", "description": description}
                for name, field_type, description in fields
            ]
            for table, fields in STATIC_SCHEMAS.items()
        }

    def prompt_text(self, schemas: dict[str, list[dict[str, str]]] | None = None) -> str:
        schemas = schemas or self.load()
        lines = [f"Dataset: {self.dataset_id}", "Allowed tables:"]
        for table in sorted(schemas):
            columns = ", ".join(f"{field['name']}:{field['type']}" for field in schemas[table])
            lines.append(f"- {table}: {columns}")
        return "\n".join(lines)

    def markdown(self, schemas: dict[str, list[dict[str, str]]] | None = None) -> str:
        schemas = schemas or self.load()
        sections: list[str] = []
        for table in sorted(schemas):
            sections.append(f"### `{table}`")
            sections.append("| Column | Type | Notes |")
            sections.append("| --- | --- | --- |")
            for field in schemas[table]:
                note = field.get("description") or ""
                sections.append(f"| `{field['name']}` | `{field['type']}` | {note} |")
        return "\n".join(sections)
