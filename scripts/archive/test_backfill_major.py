"""Fast, offline checks for backfill archive parsing."""
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backfill_major


class TestBackfillMajor(unittest.TestCase):
    def test_platform_artifact_names(self):
        self.assertIsNotNone(backfill_major.ARTIFACTS["xeon6"].fullmatch("xeon6-major-35-1"))
        self.assertIsNotNone(backfill_major.ARTIFACTS["xeon7"].fullmatch("xeon7-major-validated-24-2"))
        self.assertIsNotNone(backfill_major.ARTIFACTS["xpu"].fullmatch("xpu-arc_pro_b70-major-12-1"))
        self.assertIsNone(backfill_major.ARTIFACTS["xeon6"].fullmatch("xeon6-sweep-1-1"))

    def test_summary_extraction(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("weekly-summary.json", json.dumps({
                "run_id": "major-12-attempt-1", "tested": 2, "passed": 1,
                "failed": 1, "models": [
                    {"model": "model-a", "status": "PASS"},
                    {"model": "model-b", "status": "FAIL"}]}))
        summary = backfill_major.summarize_zip(output.getvalue())
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["model_results"][1]["status"], "FAIL")

    def test_no_summary(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("file.txt", "example")
        self.assertFalse(backfill_major.summarize_zip(output.getvalue())["summary_found"])


if __name__ == "__main__":
    unittest.main()
