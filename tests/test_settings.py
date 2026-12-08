import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from desktop_calendar.core.settings import (
    DEFAULT_HEIGHT, DEFAULT_WIDTH, MIN_HEIGHT, MIN_WIDTH, Settings, load_settings,
    save_settings,
)


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "settings.json"

    def test_missing_file_gives_defaults(self):
        self.assertEqual(load_settings(self.path), Settings())

    def test_roundtrip(self):
        s = Settings(x=100, y=-20, width=300, height=500, topmost=True, visible=False)
        save_settings(self.path, s)
        self.assertEqual(load_settings(self.path), s)

    def test_roundtrip_with_none_position(self):
        save_settings(self.path, Settings())
        self.assertEqual(load_settings(self.path), Settings())

    def test_save_writes_version_and_creates_parent(self):
        p = self.dir / "sub" / "settings.json"
        save_settings(p, Settings(x=1, y=2))
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["x"], 1)
        self.assertEqual([f.name for f in p.parent.iterdir()], ["settings.json"])

    def test_broken_json_gives_defaults_and_warns(self):
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertLogs("desktop_calendar.core.settings", level="WARNING"):
            self.assertEqual(load_settings(self.path), Settings())

    def test_non_object_gives_defaults_and_warns(self):
        self.path.write_text("[1, 2]", encoding="utf-8")
        with self.assertLogs("desktop_calendar.core.settings", level="WARNING"):
            self.assertEqual(load_settings(self.path), Settings())

    def test_non_utf8_gives_defaults_and_warns(self):
        self.path.write_bytes(b"\xff\xfe\x00bad")
        with self.assertLogs("desktop_calendar.core.settings", level="WARNING"):
            self.assertEqual(load_settings(self.path), Settings())

    def test_save_failure_cleans_up_and_keeps_old_file(self):
        save_settings(self.path, Settings(x=1))
        before = self.path.read_bytes()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                save_settings(self.path, Settings(x=2))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([f.name for f in self.dir.iterdir()], ["settings.json"])

    def test_per_field_fallback(self):
        self.path.write_text('{"width": "abc", "topmost": true}', encoding="utf-8")
        s = load_settings(self.path)
        self.assertIsNone(s.width)  # 既定の大きさ（表示倍率に合わせて画面側で決める）
        self.assertTrue(s.topmost)

    def test_type_strictness(self):
        self.path.write_text(
            '{"topmost": 1, "visible": 0, "x": true, "y": 5, "width": true}',
            encoding="utf-8")
        s = load_settings(self.path)
        self.assertFalse(s.topmost)
        self.assertTrue(s.visible)
        self.assertIsNone(s.x)
        self.assertEqual(s.y, 5)
        self.assertIsNone(s.width)

    def test_default_size_is_unset(self):
        """既定の大きさは保存値なし（None）。画面側で 260x430 を表示倍率に合わせて使う。"""
        s = Settings()
        self.assertEqual((s.width, s.height), (None, None))
        self.assertEqual((DEFAULT_WIDTH, DEFAULT_HEIGHT), (260, 430))

    def test_small_size_raised_to_minimum(self):
        self.path.write_text('{"width": 100, "height": 10}', encoding="utf-8")
        s = load_settings(self.path)
        self.assertEqual((s.width, s.height), (MIN_WIDTH, MIN_HEIGHT))

    def test_unknown_keys_ignored(self):
        self.path.write_text('{"foo": 1, "x": 7}', encoding="utf-8")
        self.assertEqual(load_settings(self.path), Settings(x=7))


if __name__ == "__main__":
    unittest.main()
