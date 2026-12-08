import tkinter as tk
import unittest

from desktop_calendar.ui import ical_dialogs
from desktop_calendar.ui.ical_dialogs import UrlDialog, UrlEdit
from tests.ui_support import make_root

URL = "https://calendar.google.com/calendar/ical/secret-xyz/basic.ics"


def walk(w):
    yield w
    for c in w.winfo_children():
        yield from walk(c)


class UrlDialogTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        self.root.destroy()

    def texts(self, dlg):
        return [w.cget("text") for w in walk(dlg) if isinstance(w, (tk.Label, tk.Button,
                                                                   tk.Checkbutton))]

    def test_entry_is_masked_and_help_text(self):
        dlg = UrlDialog(self.root, registered=False)
        self.assertEqual(dlg.entry.cget("show"), "●")
        self.assertIn("Googleカレンダーの［設定と共有］→［iCal 形式の非公開アドレス］を貼り付けてください",
                      self.texts(dlg))
        self.assertNotIn("登録済み", self.texts(dlg))
        self.assertIsNone(dlg.delete_button)

    def test_registered_shows_status_but_not_url(self):
        dlg = UrlDialog(self.root, registered=True)
        self.assertIn("登録済み", self.texts(dlg))
        self.assertEqual(dlg.entry.get(), "")
        self.assertFalse(any("https" in t for t in self.texts(dlg)))
        self.assertIsNotNone(dlg.delete_button)

    def test_save_https(self):
        dlg = UrlDialog(self.root, registered=False)
        dlg.entry.insert(0, "  " + URL + " ")
        dlg.save()
        self.assertEqual(dlg.result, UrlEdit("save", URL, False))

    def test_http_is_rejected_with_message(self):
        dlg = UrlDialog(self.root, registered=False)
        dlg.entry.insert(0, "http://example.com/basic.ics")
        dlg.save()
        self.assertIsNone(dlg.result)
        self.assertTrue(dlg.winfo_exists())
        self.assertEqual(dlg.error.cget("text"), ical_dialogs.HTTPS_ONLY)
        self.assertNotIn("example.com", " ".join(self.texts(dlg)))

    def test_delete_with_events(self):
        dlg = UrlDialog(self.root, registered=True)
        dlg.delete_events.set(True)
        dlg.delete()
        self.assertEqual(dlg.result, UrlEdit("delete", None, True))

    def test_delete_keep_events_and_cancel(self):
        dlg = UrlDialog(self.root, registered=True)
        dlg.delete()
        self.assertEqual(dlg.result, UrlEdit("delete", None, False))
        dlg2 = UrlDialog(self.root, registered=True)
        dlg2.destroy()
        self.assertIsNone(dlg2.result)


if __name__ == "__main__":
    unittest.main()
