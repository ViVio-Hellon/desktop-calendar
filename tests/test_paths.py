import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from desktop_calendar.win.paths import app_paths, resource_path


class PathsTest(unittest.TestCase):
    def test_home_env_override_creates_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"DESKTOP_CALENDAR_HOME": tmp}):
                p = app_paths()
            self.assertEqual(p.base, Path(tmp))
            self.assertEqual(p.data, Path(tmp))
            self.assertEqual(p.db, Path(tmp) / "calendar.db")
            self.assertEqual(p.settings, Path(tmp) / "settings.json")
            self.assertEqual(p.google_ical, Path(tmp) / "google_ical.bin")
            self.assertTrue((Path(tmp) / "backup").is_dir())
            self.assertTrue((Path(tmp) / "logs").is_dir())
            self.assertEqual(p.backup_dir, Path(tmp) / "backup")
            self.assertEqual(p.log_dir, Path(tmp) / "logs")

    def test_no_create(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "x"
            with mock.patch.dict(os.environ, {"DESKTOP_CALENDAR_HOME": str(home)}):
                app_paths(create=False)
            self.assertFalse(home.exists())

    def test_resource_path_does_not_require_file(self):
        p = resource_path("missing.ico")
        self.assertEqual(p.name, "missing.ico")
        self.assertEqual(p.parent.name, "assets")

    def test_resource_path_frozen(self):
        with mock.patch("sys.frozen", True, create=True), \
                mock.patch("sys._MEIPASS", "/opt/bundle", create=True):
            self.assertEqual(resource_path("a.ico"), Path("/opt/bundle/assets/a.ico"))


if __name__ == "__main__":
    unittest.main()
