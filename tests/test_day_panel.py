import unittest
from datetime import date

from desktop_calendar.ui.day_panel import DayPanel
from tests.ui_support import make_root


class GoogleRowTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.edited, self.deleted, self.detailed = [], [], []
        self.p = DayPanel(self.root, on_add=lambda: None, on_edit=self.edited.append,
                          on_delete=self.deleted.append, on_detail=self.detailed.append)
        self.p.pack(fill="both", expand=True)
        self.p.show(date(2026, 12, 31), "",
                    [(1, "09:00", "ローカル", False), (2, "終日", "会議", True)])
        self.root.update()
        self.p.tree.focus_force()
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def _titles(self):
        return [self.p.tree.item(i)["values"][1] for i in self.p.tree.get_children()]

    def _menu_labels(self):
        last = self.p.menu.index("end")
        return [self.p.menu.entrycget(i, "label") for i in range(last + 1)]

    def test_google_row_has_g_mark_and_detail_only_menu(self):
        self.assertEqual(self._titles(), ["ローカル", "G  会議"])
        self.p.tree.selection_set("2")
        self.p._popup_for("2", 0, 0, popup=False)
        self.assertEqual(self._menu_labels(), ["詳細"])
        self.p.tree.selection_set("1")
        self.p._popup_for("1", 0, 0, popup=False)
        self.assertEqual(self._menu_labels(), ["編集", "削除"])

    def test_delete_key_on_google_row_does_nothing(self):
        self.p.tree.selection_set("2")
        self.p.tree.event_generate("<Delete>")
        self.root.update()
        self.assertEqual((self.deleted, self.edited, self.detailed), ([], [], []))

    def test_double_click_google_row_opens_detail(self):
        self.p.tree.selection_set("2")
        x, y, w, h = self.p.tree.bbox("2")
        for _ in range(2):  # Tk は続けて来た2回の押下を <Double-1> とみなす
            for seq in ("<ButtonPress-1>", "<ButtonRelease-1>"):
                self.p.tree.event_generate(seq, x=x + 5, y=y + h // 2)
        self.root.update()
        self.assertEqual((self.detailed, self.edited), ([2], []))

    def test_enter_on_google_row_opens_detail(self):
        self.p.tree.selection_set("2")
        self.p.tree.event_generate("<Return>")
        self.root.update()
        self.assertEqual((self.detailed, self.edited), ([2], []))

    def test_local_rows_unchanged(self):
        self.p.tree.selection_set("1")
        self.p.tree.event_generate("<Return>")
        self.p.tree.event_generate("<Delete>")
        self.root.update()
        self.assertEqual((self.edited, self.deleted, self.detailed), ([1], [1], []))


if __name__ == "__main__":
    unittest.main()
