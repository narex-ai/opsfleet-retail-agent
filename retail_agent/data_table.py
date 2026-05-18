"""Small table abstraction used by the agent and tests.

The production runner returns pandas DataFrames, but keeping the core agent on a
plain list-of-dicts shape lets the safety and reporting code run without a live
BigQuery connection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


@dataclass
class DataTable:
    columns: list[str]
    rows: list[dict[str, Any]]

    @classmethod
    def empty(cls) -> "DataTable":
        return cls(columns=[], rows=[])

    @classmethod
    def from_any(cls, value: Any) -> "DataTable":
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.empty()
        if hasattr(value, "to_dict"):
            rows = value.to_dict(orient="records")
            columns = [str(column) for column in getattr(value, "columns", [])]
            if not columns and rows:
                columns = list(rows[0].keys())
            return cls(columns=columns, rows=[dict(row) for row in rows])
        if isinstance(value, Iterable) and not isinstance(value, (str, bytes, dict)):
            rows = [dict(row) for row in value]
            columns = list(rows[0].keys()) if rows else []
            return cls(columns=columns, rows=rows)
        raise TypeError(f"Unsupported table value: {type(value)!r}")

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def is_empty(self) -> bool:
        return not self.rows

    def limited(self, max_rows: int) -> "DataTable":
        return DataTable(columns=self.columns, rows=self.rows[:max_rows])

    def to_records(self, max_rows: int | None = None) -> list[dict[str, Any]]:
        rows = self.rows if max_rows is None else self.rows[:max_rows]
        return [dict(row) for row in rows]

    def to_markdown(self, max_rows: int = 10) -> str:
        if not self.columns:
            return "_No rows returned._"

        rows = self.rows[:max_rows]
        widths = {column: len(str(column)) for column in self.columns}
        for row in rows:
            for column in self.columns:
                widths[column] = max(widths[column], len(_format_cell(row.get(column, ""))))

        header = "| " + " | ".join(str(column).ljust(widths[column]) for column in self.columns) + " |"
        separator = "| " + " | ".join("-" * widths[column] for column in self.columns) + " |"
        body = [
            "| "
            + " | ".join(_format_cell(row.get(column, "")).ljust(widths[column]) for column in self.columns)
            + " |"
            for row in rows
        ]
        if self.row_count > max_rows:
            body.append(f"| ... {self.row_count - max_rows} more rows |" + " |" * (len(self.columns) - 1))
        return "\n".join([header, separator, *body])

    def to_prompt_preview(self, max_rows: int = 20) -> str:
        if not self.rows:
            return "[]"
        records = self.to_records(max_rows=max_rows)
        return str(records)


def _format_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)
