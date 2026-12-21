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

    def test_copy_changes_route_only_to_kairos_and_keep_image(self):
        self.assertTrue(social._select_image({"post_id": "post1", "generation": 1, "option_id": "a"})["ok"])
        self.sent.clear()
        result = social._changes({"post_id": "post1", "text": "shorten intro"})
        self.assertTrue(result["ok"])
        self.assertEqual([p for p, _ in self.sent], ["kairos"])
        self.assertEqual(pipeline.find_draft("post1")["image"], "media/a.png")


if __name__ == "__main__":
    unittest.main()
