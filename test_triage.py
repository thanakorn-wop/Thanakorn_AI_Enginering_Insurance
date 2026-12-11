import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from evaluate import evaluate
from triage import SAMPLES, run


class TriageTests(unittest.TestCase):
    def setUp(self):
        self.complete = SAMPLES[5]["case"].copy()

    def test_five_reference_cases(self):
        self.assertEqual(evaluate("rules")["all_checked_criteria_passed"], 5)

    def test_theft_documents_change_route(self):
        case = self.complete
        self.assertEqual(run(case)["output"]["Recommended Routing"], "Standard processing")
        case["documents"] = [d for d in case["documents"] if d != "police report"]
        self.assertEqual(run(case)["output"]["Missing Information"], ["police report"])
        self.assertEqual(run(case)["output"]["Recommended Routing"], "Manual review")

    def test_filing_boundary_and_reasons(self):
        case = dict(self.complete, incident_date="2026-01-01")
        for day, status, explanation, route in [
            ("2026-01-31","unverified","","Standard processing"),
            ("2026-02-01","unverified","","Manual review"),
            ("2026-02-01","unverified","Reported delay","Manual review"),
            ("2026-02-01","valid","Officer verified disruption","Standard processing"),
            ("2026-02-01","no_valid_reason","","Rejection review"),
        ]:
            with self.subTest(day=day,status=status,reason=explanation):
                r = run(dict(case,submitted_date=day,late_status=status,late_reason=explanation))
                self.assertEqual(r["output"]["Recommended Routing"],route)

    def test_uncertain_facts_dates_and_observations(self):
        for change, route in [({"observations":["conflicting_info"]},"Manual review"),
                              ({"event":"unknown"},"Manual review"), ({"submitted_date":""},"Manual review"),
                              ({"submitted_date":"2025-01-01"},"Manual review"),
                              ({"observations":["inconsistent_story"]},"Fraud review"),
                              ({"observations":["weak_evidence"]},"Manual review")]:
            with self.subTest(change=change):
                self.assertEqual(run(dict(self.complete,**change))["output"]["Recommended Routing"],route)

    def test_invalid_case_data(self):
        for change in [{"incident_date":"2026-02-30"},{"claim_id":""},{"documents":"police report"},
                       {"observations":["random"]},{"late_status":"valid","late_reason":""}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                run(dict(self.complete,**change))

    @patch.dict("os.environ", {"OPENAI_API_KEY":"synthetic-test","OLLAMA_MODEL":"synthetic-test"})
    @patch("triage.urlopen")
    def test_both_provider_protocols_preserve_rule_fields(self, post):
        draft = {"summary":"Reported theft.", "explanation":"Rule 4 supports standard processing.",
                 "rule_ids":[4]}
        for provider in ["openai","ollama"]:
            msg = {"content":json.dumps(draft)}
            envelope = {"choices":[{"message":msg}]} if provider == "openai" else {"message":msg}
            post.return_value = io.BytesIO(json.dumps(envelope).encode())
            result = run(self.complete,provider)
            request = json.loads(post.call_args.args[0].data)
            self.assertNotIn(self.complete["customer"],request["messages"][1]["content"])
            self.assertNotIn(self.complete["claim_id"],request["messages"][1]["content"])
            self.assertEqual(result["mode"],"rules + AI draft")
            self.assertEqual(result["output"]["Claim Summary"],draft["summary"])
            self.assertEqual(result["output"]["Reasoning"],draft["explanation"])
            base = run(self.complete)["output"]
            for k in set(base) - {"Claim Summary","Reasoning"}:
                self.assertEqual(base[k],result["output"][k])

    @patch.dict("os.environ", {"OPENAI_API_KEY":"synthetic-test"})
    @patch("triage.urlopen")
    def test_bad_drafts_fall_back(self, post):
        for content in ["not JSON", json.dumps({"summary":"Test","explanation":"Test","rule_ids":[88]}),
                        json.dumps({"summary":"Hello","explanation":"Check","rule_ids":[1],"route":"changed"})]:
            post.return_value = io.BytesIO(json.dumps({"choices":[{"message":{"content":content}}]}).encode())
            result = run(self.complete,"openai")
            self.assertEqual(result["mode"],"rules fallback")
            self.assertEqual(result["output"],run(self.complete)["output"])

    @patch.dict("os.environ", {"OPENAI_API_KEY":"synthetic-test"})
    @patch("triage.urlopen", side_effect=HTTPError("https://example.invalid",429,"",{},None))
    def test_http_429(self, post):
        result = run(self.complete,"openai")
        self.assertEqual(result["mode"],"rules fallback")
        self.assertIn("429",result["notice"])

    def test_missing_config(self):
        with patch.dict("os.environ",{},clear=True):
            for provider in ("openai","ollama"):
                self.assertEqual(run(self.complete,provider)["mode"],"rules fallback")


if __name__ == "__main__":
    unittest.main()

