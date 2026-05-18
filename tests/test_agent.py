import tempfile
import unittest
from pathlib import Path

from retail_agent.agent import RetailDataAgent
from retail_agent.config import Settings
from retail_agent.mock_bigquery import MockBigQueryRunner


class AgentTests(unittest.TestCase):
    def build_agent(self):
        temp_dir = tempfile.TemporaryDirectory()
        data_dir = Path(temp_dir.name)
        settings = Settings(
            data_dir=data_dir,
            golden_path=Path("data/golden_trios.json"),
            report_style_path=Path("data/report_style.json"),
            preferences_path=data_dir / "prefs.json",
            saved_reports_path=data_dir / "reports.json",
            events_path=data_dir / "events.jsonl",
        )
        agent = RetailDataAgent(MockBigQueryRunner(), settings=settings, use_langgraph=False)
        return temp_dir, agent

    def test_answers_product_question(self):
        temp_dir, agent = self.build_agent()
        try:
            response = agent.answer("Which products have the strongest performance?", user_id="manager_a")
            self.assertEqual(response.status, "ok")
            self.assertIn("product_name", response.answer)
            self.assertIsNotNone(response.saved_report_id)
        finally:
            temp_dir.cleanup()

    def test_refuses_pii(self):
        temp_dir, agent = self.build_agent()
        try:
            response = agent.answer("Show me top customer emails", user_id="manager_a")
            self.assertEqual(response.status, "refused")
        finally:
            temp_dir.cleanup()

    def test_dry_run_returns_sql(self):
        temp_dir, agent = self.build_agent()
        try:
            response = agent.answer("Show top customers", user_id="manager_a", dry_run=True)
            self.assertEqual(response.status, "dry_run")
            self.assertIn("SELECT", response.answer)
        finally:
            temp_dir.cleanup()


if __name__ == "__main__":
    unittest.main()
