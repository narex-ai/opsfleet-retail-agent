import tempfile
import unittest
from pathlib import Path

from retail_agent.reports import SavedReportLibrary, parse_delete_term


class SavedReportLibraryTests(unittest.TestCase):
    def test_confirmation_flow_deletes_only_owner_reports(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            library = SavedReportLibrary(Path(temp_dir) / "reports.json")
            own = library.save_report("manager_a", "Client X spend", "SELECT 1", "Client X revenue")
            other = library.save_report("manager_b", "Client X spend", "SELECT 1", "Client X revenue")

            token, count, term = library.request_delete("manager_a", "Delete all reports mentioning Client X")
            self.assertEqual(term, "Client X")
            self.assertEqual(count, 1)
            deleted, _ = library.confirm_delete("manager_a", token)
            self.assertEqual(deleted, 1)

            remaining = library._load()
            self.assertEqual([record["id"] for record in remaining], [other])
            self.assertNotEqual(own, other)

    def test_parse_delete_term(self):
        self.assertEqual(parse_delete_term("Delete all reports mentioning Client X."), "Client X")


if __name__ == "__main__":
    unittest.main()
