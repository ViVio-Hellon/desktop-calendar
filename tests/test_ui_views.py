import unittest
from datetime import date

from tests.ui_support import make_root
from desktop_calendar.ui.calendar_view import CalendarView
from desktop_calendar.ui.day_panel import DayPanel


class CalendarViewTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.picked, self.activated = [], []
        self.v = CalendarView(self.root, on_shift=lambda d: None, on_today=lambda: None,
                              on_select=self.picked.append, on_activate=self.activated.append)
        self.v.pack(fill="both", expand=True)
        self.root.geometry("260x300")

    def tearDown(self):
        self.root.destroy()

    def _show(self, y=2026, m=12, today=date(2026, 12, 7)):
        self.v.show(y, m, selected=date(2026, 12, 7), today=today,
                    marked={date(2026, 12, 7)}, holidays={})
        self.root.update()

    def test_calendar_click_selects_date(self):
        self._show()
        x, y = self.v.cell_center(date(2026, 12, 18))
        self.v.canvas.event_generate("<Button-1>", x=x, y=y)
        self.root.update()
        self.assertEqual(self.picked, [date(2026, 12, 18)])

    def test_other_month_cell_is_clickable(self):
        self._show()
        x, y = self.v.cell_center(date(2026, 11, 29))
        self.v.canvas.event_generate("<Button-1>", x=x, y=y)
        self.root.update()
        self.assertEqual(self.picked, [date(2026, 11, 29)])

    def test_nav_disabled_at_range_edge(self):
        self._show(2100, 12)
        self.assertTrue(self.v.next_btn.instate(["disabled"]))
        self.assertFalse(self.v.prev_btn.instate(["disabled"]))
        self._show(2000, 1)
        self.assertTrue(self.v.prev_btn.instate(["disabled"]))

    def test_today_in_other_month_not_highlighted(self):
        self._show(today=date(2027, 1, 1))
        self.assertEqual(self.v.canvas.find_withtag("today"), ())
        self._show()
        self.assertNotEqual(self.v.canvas.find_withtag("today"), ())

    def test_double_click_activates(self):
        self._show()
        x, y = self.v.cell_center(date(2026, 12, 10))
        for ev in ("<Button-1>", "<ButtonRelease-1>", "<Button-1>", "<ButtonRelease-1>"):
            self.v.canvas.event_generate(ev, x=x, y=y)
        self.root.update()
        self.assertEqual(self.activated, [date(2026, 12, 10)])

    def test_double_click_on_other_month_cell_activates_clicked_date(self):
        """1回目のクリックで月が変わって格子が描き直されても、押した日付で開く。"""
        def select(d):
            self.picked.append(d)
            self.v.show(d.year, d.month, selected=d, today=date(2026, 12, 7),
                        marked=set(), holidays={})

        self.v._on_select = select
        self._show()
        target = date(2027, 1, 2)  # 2026年12月の格子の最下段（薄い日）
        x, y = self.v.cell_center(target)
        for ev in ("<Button-1>", "<ButtonRelease-1>", "<Button-1>", "<ButtonRelease-1>"):
            self.v.canvas.event_generate(ev, x=x, y=y)
            self.root.update()
        self.assertEqual(self.picked, [target])
        self.assertEqual(self.activated, [target])

    def test_number_y_same_for_marked_and_unmarked(self):
        self._show()
        def num_y(d):
            tag = f"cell_{d.isoformat()}"
            for i in self.v.canvas.find_withtag(tag):
                if self.v.canvas.type(i) == "text":
                    return self.v.canvas.coords(i)[1]
        self.assertEqual(num_y(date(2026, 12, 7)), num_y(date(2026, 12, 8)))

    def test_cells_follow_resize(self):
        self._show()
        x0, y0 = self.v.cell_center(date(2026, 12, 31))
        self.root.geometry("400x500")
        self.root.update()
        x1, y1 = self.v.cell_center(date(2026, 12, 31))
        self.assertGreater(x1, x0)
        self.assertGreater(y1, y0)


class DayPanelTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.edited, self.deleted, self.added = [], [], []
        self.p = DayPanel(self.root, on_add=lambda: self.added.append(1),
                          on_edit=self.edited.append, on_delete=self.deleted.append,
                          on_detail=lambda i: None)
        self.p.pack(fill="both", expand=True)

    def tearDown(self):
        self.root.destroy()

    def test_panel_heading_and_rows(self):
        self.p.show(date(2027, 1, 1), "元日",
                    [(5, "終日", "初詣", False), (3, "09:00", "年始挨拶", False)])
        self.assertEqual(self.p.heading_text(), "1月1日（金）元日")
        self.assertEqual(self.p.row_ids(), [5, 3])

    def test_panel_empty_shows_placeholder(self):
        self.p.show(date(2026, 12, 7), "", [])
        self.root.update()
        self.assertEqual(self.p.row_ids(), [])
        self.assertIn("予定はありません", self.p.empty_label["text"])
        self.assertTrue(self.p.empty_label.winfo_ismapped())

    def test_panel_keys(self):
        self.p.show(date(2026, 12, 7), "", [(5, "終日", "a", False), (3, "09:00", "b", False)])
        self.root.update()
        self.p.tree.focus_force()
        self.root.update()
        self.p.tree.selection_set("3")
        self.assertEqual(self.p.selected_id(), 3)
        self.p.tree.event_generate("<Return>")
        self.p.tree.event_generate("<Delete>")
        self.root.update()
        self.assertEqual(self.edited, [3])
        self.assertEqual(self.deleted, [3])

    def test_three_rows_in_small_panel_have_scrollbar(self):
        self.p.show(date(2026, 12, 22), "", [(7, "13:00", "a", False), (8, "15:00", "b", False),
                     (9, "16:30", "c", False)])
        self.root.update()
        self.assertEqual(self.p.row_ids(), [7, 8, 9])
        self.assertTrue(self.p.scroll.winfo_ismapped())

    def test_add_button(self):
        self.p.add_btn.invoke()
        self.assertEqual(self.added, [1])


class DayPanelScaleTests(unittest.TestCase):
    """列幅は表示倍率に合わせる（100% は 48・120 のまま）。"""

    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        self.root.destroy()

    def _widths(self, scaling):
        self.root.tk.call("tk", "scaling", scaling)
        p = DayPanel(self.root, on_add=lambda: None, on_edit=lambda i: None,
                     on_delete=lambda i: None, on_detail=lambda i: None)
        return p.tree.column("time", "width"), p.tree.column("title", "width")

    def test_column_widths_at_100_percent(self):
        self.assertEqual(self._widths(96 / 72), (48, 120))

    def test_column_widths_at_150_percent(self):
        tw, cw = self._widths(144 / 72)
        self.assertAlmostEqual(tw, 72, delta=1)
        self.assertAlmostEqual(cw, 180, delta=1)

if __name__ == "__main__":
    unittest.main()
