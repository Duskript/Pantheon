"""Social copy/graphics separation, Iris routing and publish guards."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pipeline
from panels import social


class SocialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        pipeline.ROOT, pipeline.SLATE_DIR = root, root / "slate"
        pipeline.DRAFT_DIR, pipeline.MEDIA_DIR, pipeline.GRAPHICS_DIR = root / "drafts", root / "media", root / "graphics"
        pipeline.ensure_dirs()
        social._push = lambda *a, **k: None
        self.sent = []
        social._dispatch_async = lambda peer, text: self.sent.append((peer, text))
        social.publishers.publish = lambda *a, **k: (_ for _ in ()).throw(AssertionError("publish must not run"))
        slate = pipeline.save_slate({"slate_id": "today", "status": "open", "recommended": 1, "options": [{
            "n": 1, "post_id": "post1", "title": "Real topic", "surface": "theoforge-linkedin",
            "lane": "process_as_bottleneck", "job": "comment", "promo_tier": "none",
            "offer": None, "angle": "practical", "hook": "open with fact", "why_now": "now",
            "source_url": "https://example.test", "scheduled_for": "2026-12-23T14:30:00Z",
        }]})
        self.slate = slate
        self.assertEqual(social._pick({"slate_id": "today", "n": 1})["ok"], True)
        self.draft = pipeline.find_draft("post1")
        self.draft = pipeline.update_draft("post1", body="Full post body", status="drafting")
        raw = b"\x89PNG\r\n\x1a\n" + b"png-payload" + b"x" * 400
        for name in ("a", "b"):
            (pipeline.MEDIA_DIR / f"{name}.png").write_bytes(raw)
        self.sha = hashlib.sha256(raw).hexdigest()
        pipeline.save_graphics({"post_id": "post1", "generation": 1, "status": "ready", "options": [
            {"id": "a", "generation": 1, "image": "media/a.png", "alt": "Graphic A", "sha256": self.sha,
             "size": len(raw), "skill": "social-media-skills/social-comp-design", "verified": True,
             "visual_checked": True},
            {"id": "b", "generation": 1, "image": "media/b.png", "alt": "Graphic B", "sha256": self.sha,
             "size": len(raw), "skill": "quote-cards-and-text-graphics", "verified": True,
             "visual_checked": True},
        ]})
        self.draft = pipeline.find_draft("post1")

    def test_pick_routes_copy_to_kairos_and_graphics_to_iris(self):
        peers = [peer for peer, text in self.sent]
        self.assertEqual(peers, ["kairos", "iris"])
        self.assertIn("Do NOT generate an image", self.sent[0][1])
        self.assertIn("design/social-comp-design", self.sent[1][1])
        self.assertIn("codex-image-generation", self.sent[1][1])
        self.assertIn("FALLBACK ONLY", self.sent[1][1])
        self.assertIn("graphics/", self.sent[1][1])

    def test_requires_explicit_select_then_tokenized_approve(self):
        blocks = social._draft_blocks([self.draft])
        self.assertNotIn("approve", str(blocks[0]))
        self.assertIn("select_image", str(blocks))
        wrong = social._select_image({"post_id": "post1", "generation": 1, "option_id": "zzz"})
        self.assertFalse(wrong["ok"])
        old = social._select_image({"post_id": "post1", "generation": 2, "option_id": "a"})
        self.assertFalse(old["ok"])
        self.assertTrue(social._select_image({"post_id": "post1", "generation": 1, "option_id": "a"})["ok"])
        draft = pipeline.find_draft("post1")
        self.assertTrue(pipeline.ready_to_publish(draft))
        token = pipeline.draft_token(draft)
        blocks = social._draft_blocks([draft])
        self.assertIn("approve", str(blocks[0]))
        guard = social._publish_via_composio({"post_id": "post1", "token": "wrong"})
        self.assertFalse(guard["ok"])
        self.assertIn("changed", guard["message"])
        self.assertFalse(social._publish_via_composio({"post_id": "post1"})["ok"])

    def _ready_draft(self):
        self.assertTrue(social._select_image({"post_id": "post1", "generation": 1, "option_id": "a"})["ok"])
        return pipeline.find_draft("post1")

    def test_approve_posts_facebook_and_queues_linkedin_page_on_phone(self):
        draft = self._ready_draft()
        calls, queued = [], []

        def fake_publish(platform, text, image):
            calls.append((platform, text, image.name))
            return {"ok": True, "post_id": "fb1", "url": "https://facebook.test/1",
                    "channel": "facebook page TheoForge Solutions"}

        def fake_queue(post_id, draft_obj, target):
            queued.append((post_id, target["surface"], image_path.name))
            return "job-li-1", ""

        image_path = pipeline.media_path(draft["image"])
        with mock.patch.object(social.publishers, "publish", side_effect=fake_publish), \
             mock.patch.object(social, "_queue_phone_target", side_effect=fake_queue):
            result = social._publish_via_composio({"post_id": "post1", "token": pipeline.draft_token(draft)})
        self.assertTrue(result["ok"])
        self.assertEqual([c[0] for c in calls], ["business facebook"])
        self.assertEqual(queued, [("post1", "theoforge-linkedin", image_path.name)])
        waiting = pipeline.find_draft("post1")
        self.assertEqual(waiting["status"], "phone_queued")
        self.assertEqual([r["status"] for r in waiting["publish_results"]], ["posted", "queued"])

        job = {"job_id": "job-li-1", "ok": True, "status": "published_and_verified_live",
               "finished_at": pipeline.now_iso(),
               "result": {"ok": True, "status": "published_and_verified_live"}}
        with mock.patch.object(social, "_job_for_post", return_value={"state": "done", "job": job}):
            self.assertTrue(social._sync_phone_targets(waiting))
        done = pipeline.find_draft("post1")
        self.assertEqual(done["status"], "posted")
        self.assertEqual([r["status"] for r in done["publish_results"]], ["posted", "posted"])
        self.assertIn("TheoForge Facebook page", done["channel"])
        self.assertIn("TheoForge LinkedIn company page", done["channel"])
        self.assertEqual(len(done["publish_receipt"]["destinations"]), 2)

    def test_phone_failure_then_retry_does_not_repeat_facebook(self):
        draft = self._ready_draft()
        calls = []
        queue_ids = iter(["job-li-1", "job-li-2"])

        def fb_only(platform, text, image):
            calls.append(platform)
            return {"ok": True, "post_id": "fb1", "url": "https://facebook.test/1",
                    "channel": "facebook page TheoForge Solutions"}

        with mock.patch.object(social.publishers, "publish", side_effect=fb_only), \
             mock.patch.object(social, "_queue_phone_target", side_effect=lambda *a: (next(queue_ids), "")):
            result = social._publish_via_composio({"post_id": "post1", "token": pipeline.draft_token(draft)})
        self.assertTrue(result["ok"])
        waiting = pipeline.find_draft("post1")

        failed_job = {"job_id": "job-li-1", "ok": False, "status": "failed",
                      "error": "LinkedIn composer failed", "result": {"ok": False, "message": "LinkedIn composer failed"}}
        with mock.patch.object(social, "_job_for_post", return_value={"state": "failed", "job": failed_job}):
            social._sync_phone_targets(waiting)
        partial = pipeline.find_draft("post1")
        self.assertEqual(partial["status"], "partially_posted")
        self.assertEqual([r["status"] for r in partial["publish_results"]], ["posted", "failed"])
        block = social._draft_blocks([partial])[0]["items"][0]
        self.assertTrue(any(a["label"] == "Retry failed destinations" for a in block["actions"]))
        self.assertIn("PUBLISH · TheoForge LinkedIn: failed", block["body"])
        calls.clear()

        with mock.patch.object(social.publishers, "publish", side_effect=lambda *a: (_ for _ in ()).throw(AssertionError("Facebook must not repost"))), \
             mock.patch.object(social, "_queue_phone_target", return_value=("job-li-2", "")):
            result = social._publish_via_composio({"post_id": "post1", "token": pipeline.draft_token(partial)})
        self.assertTrue(result["ok"])
        self.assertEqual(calls, [])
        waiting2 = pipeline.find_draft("post1")
        self.assertEqual(waiting2["status"], "phone_queued")
        self.assertEqual(waiting2["publish_results"][1]["job_id"], "job-li-2")

        done_job = {"job_id": "job-li-2", "ok": True, "status": "published_and_verified_live",
                    "result": {"ok": True, "status": "published_and_verified_live"}}
        with mock.patch.object(social, "_job_for_post", return_value={"state": "done", "job": done_job}):
            social._sync_phone_targets(waiting2)
        self.assertEqual(pipeline.find_draft("post1")["status"], "posted")

    def test_targets_preserve_verified_facebook_when_switching_to_personal_linkedin(self):
        draft = {"surface": "konan-linkedin", "platform": "personal linkedin",
                 "publish_results": [
                     {"surface": "theoforge-facebook", "platform": "business facebook", "label": "TheoForge Facebook", "status": "posted", "url": "https://facebook.test/1"},
                     {"surface": "konan-linkedin", "platform": "personal linkedin", "label": "Konan LinkedIn", "status": "pending"},
                 ]}
        targets = social._targets_for(draft)
        self.assertEqual([(t["surface"], t["status"]) for t in targets],
                         [("konan-linkedin", "pending"), ("theoforge-facebook", "posted")])

    def test_konan_personal_surface_stays_single_destination(self):
        draft = self._ready_draft()
        pipeline.update_draft("post1", surface="konan-linkedin", platform="personal linkedin")
        draft = pipeline.find_draft("post1")
        targets = social._targets_for(draft)
        self.assertEqual([(t["surface"], t["platform"]) for t in targets], [("konan-linkedin", "personal linkedin")])

    def test_tampered_or_missing_graphic_blocks_selection_and_publish(self):
        (pipeline.MEDIA_DIR / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"changed" + b"z" * 500)
        self.assertEqual(pipeline.option_problem(self.draft, pipeline.graphics("post1")["options"][0], 1),
                         "graphic changed since Iris verification")
        self.assertFalse(social._select_image({"post_id": "post1", "generation": 1, "option_id": "a"})["ok"])
        self.assertTrue(social._select_image({"post_id": "post1", "generation": 1, "option_id": "b"})["ok"])
        draft = pipeline.find_draft("post1")
        token = pipeline.draft_token(draft)
        (pipeline.MEDIA_DIR / "b.png").unlink()
        self.assertFalse(pipeline.ready_to_publish(pipeline.find_draft("post1")))
        result = social._publish_via_composio({"post_id": "post1", "token": token})
        self.assertFalse(result["ok"])
        self.assertEqual(pipeline.find_draft("post1")["status"], "awaiting_approval")

    def test_new_image_increments_generation_and_invalidates_old_options(self):
        self.assertTrue(social._select_image({"post_id": "post1", "generation": 1, "option_id": "a"})["ok"])
        self.sent.clear()
        result = social._new_image({"post_id": "post1", "text": "more contrast"})
        self.assertTrue(result["ok"])
        self.assertEqual([p for p, _ in self.sent], ["iris"])
        draft = pipeline.find_draft("post1")
        self.assertEqual(draft["image_generation"], 2)
        self.assertEqual(draft["selected_option"], "")
        self.assertFalse(pipeline.ready_to_publish(draft))
        self.assertFalse(social._select_image({"post_id": "post1", "generation": 1, "option_id": "a"})["ok"])
        # Old generation record cannot validate a gen-2 draft.
        self.assertEqual(pipeline.valid_options(draft), [])

    def test_history_is_last_seven_days_and_collapsed_by_default(self):
        from datetime import timedelta
        now = pipeline.now_iso()
        old = (__import__('datetime').datetime.now(__import__('datetime').timezone.utc)
               - timedelta(days=8)).isoformat()
        recent = pipeline.save_draft({"post_id": "recent", "title": "Recent post", "body": "FULL RECENT POST",
                                      "surface": "theoforge-linkedin", "status": "posted", "posted_at": now})
        pipeline.save_draft({"post_id": "old", "title": "Old post", "body": "FULL OLD POST",
                             "surface": "theoforge-linkedin", "status": "posted", "posted_at": old})
        history = social._recent_posted(pipeline.drafts(200))
        self.assertEqual([d["post_id"] for d in history], ["recent"])
        blocks = social._draft_blocks(history, history=True)
        card = blocks[0]["items"][0]
        self.assertEqual(blocks[0]["title"], "Previous posts — last 7 days")
        self.assertTrue(card["collapsible"])
        self.assertEqual(card["summary"], "Show full post")
        self.assertIn("FULL RECENT POST", card["body"])

    def test_posted_picked_draft_is_history_not_drafting_and_hides_internal_feedback(self):
        pipeline.update_draft("post1", status="posted", posted_at=pipeline.now_iso(),
                              feedback=[{"text": "INTERNAL FEEDBACK"}])
        with mock.patch.object(social, "_queue_jobs", return_value={"pending": [], "running": [], "done": []}), \
             mock.patch.object(social, "_post_log", return_value={"posts": [], "replies": [], "ok": True}):
            result = social.gather({})
        titles = [b.get("title") for b in result["blocks"]]
        self.assertNotIn("Drafting now", titles)
        history = next(b for b in result["blocks"] if b.get("title", "").startswith("Previous posts"))
        body = history["items"][0]["body"]
        self.assertIn("Full post body", body)
        self.assertNotIn("INTERNAL FEEDBACK", body)

    def test_panel_keeps_only_slate_drafts_and_graphics(self):
        with mock.patch.object(social, "_queue_jobs", return_value={"pending": [], "running": [], "done": []}), \
             mock.patch.object(social, "_post_log", return_value={"posts": [], "replies": [], "ok": True}):
            result = social.gather({})
        text = str(result["blocks"])
        self.assertIn("Drafts", text)
        self.assertIn("Iris graphic options", text)
        for forbidden in ("social-ops", "Room quick replies", "Post log", "publish queue", "Publish channels"):
            self.assertNotIn(forbidden, text)

    def test_copy_changes_route_only_to_kairos_and_keep_image(self):
        self.assertTrue(social._select_image({"post_id": "post1", "generation": 1, "option_id": "a"})["ok"])
        self.sent.clear()
        result = social._changes({"post_id": "post1", "text": "shorten intro"})
        self.assertTrue(result["ok"])
        self.assertEqual([p for p, _ in self.sent], ["kairos"])
        self.assertEqual(pipeline.find_draft("post1")["image"], "media/a.png")


if __name__ == "__main__":
    unittest.main()
