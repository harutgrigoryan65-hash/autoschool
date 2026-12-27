# python -m unittest tests.test_clips
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

for name in ("DB_NAME", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(name, "test")
os.environ.setdefault("BOT_TOKEN", "1:test")

from aiogram.exceptions import TelegramBadRequest  # noqa: E402

from utils import clips  # noqa: E402

QUESTION = {"id": 5}


class Sent:
    photo = [type("P", (), {"file_id": "small"}), type("P", (), {"file_id": "photo-1"})]


class FakeMessage:
    def __init__(self, broken=()):
        self.broken = list(broken)
        self.files = []

    async def answer_photo(self, photo, caption, reply_markup):
        self.files.append(photo)
        if self.broken:
            raise self.broken.pop(0)
        return Sent()

    async def edit_media(self, media, reply_markup):
        self.files.append(media.media)
        self.caption = media.caption
        if self.broken:
            raise self.broken.pop(0)
        return True


class ClipTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "scenes.json").write_text(json.dumps({"5": {"steps": [{"who": "A<b", "why": "why"}]}, "6": {"steps": []}}))
        for name in ("5.jpg", "5.mp4"):
            (root / name).write_bytes(b"x")
        clips._steps.cache_clear()
        clips._sent.clear()
        self.addCleanup(clips._steps.cache_clear)
        for key, value in {"CLIPS": root, "SCENES": root / "scenes.json", "SCENE_CLIPS": "admins", "SUPER_ADMIN_IDS": {7}}.items():
            patcher = patch.object(clips, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_who_sees_clips(self):
        self.assertTrue(clips.has_clip(QUESTION, 7))
        self.assertFalse(clips.has_clip(QUESTION, 8))
        self.assertFalse(clips.has_clip({"id": 6}, 7))
        self.assertFalse(clips.has_clip({"id": 1}, 7))
        with patch.object(clips, "SCENE_CLIPS", "all"):
            self.assertTrue(clips.has_clip(QUESTION, 8))
        with patch.object(clips, "SCENE_CLIPS", "off"):
            self.assertFalse(clips.has_clip(QUESTION, 7))

    def test_file_is_uploaded_once(self):
        message = FakeMessage()
        for _ in range(2):
            self.assertTrue(asyncio.run(clips.send_scene(message, QUESTION, "text", None)))
        self.assertEqual(message.files[1], "photo-1")

    def test_stale_telegram_file_is_uploaded_again(self):
        clips._sent[clips.CLIPS / "5.jpg"] = "old"
        message = FakeMessage([TelegramBadRequest(method=None, message="wrong file identifier")])
        self.assertTrue(asyncio.run(clips.send_scene(message, QUESTION, "text", None)))
        self.assertEqual(message.files[0], "old")
        self.assertEqual(len(message.files), 2)

    def test_failure_falls_back_to_photo(self):
        self.assertFalse(asyncio.run(clips.send_scene(FakeMessage([OSError()]), QUESTION, "text", None)))
        self.assertFalse(asyncio.run(clips.play_scene(FakeMessage([OSError()]), QUESTION, "text", None)))

    def test_caption_is_escaped_and_fits(self):
        message = FakeMessage()
        asyncio.run(clips.play_scene(message, QUESTION, "text", None))
        self.assertEqual(message.caption, "text\n\n<b>1. A&lt;b</b> why")
        self.assertTrue(clips.explain(QUESTION, "x" * 1005).endswith("A&lt;b</b>"))
        self.assertEqual(clips.explain(QUESTION, "x" * 1010), "x" * 1010)


if __name__ == "__main__":
    unittest.main()
