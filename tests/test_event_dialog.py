import unittest
import tkinter as tk
from datetime import date

from unittest import mock

from tests.ui_support import make_root
from desktop_calendar.core.geometry import Rect
from desktop_calendar.win import monitors
from desktop_calendar.ui.event_dialog import EventDialog, ask_event


class EventDialogTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.dialogs = []

    def tearDown(self):
        for d in self.dialogs:
            if d.winfo_exists():
                d.destroy()
        self.root.destroy()

    def _make(self, **kw):
        kw.setdefault("event_date", date(2026, 12, 7))
        d = EventDialog(self.root, **kw)
        self.dialogs.append(d)
        return d

    def _fill(self, d, title=None, dt=None, tm=None, memo=None):
        for entry, v in ((d.title_entry, title), (d.date_entry, dt), (d.time_entry, tm)):
            if v is not None:
                entry.delete(0, "end")
                entry.insert(0, v)
        if memo is not None:
            d.memo_text.delete("1.0", "end")
            d.memo_text.insert("1.0", memo)

    def test_date_initialised(self):
        d = self._make()
        self.assertEqual(d.date_entry.get(), "2026-12-07")
        self.assertEqual(d.title(), "予定の追加")

    def test_edit_title_and_delete_button(self):
        self.assertEqual(self._make(editing=True).title(), "予定の編集")
        self.assertIsNone(self._make().delete_button)
        self.assertIsNotNone(self._make(editing=True).delete_button)

    def test_invalid_time_blocks_save(self):
        d = self._make()
        self._fill(d, title="会議", tm="24:00")
        self.assertFalse(d.save())
        self.assertEqual(d.error_text("time"), "時刻は 9:00 や 18:30 の形式で入力してください")
        self.assertEqual(d.error_text("title"), "")
        self.assertIsNone(d.result)

    def test_all_errors_shown_at_once(self):
        d = self._make()
        self._fill(d, title="  ", dt="2026-02-30", tm="9:5")
        self.assertFalse(d.save())
        for f in ("title", "date", "time"):
            self.assertNotEqual(d.error_text(f), "", f)
        self.assertEqual(d.error_text("memo"), "")

    def test_memo_too_long(self):
        d = self._make()
        self._fill(d, title="a", memo="x" * 1001)
        self.assertFalse(d.save())
        self.assertNotEqual(d.error_text("memo"), "")

    def test_save_ok_and_error_cleared(self):
        d = self._make()
        self._fill(d, title="会議", tm="x")
        self.assertFalse(d.save())
        self._fill(d, tm="9:00", dt="2026/12/8", memo="メモ\n2行目")
        self.assertTrue(d.save())
        self.assertEqual(d.error_text("time"), "")
        r = d.result
        self.assertEqual((r.action, r.title, r.event_date, r.start_time, r.memo),
                         ("save", "会議", date(2026, 12, 8), "09:00", "メモ\n2行目"))
        self.assertFalse(d.winfo_exists())

    def test_empty_time_is_none(self):
        d = self._make(title="a")
        self.assertTrue(d.save())
        self.assertIsNone(d.result.start_time)

    def test_delete_and_cancel(self):
        d = self._make(editing=True, title="a")
        d.request_delete()
        self.assertEqual(d.result.action, "delete")
        d2 = self._make()
        d2.cancel()
        self.assertIsNone(d2.result)
        self.assertFalse(d2.winfo_exists())

    def test_keys(self):
        d = self._make()
        d.update()
        d.title_entry.focus_force()
        d.update()
        d.title_entry.event_generate("<Escape>")
        self.assertFalse(d.winfo_exists())
        d = self._make()
        self._fill(d, title="a")
        d.update()
        d.title_entry.focus_force()
        d.update()
        d.title_entry.event_generate("<Return>")
        self.assertEqual(d.result.title, "a")

    def test_position_inside_screen(self):
        d = self._make()
        d.update()
        self.assertGreaterEqual(d.winfo_x(), 0)
        self.assertGreaterEqual(d.winfo_y(), 0)
        self.assertLessEqual(d.winfo_x() + d.winfo_width(), d.winfo_screenwidth())
        self.assertLessEqual(d.winfo_y() + d.winfo_height(), d.winfo_screenheight())

    def test_delete_returns_original_values(self):
        d = self._make(editing=True, title="元", event_date=date(2026, 3, 5),
                       start_time="10:00", memo="m")
        self._fill(d, title="変更", dt="bad", tm="zz", memo="n")
        d.request_delete()
        r = d.result
        self.assertEqual((r.action, r.title, r.event_date, r.start_time, r.memo),
                         ("delete", "元", date(2026, 3, 5), "10:00", "m"))

    def _find_dialog(self):
        return [w for w in self.root.winfo_children() if isinstance(w, EventDialog)][0]

    def test_ask_event_cancel(self):
        self.root.after(100, lambda: self._find_dialog().cancel())
        self.assertIsNone(ask_event(self.root, event_date=date(2026, 12, 7)))

    def test_ask_event_save(self):
        def go():
            d = self._find_dialog()
            self._fill(d, title="予定")
            d.save()
        self.root.after(100, go)
        r = ask_event(self.root, event_date=date(2026, 12, 7))
        self.assertEqual((r.action, r.title), ("save", "予定"))


    def test_placed_inside_work_area_of_main_window_monitor(self):
        """主画面の大きさではなく、本体の窓があるモニターの作業領域に収める。"""
        self.root.geometry("200x150+100+100")
        self.root.update()
        area = Rect(300, 200, 1100, 900)
        asked = []

        def work_area_at(root, x, y):
            asked.append((x, y))
            return area

        with mock.patch.object(monitors, "work_area_at", work_area_at):
            d = self._make()
            d.update()
        # 本体の窓（枠を除く中身）の中心。Windows では枠と題名欄の分だけ +100+100 からずれる
        r = self.root
        self.assertEqual(asked, [(r.winfo_rootx() + r.winfo_width() // 2,
                                  r.winfo_rooty() + r.winfo_height() // 2)])
        self.assertEqual((d.winfo_x(), d.winfo_y()), (300, 200))

if __name__ == "__main__":
    unittest.main()
