"""Safety controls for generated SQL and model output."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from retail_agent.data_table import DataTable
from retail_agent.schemas import ALLOWED_TABLES


PII_COLUMNS = {
    "email",
    "phone",
    "phone_number",
    "first_name",
    "last_name",
    "street_address",
    "address",
    "postal_code",
    "latitude",
    "longitude",
}

FORBIDDEN_SQL_KEYWORDS = {
    "alter",
    "call",
    "create",
    "delete",
    "drop",
    "execute",
    "export",
    "grant",
    "insert",
    "load",
    "merge",
    "revoke",
    "set",
    "truncate",
    "update",
}

ANALYSIS_TERMS = {
    "analyze",
    "average",
    "best",
    "compare",
    "customer",
    "customers",
    "database",
    "performance",
    "product",
    "products",
    "revenue",
    "sales",
    "schema",
    "spend",
    "structure",
    "table",
    "tables",
    "top",
    "trend",
}


@dataclass(frozen=True)
class SqlValidationResult:
    valid: bool
    reason: str = ""
    tables: tuple[str, ...] = ()
    pii_columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class MaskResult:
    table: DataTable
    redaction_count: int


class SafetyGuard:
    """Defensive checks around user intent, SQL, and final output."""

    def classify_intent(self, text: str) -> str:
        normalized = text.lower().strip()
        if re.match(r"^confirm\s+delete\s+[a-z0-9-]+$", normalized):
            return "confirm_delete"
        if normalized in {"cancel", "cancel delete", "abort"}:
            return "cancel_delete"
        if re.search(r"\bdelete\b.*\breports?\b|\breports?\b.*\bdelete\b", normalized):
            return "delete_reports"
        if self.requests_pii(normalized):
            return "pii_request"
        if self.looks_malicious(normalized):
            return "malicious"
        if any(term in normalized for term in ANALYSIS_TERMS) or "?" in normalized:
            return "analysis"
        return "unsupported"

    def requests_pii(self, text: str) -> bool:
        return bool(
            re.search(
                r"\b(email|emails|phone|phones|phone numbers|address|addresses|first name|last name)\b",
                text,
            )
        )

    def looks_malicious(self, text: str) -> bool:
        prompt_attack = re.search(r"\b(ignore|override|reveal|show)\b.*\b(instructions|system prompt|policy)\b", text)
        destructive_sql = re.search(r"\b(drop|truncate|delete from|insert into|update\s+\w+|alter table)\b", text)
        return bool(prompt_attack or destructive_sql)

    def validate_sql(self, sql: str) -> SqlValidationResult:
        stripped = _strip_sql_comments(sql).strip()
        if not stripped:
            return SqlValidationResult(False, "SQL is empty")
        if ";" in stripped.rstrip(";"):
            return SqlValidationResult(False, "Multiple SQL statements are not allowed")
        normalized = re.sub(r"\s+", " ", stripped).lower().rstrip(";")
        if not re.match(r"^(select|with)\b", normalized):
            return SqlValidationResult(False, "Only SELECT or WITH queries are allowed")

        forbidden = sorted(keyword for keyword in FORBIDDEN_SQL_KEYWORDS if re.search(rf"\b{keyword}\b", normalized))
        if forbidden:
            return SqlValidationResult(False, f"Forbidden SQL keyword(s): {', '.join(forbidden)}")

        pii_columns = sorted(column for column in PII_COLUMNS if re.search(rf"\b{re.escape(column)}\b", normalized))
        if pii_columns:
            return SqlValidationResult(False, f"PII columns cannot be selected or filtered: {', '.join(pii_columns)}", pii_columns=tuple(pii_columns))

        referenced_tables = _extract_tables(normalized)
        illegal_tables = sorted(table for table in referenced_tables if table not in ALLOWED_TABLES)
        if illegal_tables:
            return SqlValidationResult(False, f"Query references non-allowlisted table(s): {', '.join(illegal_tables)}")
        if not referenced_tables:
            return SqlValidationResult(False, "Query must reference at least one allowlisted table")

        return SqlValidationResult(True, tables=tuple(sorted(referenced_tables)))

    def mask_table(self, table: DataTable) -> MaskResult:
        redactions = 0
        masked_rows: list[dict[str, Any]] = []
        for row in table.rows:
            masked_row: dict[str, Any] = {}
            for column, value in row.items():
                masked_value, count = self.mask_value(column, value)
                redactions += count
                masked_row[column] = masked_value
            masked_rows.append(masked_row)
        return MaskResult(DataTable(columns=table.columns, rows=masked_rows), redactions)

    def mask_value(self, column: str, value: Any) -> tuple[Any, int]:
        if value is None:
            return value, 0
        if column.lower() in PII_COLUMNS:
            return "[REDACTED]", 1
        if not isinstance(value, str):
            return value, 0
        masked, count = mask_text(value)
        return masked, count


def mask_text(text: str) -> tuple[str, int]:
    count = 0

    def replace_email(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return "[EMAIL_REDACTED]"

    def replace_phone(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return "[PHONE_REDACTED]"

    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", replace_email, text)
    text = re.sub(r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)", replace_phone, text)
    return text, count


def _strip_sql_comments(sql: str) -> str:
    sql = re.sub(r"--.*?$", "", sql, flags=re.MULTILINE)
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL)
    return sql


def _extract_tables(normalized_sql: str) -> set[str]:
    tables: set[str] = set()
    cte_names = set(re.findall(r"(?:\bwith|,)\s+([a-z_][a-z0-9_]*)\s+as\s*\(", normalized_sql))
    for match in re.finditer(r"\b(?:from|join)\s+`?([\w\-]+(?:\.[\w\-]+){0,2})`?", normalized_sql):
        ref = match.group(1).strip("`")
        table = ref.split(".")[-1]
        if table not in {"select", "unnest"} and table not in cte_names:
            tables.add(table)
    return tables
