import unittest
from datetime import datetime
from pathlib import Path

from unittest import mock

from tests.ui_support import make_root
from desktop_calendar.core.geometry import Rect
from desktop_calendar.win import monitors
from desktop_calendar.core.backup import BackupInfo
from desktop_calendar.ui.backup_picker import BackupPicker, ask_backup

B_OLD = BackupInfo(Path("calendar_20261201_090000.db"), datetime(2026, 12, 1, 9, 0, 0))
B_NEW = BackupInfo(Path("calendar_20261206_210509.db"), datetime(2026, 12, 6, 21, 5, 9))


class BackupPickerTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        self.root.destroy()

    def _rows(self, p):
        return [p.tree.item(i)["values"][0] for i in p.tree.get_children()]

    def test_rows_newest_first_with_format(self):
        p = BackupPicker(self.root, [B_OLD, B_NEW])
        self.assertEqual(self._rows(p), ["2026/12/06 21:05:09", "2026/12/01 09:00:00"])
        self.assertEqual(p.title(), "バックアップから復元")
        p.cancel()

    def test_first_row_selected_and_choose(self):
        p = BackupPicker(self.root, [B_OLD, B_NEW])
        p.choose()
        self.assertEqual(p.result, B_NEW)
        self.assertFalse(p.winfo_exists())

    def test_choose_other_row(self):
        p = BackupPicker(self.root, [B_NEW, B_OLD])
        p.tree.selection_set(p.tree.get_children()[1])
        p.choose()
        self.assertEqual(p.result, B_OLD)

    def test_cancel(self):
        p = BackupPicker(self.root, [B_NEW])
        p.cancel()
        self.assertIsNone(p.result)
        self.assertFalse(p.winfo_exists())

    def _picker(self):
        return [w for w in self.root.winfo_children() if isinstance(w, BackupPicker)][0]

    def test_ask_backup_choose(self):
        self.root.after(100, lambda: self._picker().choose())
        self.assertEqual(ask_backup(self.root, [B_OLD, B_NEW]), B_NEW)

    def test_ask_backup_cancel(self):
        self.root.after(100, lambda: self._picker().cancel())
        self.assertIsNone(ask_backup(self.root, [B_NEW]))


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
            d = BackupPicker(self.root, [B_NEW])
            d.update()
        # 本体の窓（枠を除く中身）の中心。Windows では枠と題名欄の分だけ +100+100 からずれる
        r = self.root
        self.assertEqual(asked, [(r.winfo_rootx() + r.winfo_width() // 2,
                                  r.winfo_rooty() + r.winfo_height() // 2)])
        self.assertEqual((d.winfo_x(), d.winfo_y()), (300, 200))

if __name__ == "__main__":
    unittest.main()
