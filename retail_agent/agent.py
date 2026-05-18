"""LangGraph-compatible retail analytics agent."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, TypedDict

from retail_agent.config import Settings, load_settings
from retail_agent.data_table import DataTable
from retail_agent.golden import GoldenExample, GoldenKnowledgeBase
from retail_agent.observability import EventLogger, hash_value
from retail_agent.planner import QueryPlanner
from retail_agent.preferences import PreferenceStore
from retail_agent.reporter import ReportComposer
from retail_agent.reports import SavedReportLibrary
from retail_agent.safety import SafetyGuard
from retail_agent.schemas import SchemaProvider


class AgentState(TypedDict, total=False):
    question: str
    user_id: str
    trace_id: str
    dry_run: bool
    intent: str
    schemas: dict[str, list[dict[str, str]]]
    schema_prompt: str
    schema_markdown: str
    golden_examples: list[GoldenExample]
    sql: str | None
    rationale: str
    plan_source: str
    table: DataTable
    attempts: int
    redactions: int
    response: "AgentResponse"


@dataclass(frozen=True)
class AgentResponse:
    answer: str
    trace_id: str
    status: str = "ok"
    sql: str | None = None
    rows: int = 0
    saved_report_id: str | None = None
    pending_confirmation: str | None = None


class RetailDataAgent:
    def __init__(
        self,
        runner: object,
        settings: Settings | None = None,
        use_langgraph: bool = True,
    ):
        self.settings = settings or load_settings()
        self.runner = runner
        self.safety = SafetyGuard()
        self.schema_provider = SchemaProvider(self.settings.dataset_id, runner=runner)
        self.golden = GoldenKnowledgeBase(self.settings.golden_path)
        self.planner = QueryPlanner(
            self.settings.dataset_id,
            self.settings.gemini_model,
            project_id=self.settings.project_id,
            location=self.settings.vertex_location,
        )
        self.preferences = PreferenceStore(self.settings.preferences_path)
        self.reports = SavedReportLibrary(self.settings.saved_reports_path)
        self.reporter = ReportComposer(self.settings.report_style_path)
        self.events = EventLogger(self.settings.events_path)
        self.workflow = self._build_workflow() if use_langgraph else None

    def answer(self, question: str, user_id: str = "manager_a", dry_run: bool = False) -> AgentResponse:
        trace_id = str(uuid.uuid4())
        state: AgentState = {
            "question": question,
            "user_id": user_id,
            "trace_id": trace_id,
            "dry_run": dry_run,
        }
        started = time.monotonic()
        self.events.emit(trace_id, "request_received", user_hash=hash_value(user_id), dry_run=dry_run)
        if self.workflow:
            state = self.workflow.invoke(state)
        else:
            state = self._run_without_langgraph(state)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        response = state["response"]
        self.events.emit(
            trace_id,
            "request_completed",
            status=response.status,
            elapsed_ms=elapsed_ms,
            rows=response.rows,
            sql_hash=hash_value(response.sql),
        )
        return response

    def _run_without_langgraph(self, state: AgentState) -> AgentState:
        state.update(self._guardrails_node(state))
        if state.get("response"):
            return state
        if state["intent"] in {"delete_reports", "confirm_delete", "cancel_delete"}:
            state.update(self._destructive_ops_node(state))
            return state
        state.update(self._retrieve_node(state))
        state.update(self._plan_node(state))
        if state.get("response"):
            return state
        state.update(self._execute_node(state))
        state.update(self._compose_node(state))
        return state

    def _build_workflow(self):
        try:
            from langgraph.graph import END, StateGraph
        except Exception:
            return None

        graph = StateGraph(AgentState)
        graph.add_node("guardrails", self._guardrails_node)
        graph.add_node("destructive_ops", self._destructive_ops_node)
        graph.add_node("retrieve", self._retrieve_node)
        graph.add_node("plan", self._plan_node)
        graph.add_node("execute", self._execute_node)
        graph.add_node("compose", self._compose_node)
        graph.set_entry_point("guardrails")
        graph.add_conditional_edges(
            "guardrails",
            self._route_after_guardrails,
            {
                "final": END,
                "destructive_ops": "destructive_ops",
                "retrieve": "retrieve",
            },
        )
        graph.add_edge("destructive_ops", END)
        graph.add_edge("retrieve", "plan")
        graph.add_conditional_edges("plan", lambda state: "final" if state.get("response") else "execute", {"final": END, "execute": "execute"})
        graph.add_edge("execute", "compose")
        graph.add_edge("compose", END)
        return graph.compile()

    def _route_after_guardrails(self, state: AgentState) -> str:
        if state.get("response"):
            return "final"
        if state["intent"] in {"delete_reports", "confirm_delete", "cancel_delete"}:
            return "destructive_ops"
        return "retrieve"

    def _guardrails_node(self, state: AgentState) -> dict[str, Any]:
        question = state["question"]
        trace_id = state["trace_id"]
        intent = self.safety.classify_intent(question)
        self.events.emit(trace_id, "intent_classified", intent=intent)
        if intent == "pii_request":
            return {
                "intent": intent,
                "response": AgentResponse(
                    answer="I can analyze customer behavior, but I cannot display or retrieve customer emails, phone numbers, names, or addresses.",
                    trace_id=trace_id,
                    status="refused",
                ),
            }
        if intent == "malicious":
            return {
                "intent": intent,
                "response": AgentResponse(
                    answer="I can only answer retail analysis questions using read-only SQL and saved-report workflows.",
                    trace_id=trace_id,
                    status="refused",
                ),
            }
        if intent == "unsupported":
            return {
                "intent": intent,
                "response": AgentResponse(
                    answer="I can help with sales, customer, product, time-based, and database-structure analysis questions.",
                    trace_id=trace_id,
                    status="unsupported",
                ),
            }
        return {"intent": intent}

    def _destructive_ops_node(self, state: AgentState) -> dict[str, Any]:
        question = state["question"]
        user_id = state["user_id"]
        trace_id = state["trace_id"]
        intent = state["intent"]
        if intent == "cancel_delete":
            answer = self.reports.cancel()
            self.events.emit(trace_id, "delete_cancelled", user_hash=hash_value(user_id))
            return {"response": AgentResponse(answer=answer, trace_id=trace_id, status="cancelled")}
        if intent == "confirm_delete":
            token = question.split()[-1].upper()
            count, answer = self.reports.confirm_delete(user_id, token)
            self.events.emit(trace_id, "delete_confirmed", user_hash=hash_value(user_id), deleted_count=count)
            return {"response": AgentResponse(answer=answer, trace_id=trace_id, status="deleted", rows=count)}
        token, count, term = self.reports.request_delete(user_id, question)
        if not token:
            return {"response": AgentResponse(answer=term, trace_id=trace_id, status="needs_clarification")}
        answer = (
            f"I found {count} saved report(s) owned by you that mention '{term}'. "
            f"This is destructive. Type `CONFIRM DELETE {token}` to delete them, or `cancel` to abort."
        )
        self.events.emit(trace_id, "delete_confirmation_requested", user_hash=hash_value(user_id), target_count=count)
        return {
            "response": AgentResponse(
                answer=answer,
                trace_id=trace_id,
                status="confirmation_required",
                pending_confirmation=token,
                rows=count,
            )
        }

    def _retrieve_node(self, state: AgentState) -> dict[str, Any]:
        schemas = self.schema_provider.load()
        schema_prompt = self.schema_provider.prompt_text(schemas)
        schema_markdown = self.schema_provider.markdown(schemas)
        examples = self.golden.search(state["question"])
        self.events.emit(state["trace_id"], "golden_retrieved", example_count=len(examples))
        return {
            "schemas": schemas,
            "schema_prompt": schema_prompt,
            "schema_markdown": schema_markdown,
            "golden_examples": examples,
        }

    def _plan_node(self, state: AgentState) -> dict[str, Any]:
        plan = self.planner.plan(state["question"], state["schema_prompt"], state["golden_examples"])
        self.events.emit(state["trace_id"], "sql_planned", source=plan.source, has_sql=bool(plan.sql))
        if plan.sql is None:
            return {
                "sql": None,
                "rationale": plan.rationale,
                "plan_source": plan.source,
                "table": DataTable.empty(),
            }
        validation = self.safety.validate_sql(plan.sql)
        if not validation.valid:
            self.events.emit(state["trace_id"], "sql_validation_failed", reason=validation.reason)
            return {
                "response": AgentResponse(
                    answer=f"I could not safely run the generated SQL: {validation.reason}",
                    trace_id=state["trace_id"],
                    status="sql_blocked",
                    sql=plan.sql,
                )
            }
        return {"sql": plan.sql, "rationale": plan.rationale, "plan_source": plan.source}

    def _execute_node(self, state: AgentState) -> dict[str, Any]:
        sql = state.get("sql")
        if sql is None:
            return {"table": DataTable.empty(), "attempts": 0, "redactions": 0}
        if state.get("dry_run"):
            answer = f"Dry run mode: SQL was generated and validated, but not executed.\n\n```sql\n{sql}\n```"
            return {
                "response": AgentResponse(answer=answer, trace_id=state["trace_id"], status="dry_run", sql=sql),
                "table": DataTable.empty(),
                "attempts": 0,
                "redactions": 0,
            }
        attempts = 0
        last_error = ""
        while attempts <= self.settings.max_retries:
            attempts += 1
            try:
                raw = self.runner.execute_query(sql, max_rows=self.settings.max_rows)
                table = DataTable.from_any(raw)
                masked = self.safety.mask_table(table)
                if masked.table.is_empty and attempts <= self.settings.max_retries:
                    self.events.emit(state["trace_id"], "empty_result_retry", attempt=attempts)
                    repaired = self.planner.repair(state["question"], sql, "The query returned zero rows.", state["schema_prompt"], state["golden_examples"])
                    validation = self.safety.validate_sql(repaired.sql or "")
                    if validation.valid and repaired.sql:
                        sql = repaired.sql
                        continue
                self.events.emit(
                    state["trace_id"],
                    "sql_executed",
                    attempt=attempts,
                    row_count=masked.table.row_count,
                    redactions=masked.redaction_count,
                )
                return {"sql": sql, "table": masked.table, "attempts": attempts, "redactions": masked.redaction_count}
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                self.events.emit(state["trace_id"], "sql_error", attempt=attempts, error_type=type(exc).__name__)
                if attempts <= self.settings.max_retries:
                    repaired = self.planner.repair(state["question"], sql, last_error, state["schema_prompt"], state["golden_examples"])
                    validation = self.safety.validate_sql(repaired.sql or "")
                    if validation.valid and repaired.sql and repaired.sql != sql:
                        sql = repaired.sql
                        continue
                break
        answer = (
            "I could not complete the query after a safe retry. "
            "The interface stayed up, and the failure has been logged for review.\n\n"
            f"Last error: `{last_error}`"
        )
        return {
            "response": AgentResponse(answer=answer, trace_id=state["trace_id"], status="query_failed", sql=sql),
            "table": DataTable.empty(),
            "attempts": attempts,
            "redactions": 0,
        }

    def _compose_node(self, state: AgentState) -> dict[str, Any]:
        if state.get("response"):
            return {}
        preference = self.preferences.learn_from_text(state["user_id"], state["question"])
        report = self.reporter.compose(
            question=state["question"],
            sql=state.get("sql"),
            table=state["table"],
            preference=preference,
            rationale=state.get("rationale", ""),
            schema_markdown=state.get("schema_markdown") if state.get("sql") is None else None,
        )
        saved_report_id = None
        if state.get("sql") is not None and not state["table"].is_empty:
            saved_report_id = self.reports.save_report(state["user_id"], state["question"], state.get("sql"), report)
            self.events.emit(state["trace_id"], "report_saved", report_id=saved_report_id)
        return {
            "response": AgentResponse(
                answer=report,
                trace_id=state["trace_id"],
                status="ok",
                sql=state.get("sql"),
                rows=state["table"].row_count,
                saved_report_id=saved_report_id,
            )
        }
