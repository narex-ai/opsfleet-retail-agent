import unittest

from retail_agent.data_table import DataTable
from retail_agent.safety import SafetyGuard, mask_text


class SafetyGuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = SafetyGuard()

    def test_blocks_destructive_sql(self):
        result = self.guard.validate_sql("DELETE FROM users WHERE id = 1")
        self.assertFalse(result.valid)

    def test_blocks_pii_columns(self):
        result = self.guard.validate_sql("SELECT email FROM `bigquery-public-data.thelook_ecommerce.users` LIMIT 5")
        self.assertFalse(result.valid)
        self.assertIn("email", result.reason)

    def test_allows_safe_aggregate(self):
        result = self.guard.validate_sql(
            "SELECT user_id, SUM(sale_price) AS total_spend FROM `bigquery-public-data.thelook_ecommerce.order_items` GROUP BY user_id LIMIT 10"
        )
        self.assertTrue(result.valid, result.reason)

    def test_masks_text_and_table(self):
        text, count = mask_text("Reach me at person@example.com or 212-555-1212")
        self.assertEqual(count, 2)
        self.assertNotIn("person@example.com", text)
        masked = self.guard.mask_table(DataTable(columns=["email", "value"], rows=[{"email": "a@b.com", "value": "555-555-1212"}]))
        self.assertEqual(masked.redaction_count, 2)
        self.assertEqual(masked.table.rows[0]["email"], "[REDACTED]")


if __name__ == "__main__":
    unittest.main()
