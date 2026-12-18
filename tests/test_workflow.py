"""Tests for the HITL workflow and its local HTTP surface."""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from healthloop.workflow import (
    day14_item_id,
    routing_item_id,
)
from hitl_app import Handler, build_workflow

ACTIVE = ("diabetes_valid_high_acuity", "E11.65")
CDI = ("malnutrition_hallucinated_quote", "E43")
INACTIVE = ("ckd_transient_then_normalized", "N18.3")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "state.json"
        self.workflow = build_workflow(self.state)

    def tearDown(self):
        self.tmp.cleanup()

    def _item(self, key, kind="routing"):
        return self.workflow.items[f"{key[0]}:{key[1]}:{kind}"]

    def test_queue_starts_with_three_routing_items(self):
        items = list(self.workflow.items.values())
        self.assertEqual(len(items), 3)
        self.assertTrue(all(item.status == "pending" for item in items))
        self.assertTrue(all(item.kind == "routing" for item in items))

    def test_allowed_actions_follow_the_route(self):
        active = {a["id"] for a in self.workflow.allowed_actions(self._item(ACTIVE))}
        cdi = {a["id"] for a in self.workflow.allowed_actions(self._item(CDI))}
        inactive = {a["id"] for a in self.workflow.allowed_actions(self._item(INACTIVE))}
        self.assertIn("approve_prebill", active)
        self.assertIn("send_cdi_query", cdi)
        self.assertIn("acknowledge", inactive)

    def test_approve_opens_day14(self):
        item_id = routing_item_id(*ACTIVE)
        item = self.workflow.act(item_id, "approve_prebill", reviewer="dr x", note="ok")
        self.assertEqual(item.status, "actioned")
        day14 = self.workflow.items[day14_item_id(*ACTIVE)]
        self.assertEqual(day14.status, "pending")
        self.assertEqual(len(item.history), 1)

    def test_hold_keeps_item_in_review(self):
        item = self.workflow.act(routing_item_id(*CDI), "hold", reviewer="r")
        self.assertEqual(item.status, "in_review")

    def test_invalid_action_is_rejected(self):
        with self.assertRaises(ValueError):
            self.workflow.act(routing_item_id(*ACTIVE), "nonsense")

    def test_day14_completed_releases_reserve(self):
        self.workflow.act(routing_item_id(*ACTIVE), "approve_prebill")
        item = self.workflow.replay(day14_item_id(*ACTIVE), "completed", reviewer="r")
        self.assertEqual(item.status, "actioned")
        outcome = item.payload["outcome"]
        self.assertEqual(outcome["loop_status"], "closed")
        self.assertEqual(outcome["reserve"]["status"], "released")

    def test_day14_missed_escalates_without_billing_the_patient(self):
        self.workflow.act(routing_item_id(*ACTIVE), "approve_prebill")
        item = self.workflow.replay(day14_item_id(*ACTIVE), "missed", reviewer="r")
        outcome = item.payload["outcome"]
        self.assertEqual(outcome["loop_status"], "escalated")
        self.assertEqual(outcome["reserve"]["status"], "escalated_to_navigation")
        self.assertEqual({a["resourceType"] for a in outcome["artifacts"]}, {"Task"})
        text = json.dumps(outcome).lower()
        self.assertIn("do not bill the patient", text)
        self.assertIn("do not claw back", text)

    def test_replay_requires_an_approved_bundle(self):
        with self.assertRaises(KeyError):
            self.workflow.replay(day14_item_id(*ACTIVE), "completed")

    def test_replay_twice_is_rejected(self):
        self.workflow.act(routing_item_id(*ACTIVE), "approve_prebill")
        self.workflow.replay(day14_item_id(*ACTIVE), "completed")
        with self.assertRaises(ValueError):
            self.workflow.replay(day14_item_id(*ACTIVE), "missed")

    def test_state_survives_restart(self):
        self.workflow.act(routing_item_id(*ACTIVE), "approve_prebill", reviewer="dr x", note="ok")
        restarted = build_workflow(self.state)
        item = restarted.items[routing_item_id(*ACTIVE)]
        self.assertEqual(item.status, "actioned")
        self.assertEqual(len(item.history), 1)
        self.assertIn(day14_item_id(*ACTIVE), restarted.items)


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        Handler.workflow = build_workflow(Path(self.tmp.name) / "state.json")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def _request(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {}
        payload = None
        if body is not None:
            payload = json.dumps(body)
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    def test_index_is_served(self):
        status, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"HITL workbench", body)

    def test_queue_api(self):
        status, body = self._request("GET", "/api/queue")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["items"]), 3)

    def test_action_roundtrip(self):
        item_id = quote(routing_item_id(*ACTIVE), safe="")
        status, body = self._request(
            "POST",
            f"/api/items/{item_id}/action",
            {"action": "approve_prebill", "reviewer": "tester", "note": ""},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "actioned")

        _, queue = self._request("GET", "/api/queue")
        items = json.loads(queue)["items"]
        day14 = [i for i in items if i["kind"] == "day14"]
        self.assertEqual(len(day14), 1)
        self.assertEqual(day14[0]["status"], "pending")

    def test_bad_action_returns_400(self):
        item_id = quote(routing_item_id(*ACTIVE), safe="")
        status, _ = self._request("POST", f"/api/items/{item_id}/action", {"action": "nope"})
        self.assertEqual(status, 400)

    def test_unknown_item_returns_404(self):
        status, _ = self._request("POST", "/api/items/does-not-exist/action", {"action": "hold"})
        self.assertEqual(status, 404)

    def test_static_traversal_is_blocked(self):
        status, _ = self._request("GET", "/static/../hitl_app.py")
        self.assertEqual(status, 404)

    def test_static_assets_are_served(self):
        for name in ("app.js", "style.css"):
            status, body = self._request("GET", f"/static/{name}")
            self.assertEqual(status, 200, name)
            self.assertTrue(body)


if __name__ == "__main__":
    unittest.main()
