import unittest

from desktop_calendar.ui import theme


class ThemeTest(unittest.TestCase):
    def test_day_fg(self):
        self.assertEqual(theme.day_fg("holiday", True), theme.SUN)
        self.assertEqual(theme.day_fg("sat", True), theme.SAT)
        self.assertEqual(theme.day_fg("weekday", True), theme.INK)
        self.assertEqual(theme.day_fg("holiday", False), theme.OTHER_SUN)
        self.assertEqual(theme.day_fg("sat", False), theme.OTHER_SAT)
        self.assertEqual(theme.day_fg("weekday", False), theme.OTHER_INK)

    def test_pick_font_family(self):
        self.assertEqual(theme.pick_font_family(["Arial", "Meiryo UI"]), "Meiryo UI")
        self.assertEqual(theme.pick_font_family(["Meiryo UI", "Yu Gothic UI"]), "Yu Gothic UI")
        self.assertIsNone(theme.pick_font_family([]))
