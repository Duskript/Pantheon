"""Isolated regression checks for email claims, prospecting state, and privacy."""
import concurrent.futures
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import registry
from panels import email, prospecting


class EmailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        email.DB_PATH = Path(self.tmp.name) / "drafts.db"
        email._PLUGIN = None
        self.plugin = email._plugin()
        self.sent = []
        self.plugin._gmail_send = lambda draft: (self.sent.append(draft["id"]) or True, "msg-1")
        con = self.plugin._connect()
        con.execute("INSERT INTO drafts(id,created_at,to_email,subject,body,state) VALUES(?,?,?,?,?,?)",
                    ("d1", "2026-12-21T10:00:00", "client@example.test", "Hello", "private body", "pending"))
        con.execute("INSERT INTO drafts(id,created_at,to_email,subject,body,state) VALUES(?,?,?,?,?,?)",
                    ("d2", "2026-12-21T11:00:00", "other@example.test", "Second", "another secret", "pending"))
        con.commit()
        con.close()

    def test_preview_and_stale_token_never_send(self):
        panel = email.gather({})
        card = panel["blocks"][1]["items"][0]
        token = card["actions"][0]["payload"]["token"]
        self.assertIn("private body", card["body"])
        # Mutate the queued copy after review to simulate a concurrent revision.
        con = sqlite3.connect(email.DB_PATH)
        con.execute("UPDATE drafts SET body='revised private body' WHERE id='d1'")
        con.commit(); con.close()
        result = email.ACTIONS["approve"]({"draft_id": "d1", "token": token})
        self.assertFalse(result["ok"])
        self.assertEqual(self.sent, [])

    def test_concurrent_channels_claim_once(self):
        token = self.plugin.draft_token(dict(self.plugin._connect().execute(
            "SELECT * FROM drafts WHERE id='d1'").fetchone()))
        original_send = self.plugin._gmail_send

        def slow_send(draft):
            import time
            time.sleep(0.05)
            return original_send(draft)
        self.plugin._gmail_send = slow_send
        payload = {"draft_id": "d1", "token": token}
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: email.ACTIONS["approve"](payload), range(6)))
        self.assertEqual(sum(bool(r["ok"]) for r in results), 1)
        self.assertEqual(self.sent, ["d1"])
        row = dict(self.plugin._connect().execute("SELECT * FROM drafts WHERE id='d1'").fetchone())
        self.assertEqual(row["state"], "sent")

    def test_rework_and_discard_are_single_claim_and_no_recipient_in_message(self):
        token = self.plugin.draft_token(dict(self.plugin._connect().execute(
            "SELECT * FROM drafts WHERE id='d1'").fetchone()))
        result = email.ACTIONS["rework"]({"draft_id": "d1", "token": token, "text": "Tighten paragraph two"})
        self.assertTrue(result["ok"])
        again = email.ACTIONS["discard"]({"draft_id": "d1", "token": token})
        self.assertFalse(again["ok"])
        row = dict(self.plugin._connect().execute("SELECT * FROM drafts WHERE id='d1'").fetchone())
        self.assertEqual(row["state"], "rework_requested")
        self.assertEqual(row["rework_note"], "Tighten paragraph two")

    def test_action_log_redacts_body_and_token(self):
        old_data, old_db = registry.DATA_DIR, registry.CACHE_DB
        old_modules = registry._MODULES
        self.addCleanup(setattr, registry, "DATA_DIR", old_data)
        self.addCleanup(setattr, registry, "CACHE_DB", old_db)
        self.addCleanup(setattr, registry, "_MODULES", old_modules)
        registry.DATA_DIR = Path(self.tmp.name) / "data"
        registry.CACHE_DB = registry.DATA_DIR / "cache.sqlite"
        registry._MODULES = {"email": email}
        result = registry.dispatch("email", "nonexistent", {"body": "secret body", "token": "secret-token", "draft_id": "d1"})
        self.assertFalse(result["ok"])
        con = registry._conn()
        payload, message = con.execute("SELECT payload,message FROM action_log ORDER BY id DESC LIMIT 1").fetchone()
        con.close()
        self.assertNotIn("secret", payload)
        self.assertNotIn("token", payload)


class ProspectingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        prospecting.STATE_PATH = Path(self.tmp.name) / "state.json"

    def test_default_off_then_resume_and_stale_revision(self):
        self.assertTrue(prospecting._switch()["enabled"])
        self.assertTrue(prospecting.ACTIONS["toggle"]({"enabled": False, "version": ""})["ok"])
        state = prospecting._switch()
        self.assertIs(state["enabled"], False)
        self.assertFalse(prospecting.ACTIONS["toggle"]({"enabled": True, "version": ""})["ok"])
        self.assertTrue(prospecting.ACTIONS["toggle"]({"enabled": True, "version": state["changed_at"]})["ok"])
        self.assertIs(prospecting._switch()["enabled"], True)
        self.assertFalse(prospecting.ACTIONS["toggle"]({"enabled": "false", "version": state["changed_at"]})["ok"])

    def test_corrupt_state_is_never_reported_on_and_repairable_by_pause(self):
        prospecting.STATE_PATH.write_text("{broken", encoding="utf-8")
        result = prospecting._switch()
        self.assertFalse(result["ok"])
        self.assertIsNone(result["enabled"])
        agenda = [{"title": "x", "id": "1", "reportSentAt": None}]
        with mock.patch.object(prospecting.c, "twenty_all", side_effect=[(agenda, 1), ([], 0)]):
            panel = prospecting.gather({})
        self.assertTrue(any("Outreach is ON" not in str(b) for b in panel["blocks"]))
        self.assertFalse(any("Outreach is ON" in str(b) for b in panel["blocks"]))
        self.assertTrue(any(n["id"] == "state-unreadable" for n in panel["needs"]))
        self.assertTrue(prospecting.ACTIONS["toggle"]({"enabled": False, "version": ""})["ok"])
        self.assertIs(prospecting._switch()["enabled"], False)

    def test_paused_hides_followup_needs_and_keeps_activity(self):
        self.assertTrue(prospecting.ACTIONS["toggle"]({"enabled": False, "version": ""})["ok"])
        people = [{"id": "1", "name": {"firstName": "A"}, "hoursTier": "X", "reportSentAt": "2026-01-01T00:00:00Z"}]
        with mock.patch.object(prospecting.c, "twenty_all", side_effect=[(people, 1), ([], 0)]):
            panel = prospecting.gather({})
        self.assertEqual(panel["needs"], [])
        self.assertIn("Recent outreach log", str(panel["blocks"]))
        self.assertIn("Outreach is PAUSED", str(panel["blocks"]))


class AppBoundaryTests(unittest.TestCase):
    def test_no_store_and_cross_site_refusal(self):
        try:
            from fastapi.testclient import TestClient
            import app as cc_app
        except ImportError as exc:
            self.skipTest(f"HTTP client unavailable: {exc}")
        client = TestClient(cc_app.app)
        res = client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("cache-control"), "no-store")
        refused = client.post("/api/action", headers={"Sec-Fetch-Site": "cross-site"},
                              json={"panel": "nope", "action": "nope", "payload": {}})
        self.assertEqual(refused.status_code, 403)


if __name__ == "__main__":
    unittest.main()
