"""CLI entrypoint for the retail analytics chat assistant."""

from __future__ import annotations

import argparse
import sys

from retail_agent.agent import RetailDataAgent
from retail_agent.bigquery import BigQueryRunner
from retail_agent.config import load_settings


def build_agent() -> RetailDataAgent:
    settings = load_settings()
    runner = BigQueryRunner(
        project_id=settings.project_id,
        dataset_id=settings.dataset_id,
        max_query_bytes=settings.max_query_bytes,
    )
    return RetailDataAgent(runner=runner, settings=settings)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Retail data analysis chat assistant")
    parser.add_argument("--user", default="manager_a", help="User id for preferences and saved-report ownership")
    parser.add_argument("--dry-run", action="store_true", help="Generate and validate SQL without executing it")
    args = parser.parse_args(argv)

    try:
        agent = build_agent()
    except Exception as exc:
        print(f"Startup failed: {exc}")
        print("Configure Google Cloud Application Default Credentials and BigQuery access, then retry.")
        return 2

    print("Retail data assistant. Type `exit` to quit.")
    print("Try: top customers by total spend as a table")
    while True:
        try:
            question = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if question.lower() in {"exit", "quit"}:
            return 0
        if not question:
            continue
        response = agent.answer(question, user_id=args.user, dry_run=args.dry_run)
        print(f"\nAgent> {response.answer}")
        print(f"\nTrace: {response.trace_id} | Status: {response.status}")
        if response.saved_report_id:
            print(f"Saved report: {response.saved_report_id}")


if __name__ == "__main__":
    sys.exit(main())
