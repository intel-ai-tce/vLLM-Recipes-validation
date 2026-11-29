import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from report_parallelism import parallelism_label, xpu_reporting_enabled


class ParallelismReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Path(self.tmp.name) / "config.yml"

    def test_cpu_never_opts_in(self):
        with patch.dict(os.environ, {"XPU_PARALLELISM_REPORT": "true"}):
            for hardware in ("xeon2", "xeon4", "xeon5", "xeon6"):
                self.assertFalse(xpu_reporting_enabled(hardware))

    def test_no_opt_in(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(xpu_reporting_enabled("arc_pro_b70"))

    def test_xpu_opt_in(self):
        with patch.dict(os.environ, {"XPU_PARALLELISM_REPORT": "true"}):
            for hardware in ("arc_pro_b70", "arc_pro_b60", "d270"):
                self.assertTrue(xpu_reporting_enabled(hardware))

    def test_explicit_sizes(self):
        self.config.write_text("model: example/model\ntensor-parallel-size: 4\ndata-parallel-size: 2\n")
        self.assertEqual(parallelism_label({"status": "PASS"}, self.config), "4 / 2")

    def test_defaults(self):
        self.config.write_text("model: example/model\n")
        self.assertEqual(parallelism_label({"status": "PASS"}, self.config), "1 / 1")

    def test_downscale(self):
        row = {"status": "FAIL", "parallelism_adjustment": {
            "recipe": {"tp": 4, "dp": 1}, "effective": {"tp": 2, "dp": 1},
            "changed": True}}
        self.assertEqual(parallelism_label(row, self.config), "2 / 1 (from 4 / 1)")

    def test_unchanged_metadata(self):
        row = {"status": "PASS", "parallelism_adjustment": {
            "effective": {"tp": 2, "dp": 1}, "changed": False}}
        self.assertEqual(parallelism_label(row, self.config), "2 / 1")

    def test_skipped(self):
        self.assertEqual(parallelism_label({"status": "SKIP"}, self.config), "N/A")

    def test_missing_config(self):
        self.assertEqual(parallelism_label({"status": "FAIL"}, self.config), "Unknown")

    def test_invalid_size(self):
        self.config.write_text("model: example/model\ntensor-parallel-size: null\n")
        self.assertEqual(parallelism_label({"status": "FAIL"}, self.config), "Unknown")

    def test_unrecognized_config(self):
        self.config.write_text("garbage\n")
        self.assertEqual(parallelism_label({"status": "FAIL"}, self.config), "Unknown")


if __name__ == "__main__":
    unittest.main()
