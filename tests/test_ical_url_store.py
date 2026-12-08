import os
import sys
import tempfile
import unittest
from pathlib import Path

from desktop_calendar.ical import url_store
from desktop_calendar.ical.url_store import (
    UrlUnavailable, delete_url, load_url, save_url)

URL = "https://calendar.google.com/calendar/ical/secret-token/basic.ics"


class UrlStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "google_ical.bin"

    def test_roundtrip(self):
        save_url(self.path, URL)
        self.assertEqual(load_url(self.path), URL)

    def test_missing_returns_none(self):
        self.assertIsNone(load_url(self.path))

    def test_rejects_http(self):
        with self.assertRaises(ValueError):
            save_url(self.path, "http://example.com/a.ics")
        self.assertFalse(self.path.exists())

    def test_delete(self):
        save_url(self.path, URL)
        delete_url(self.path)
        self.assertIsNone(load_url(self.path))
        delete_url(self.path)  # 無くてもエラーにしない

    def test_corrupt_file(self):
        self.path.write_bytes(b"garbage")
        with self.assertRaises(UrlUnavailable):
            load_url(self.path)

    def test_no_temp_file_left(self):
        save_url(self.path, URL)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["google_ical.bin"])

    @unittest.skipUnless(sys.platform == "win32", "DPAPI は Windows のみ")
    def test_not_plaintext_on_windows(self):
        save_url(self.path, URL)
        self.assertNotIn(b"secret-token", self.path.read_bytes())
        self.assertNotIn("secret-token".encode("utf-16-le"), self.path.read_bytes())


class UrlStoreCaseTest(unittest.TestCase):
    def test_uppercase_scheme_ok(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "g.bin"
            save_url(p, "HTTPS://example.com/a.ics")
            self.assertEqual(load_url(p), "HTTPS://example.com/a.ics")
