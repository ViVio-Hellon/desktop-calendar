import unittest

from desktop_calendar.core.geometry import Rect, fit_in_area, place_window
from desktop_calendar.core.settings import MIN_HEIGHT, MIN_WIDTH

MON = [Rect(0, 0, 1920, 1080)]
WORK = Rect(0, 0, 1920, 1040)


class PlaceWindowTest(unittest.TestCase):
    def test_offscreen_position_is_reset(self):
        self.assertEqual(place_window(2500, 100, 260, 430, MON, WORK),
                         (1920 - 260 - 16, 16, 260, 430))

    def test_none_position_uses_default(self):
        self.assertEqual(place_window(None, None, 260, 430, MON, WORK),
                         (1644, 16, 260, 430))
        self.assertEqual(place_window(5, None, 260, 430, MON, WORK),
                         (1644, 16, 260, 430))

    def test_visible_position_kept(self):
        self.assertEqual(place_window(100, 200, 260, 430, MON, WORK),
                         (100, 200, 260, 430))

    def test_partial_titlebar_overlap_kept(self):
        self.assertEqual(place_window(1900, 100, 260, 430, MON, WORK),
                         (1900, 100, 260, 430))

    def test_titlebar_strip_above_monitor_reset(self):
        # 帯は y=-100..-70 でモニター外
        self.assertEqual(place_window(100, -100, 260, 430, MON, WORK)[:2], (1644, 16))
        # 帯の一部(y=-10..20)が入っていれば維持
        self.assertEqual(place_window(100, -10, 260, 430, MON, WORK)[:2], (100, -10))

    def test_touching_edge_is_not_overlap(self):
        self.assertEqual(place_window(1920, 100, 260, 430, MON, WORK)[:2], (1644, 16))

    def test_second_monitor_counts(self):
        mons = [Rect(0, 0, 1920, 1080), Rect(1920, 0, 3840, 1080)]
        self.assertEqual(place_window(2500, 100, 260, 430, mons, WORK),
                         (2500, 100, 260, 430))

    def test_oversized_window_shrinks_to_work_area(self):
        work = Rect(0, 0, 800, 600)
        x, y, w, h = place_window(None, None, 1000, 900, [Rect(0, 0, 800, 600)], work)
        self.assertEqual((w, h), (800, 600))
        self.assertEqual((x, y), (0, 16))

    def test_default_x_not_left_of_work_area(self):
        work = Rect(100, 50, 900, 650)
        x, y, w, h = place_window(None, None, 800, 600, [work], work)
        self.assertEqual((x, y), (100, 66))

    def test_never_below_minimum(self):
        work = Rect(0, 0, 200, 300)
        _, _, w, h = place_window(None, None, 260, 430, [work], work)
        self.assertEqual((w, h), (MIN_WIDTH, MIN_HEIGHT))

    def test_scaled_minimum(self):
        """表示倍率に合わせた最小サイズを渡せる（150%: 330x540）。"""
        work = Rect(0, 0, 1920, 1040)
        _, _, w, h = place_window(None, None, 260, 430, [work], work, min_w=330, min_h=540)
        self.assertEqual((w, h), (330, 540))


class FitInAreaTest(unittest.TestCase):
    AREA = Rect(1920, 0, 3840, 1040)  # 右側のモニター（下にタスクバー）

    def test_inside_is_kept(self):
        self.assertEqual(fit_in_area(2000, 100, 300, 400, self.AREA), (2000, 100))

    def test_pushed_back_inside(self):
        self.assertEqual(fit_in_area(3700, 900, 300, 400, self.AREA), (3540, 640))
        self.assertEqual(fit_in_area(100, -50, 300, 400, self.AREA), (1920, 0))

    def test_larger_than_area_aligns_to_top_left(self):
        self.assertEqual(fit_in_area(2500, 500, 3000, 2000, self.AREA), (1920, 0))


if __name__ == "__main__":
    unittest.main()
