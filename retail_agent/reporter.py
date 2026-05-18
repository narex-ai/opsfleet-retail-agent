"""Turn query results into executive-friendly reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from retail_agent.data_table import DataTable
from retail_agent.safety import mask_text


class ReportComposer:
    def __init__(self, style_path: Path):
        self.style_path = style_path

    def compose(
        self,
        question: str,
        sql: str | None,
        table: DataTable,
        preference: dict[str, str],
        rationale: str,
        schema_markdown: str | None = None,
    ) -> str:
        style = self._load_style()
        tone = style.get("tone", "concise executive")
        if schema_markdown:
            report = f"Using the current {tone} style, here is the database structure:\n\n{schema_markdown}"
            return mask_text(report)[0]
        if table.is_empty:
            report = (
                f"No rows came back for this question after a retry. The safest read is that the filters may be too narrow.\n\n"
                f"Query intent: {rationale}\n\nSQL reviewed:\n```sql\n{sql}\n```"
            )
            return mask_text(report)[0]

        bullets = self._insight_bullets(table, rationale)
        if preference.get("format") == "table":
            report = f"{style.get('opening', 'Here is the analysis:')}\n\n{table.to_markdown(max_rows=10)}\n\n{bullets}\n\nSQL reviewed:\n```sql\n{sql}\n```"
        else:
            report = f"{style.get('opening', 'Here is the analysis:')}\n\n{bullets}\n\n{table.to_markdown(max_rows=8)}\n\nSQL reviewed:\n```sql\n{sql}\n```"
        return mask_text(report)[0]

    def _insight_bullets(self, table: DataTable, rationale: str) -> str:
        first = table.rows[0]
        numeric_columns = [
            column
            for column in table.columns
            if any(isinstance(row.get(column), (int, float)) for row in table.rows)
        ]
        lines = [f"- Query logic: {rationale}", f"- Returned {table.row_count} grouped row(s)."]
        if first:
            lead = ", ".join(f"{key}={_format_value(value)}" for key, value in list(first.items())[:4])
            lines.append(f"- Leading row: {lead}.")
        for column in numeric_columns[:2]:
            values = [row.get(column) for row in table.rows if isinstance(row.get(column), (int, float))]
            if values:
                lines.append(f"- {column}: total {_format_value(sum(values))}, average {_format_value(sum(values) / len(values))}.")
        return "\n".join(lines)

    def _load_style(self) -> dict[str, Any]:
        if not self.style_path.exists():
            return {"tone": "concise executive", "opening": "Here is the analysis:"}
        with self.style_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)


def _format_value(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)
