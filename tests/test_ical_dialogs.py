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
        dlg = UrlDialog(self.root, registered_host=None)
        self.assertEqual(dlg.entry.cget("show"), "●")
        self.assertIn(ical_dialogs.HELP, self.texts(dlg))
        self.assertEqual(ical_dialogs.HELP,
                         "Googleカレンダー → 歯車 →［設定］→ 自分のカレンダー →"
                         "［カレンダーの統合］→［iCal 形式の非公開アドレス］をコピーして貼り付けてください")
        self.assertIn("新しいアドレスを貼り付けて［保存］を押すと置き換わります", self.texts(dlg))
        self.assertNotIn("登録済み", self.texts(dlg))
        self.assertIsNone(dlg.delete_button)

    def test_registered_shows_status_but_not_url(self):
        dlg = UrlDialog(self.root, registered_host="calendar.google.com")
        self.assertIn("登録中のアドレス: calendar.google.com", self.texts(dlg))
        self.assertEqual(dlg.entry.get(), "")
        self.assertFalse(any("https" in t for t in self.texts(dlg)))
        self.assertIsNotNone(dlg.delete_button)

    def test_dialog_texts_have_host_but_not_path(self):
        dlg = UrlDialog(self.root, registered_host="calendar.google.com")
        joined = " ".join(self.texts(dlg))
        self.assertIn("calendar.google.com", joined)
        for secret in ("secret-xyz", "basic.ics", "/calendar/ical"):
            self.assertNotIn(secret, joined)

    def test_unreadable_registration(self):
        dlg = UrlDialog(self.root, registered_host="")
        self.assertIn("登録済み（読み取れません）", self.texts(dlg))
        self.assertIsNotNone(dlg.delete_button)

    def test_show_toggle(self):
        dlg = UrlDialog(self.root, registered_host=None)
        box = [w for w in walk(dlg) if isinstance(w, tk.Checkbutton)
               and w.cget("text") == "入力中の文字を表示"][0]
        box.invoke()
        self.assertEqual(dlg.entry.cget("show"), "")
        box.invoke()
        self.assertEqual(dlg.entry.cget("show"), "●")

    def test_other_host_asks_and_no_keeps_dialog(self):
        asked = []
        dlg = UrlDialog(self.root, registered_host=None,
                        confirm=lambda m: asked.append(m) or False)
        dlg.entry.insert(0, "https://example.com/a/secret.ics")
        dlg.save()
        self.assertEqual(asked, ["Googleカレンダーのアドレスではないようです（example.com）。"
                                 "このまま保存しますか？"])
        self.assertIsNone(dlg.result)
        self.assertTrue(dlg.winfo_exists())

    def test_other_host_yes_saves(self):
        dlg = UrlDialog(self.root, registered_host=None, confirm=lambda m: True)
        dlg.entry.insert(0, "https://example.com/a.ics")
        dlg.save()
        self.assertEqual(dlg.result, UrlEdit("save", "https://example.com/a.ics", False))

    def test_google_host_saves_without_asking(self):
        dlg = UrlDialog(self.root, registered_host=None,
                        confirm=lambda m: self.fail("asked"))
        dlg.entry.insert(0, URL)
        dlg.save()
        self.assertEqual(dlg.result, UrlEdit("save", URL, False))

    def test_save_https(self):
        dlg = UrlDialog(self.root, registered_host=None)
        dlg.entry.insert(0, "  " + URL + " ")
        dlg.save()
        self.assertEqual(dlg.result, UrlEdit("save", URL, False))

    def test_http_is_rejected_with_message(self):
        dlg = UrlDialog(self.root, registered_host=None)
        dlg.entry.insert(0, "http://example.com/basic.ics")
        dlg.save()
        self.assertIsNone(dlg.result)
        self.assertTrue(dlg.winfo_exists())
        self.assertEqual(dlg.error.cget("text"), ical_dialogs.HTTPS_ONLY)
        self.assertNotIn("example.com", " ".join(self.texts(dlg)))

    def test_delete_with_events(self):
        dlg = UrlDialog(self.root, registered_host="calendar.google.com")
        dlg.delete_events.set(True)
        dlg.delete()
        self.assertEqual(dlg.result, UrlEdit("delete", None, True))

    def test_delete_keep_events_and_cancel(self):
        dlg = UrlDialog(self.root, registered_host="calendar.google.com")
        dlg.delete()
        self.assertEqual(dlg.result, UrlEdit("delete", None, False))
        dlg2 = UrlDialog(self.root, registered_host="calendar.google.com")
        dlg2.destroy()
        self.assertIsNone(dlg2.result)


if __name__ == "__main__":
    unittest.main()
