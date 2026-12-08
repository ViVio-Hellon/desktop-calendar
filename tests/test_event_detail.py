import tkinter as tk
import unittest
from datetime import date

from desktop_calendar.core.repository import Event
from desktop_calendar.ui import event_detail
from tests.ui_support import make_root


def walk(w):
    yield w
    for c in w.winfo_children():
        yield from walk(c)


class DetailTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        self.root.destroy()

    def _open(self, ev):
        dlg = event_detail.DetailDialog(self.root, ev)
        return dlg

    def _texts(self, dlg):
        return [w.cget("text") for w in walk(dlg) if isinstance(w, tk.Label)]

    def test_detail_shows_fields_and_notice(self):
        ev = Event(2, "年末会議", date(2026, 12, 30), "09:00", "議題あり", "", "",
                   "google", date(2027, 1, 2), "17:30")
        dlg = self._open(ev)
        texts = self._texts(dlg)
        self.assertIn("年末会議", texts)
        self.assertIn("2026/12/30（水）〜 2027/01/02（土）", texts)
        self.assertIn("09:00 〜 17:30", texts)
        self.assertIn("この予定は Google カレンダーで編集してください", texts)
        memo = [w for w in walk(dlg) if isinstance(w, tk.Text)][0]
        self.assertEqual(memo.get("1.0", "end-1c"), "議題あり")
        self.assertEqual(memo.cget("state"), "disabled")
        self.assertEqual([w.cget("text") for w in walk(dlg) if isinstance(w, tk.Button)],
                         ["閉じる"])

    def test_single_day_all_day(self):
        ev = Event(3, "休み", date(2026, 12, 7), None, "", "", "", "google")
        texts = self._texts(self._open(ev))
        self.assertIn("2026/12/07（月）", texts)
        self.assertIn("終日", texts)


if __name__ == "__main__":
    unittest.main()
