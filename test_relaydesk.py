"""Regression coverage for routing, review transitions, model fallback and demo parity."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
import build_demo
from evaluate import evaluate
from triage import ROOT, triage


class RoutingTests(unittest.TestCase):
    def test_conservative_routing_reduces_false_routes(self):
        results = evaluate()["results"]
        self.assertLess(results["Review-aware routing"]["false_routes"],
                        results["Top match"]["false_routes"])

    def test_model_failure_preserves_local_evidence(self):
        ticket = "Invalid_grant on our Salesforce oauth token."
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test", "RELAYDESK_MODEL": "test"}):
            with patch("triage.urlopen", side_effect=TimeoutError):
                result = triage(ticket, use_model=True)
        self.assertEqual(result["mode"], "Local fallback")
        self.assertEqual(result["runbook"]["id"], "RB-101")

    def test_model_can_only_select_an_eligible_runbook(self):
        ticket = "Invalid_grant on our Salesforce oauth token."
        payload = {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": "RB-106"}
        ]}]}
        from io import BytesIO
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test", "RELAYDESK_MODEL": "test"}):
            with patch("triage.urlopen", return_value=BytesIO(json.dumps(payload).encode())):
                result = triage(ticket, use_model=True)
        self.assertEqual(result["mode"], "Local fallback")
        self.assertEqual(result["runbook"]["id"], "RB-101")


    def test_word_forms_match_signals(self):
        result = triage("Webhooks were duplicated and events delivered twice to the order service.")
        self.assertEqual(result["runbook"]["id"], "RB-102")
        self.assertEqual(result["confidence"], "Strong match")

    def test_priority_levels(self):
        self.assertEqual(triage("URGENT: SSO login is down in production for all users.")["priority"]["level"], "P1")
        self.assertEqual(triage("Quick question about a typo on the billing page.")["priority"]["level"], "P3")
        self.assertEqual(triage("The CSV import rejects the header row.")["priority"]["level"], "P2")

    def test_abstentions_carry_a_clarifying_reply(self):
        tied = triage("A webhook event arrived twice. The connector also shows oauth token credentials errors.")
        self.assertIsNone(tied["runbook"])
        self.assertEqual(tied["tied"], ["Integrations", "Developer Platform"])
        self.assertIn("more than one possible cause", tied["draft"])
        self.assertIn("screenshot", triage("Quick question: is there a typo on the billing page?")["draft"])
        self.assertIsNone(triage("A webhook event was delivered twice.")["draft"])


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(app, "DATABASE", Path(folder) / "test.db"))
        server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{server.server_port}"

    def request(self, path, data=None):
        request = Request(self.base + path)
        if data is not None:
            request.add_header("Content-Type", "application/json")
            request.data = json.dumps(data).encode()
        try:
            with urlopen(request, timeout=4) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_approval_is_persisted_and_cannot_be_overwritten(self):
        status, row = self.request("/api/cases", {"ticket": "A webhook event was delivered twice."})
        self.assertEqual(status, 201)
        review = {"id": row["id"], "decision": "approved", "note": "Verified delivery IDs"}
        self.assertEqual(self.request("/api/review", review)[0], 200)
        self.assertEqual(self.request("/api/review", dict(review, decision="escalated"))[0], 409)
        _, saved = self.request("/api/cases")
        self.assertEqual(saved[0]["status"], "approved")
        self.assertEqual(saved[0]["note"], review["note"])

    def test_abstention_can_only_be_escalated(self):
        _, row = self.request("/api/cases", {"ticket": "Something looks wrong today."})
        review = {"id": row["id"], "decision": "approved", "note": "Need sender details"}
        self.assertEqual(self.request("/api/review", review)[0], 409)
        self.assertEqual(self.request("/api/review", dict(review, decision="escalated"))[0], 200)

    def test_info_request_and_reopen(self):
        _, row = self.request("/api/cases", {"ticket": "Something looks wrong today."})
        ask = {"id": row["id"], "decision": "info_requested", "note": "Asked for an error code"}
        self.assertEqual(self.request("/api/review", ask)[0], 200)
        self.assertEqual(self.request("/api/reopen", {"id": row["id"]})[0], 200)
        self.assertEqual(self.request("/api/reopen", {"id": row["id"]})[0], 409)
        _, saved = self.request("/api/cases")
        self.assertEqual((saved[0]["status"], saved[0]["note"]), ("pending", ""))
        escalate = {"id": row["id"], "decision": "escalated", "note": "No reply after a day"}
        self.assertEqual(self.request("/api/review", escalate)[0], 200)

    def test_unknown_decision_is_rejected(self):
        _, row = self.request("/api/cases", {"ticket": "A webhook event was delivered twice."})
        review = {"id": row["id"], "decision": "deleted", "note": "x"}
        self.assertEqual(self.request("/api/review", review)[0], 400)


@unittest.skipUnless(shutil.which("node"), "Node.js is needed to run the browser demo logic")
class DemoParityTests(unittest.TestCase):
    """The GitHub Pages demo must route exactly like the server."""

    def test_offline_demo_matches_server_routing(self):
        cases = json.loads((ROOT / "eval_cases.json").read_text(encoding="utf-8-sig"))
        tickets = [ticket for _, ticket in cases] + [
            "URGENT: SSO login is down in production for all users.",
            "Webhooks were duplicated and events delivered twice.",
            "Quick question: is there a typo on the billing page? Minor.",
        ]
        script = (
            "globalThis.RELAYDESK_RUNBOOKS = " + (ROOT / "runbooks.json").read_text(encoding="utf-8-sig") + ";\n"
            + (ROOT / "static" / "offline.js").read_text(encoding="utf-8")
            + "\nconst tickets = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
            + "\nconsole.log(JSON.stringify(tickets.map(t => RelayDeskCore.triage(t))));"
        )
        out = subprocess.run(["node", "-e", script], input=json.dumps(tickets), capture_output=True,
                             text=True, check=True, timeout=20).stdout
        keys = ("reason", "evidence", "tied", "confidence", "priority", "draft")
        for ticket, browser in zip(tickets, json.loads(out)):
            server = triage(ticket)
            with self.subTest(ticket=ticket):
                self.assertEqual((browser["runbook"] or {}).get("id"), (server["runbook"] or {}).get("id"))
                self.assertEqual({k: browser[k] for k in keys}, {k: server[k] for k in keys})

    def test_published_demo_is_up_to_date(self):
        published = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(published, build_demo.build().read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
