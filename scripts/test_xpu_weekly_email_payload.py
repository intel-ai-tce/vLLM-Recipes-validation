"""Power Automate Teams webhook compatibility for XPU and Xeon weekly reports."""
import json
import unittest

from send_teams_report import build_payloads


class WeeklyEmailPayloadTests(unittest.TestCase):
    def notification(self):
        return {
            "date": "2026-11-29", "tested": 3, "passed": 1, "failed": 1,
            "skipped": 1, "new_failures": [], "recovered_models": [],
            "exact_report_url": "https://github.com/example/repo/actions/runs/1",
            "report_url": "https://github.com/example/repo/actions/runs/1",
            "latest_run_url": "https://github.com/example/repo/actions/runs/2",
            "performance": {"output_throughput": {"rows": []}},
        }

    def test_xpu_modes(self):
        for mode in ("baseline", "comparison"):
            with self.subTest(mode=mode):
                n = self.notification()
                n.update(report_type="xpu_weekly", comparison_mode=mode,
                         hardware="arc_pro_b70", runner_tag="4c", runner_name="b70-4c",
                         email_subject=f"XPU {mode} 4c", email_html="<h2>All model results</h2>")
                payloads = build_payloads(n)
                self.assertEqual(len(payloads), 1)
                p = payloads[0]
                self.assertEqual(p["type"], "message")
                self.assertEqual(p["attachments"][0]["contentType"], "application/vnd.microsoft.card.adaptive")
                self.assertIn("Weekly comparison published successfully", json.dumps(p))
                self.assertEqual(p["email_subject"], n["email_subject"])
                self.assertEqual(p["email_html"], n["email_html"])
                body = p["attachments"][0]["content"]["body"]
                self.assertEqual(body[0]["text"], n["email_subject"])
                self.assertEqual(body[2]["facts"][0]["value"], n["date"])
                self.assertIn({"title": "Skipped", "value": "1"}, body[2]["facts"])
                if mode == "baseline":
                    self.assertNotIn("New failures", [f["title"] for f in body[2]["facts"]])

    def test_missing_xpu_html_or_subject(self):
        for field in ("email_subject", "email_html"):
            n = self.notification()
            n.update(report_type="xpu_weekly", email_subject="XPU", email_html="<p>Report</p>")
            n.pop(field)
            with self.assertRaisesRegex(ValueError, field):
                build_payloads(n)

    def test_legacy_xeon_payload(self):
        n = self.notification()
        p, = build_payloads(n)
        self.assertNotIn("email_subject", p)
        self.assertIn("Xeon 6 Weekly vLLM Recipes Validation", p["email_html"])
        self.assertEqual(p["attachments"][0]["content"]["body"][2]["facts"][0]["value"], n["date"])
        self.assertIn("Weekly comparison published successfully", json.dumps(p))


if __name__ == "__main__":
    unittest.main()
