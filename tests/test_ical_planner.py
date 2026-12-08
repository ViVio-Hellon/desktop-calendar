import unittest
from datetime import date

from desktop_calendar.core.repository import ImportedEvent
from desktop_calendar.ical.planner import plan

WIN = (date(2026, 11, 8), date(2027, 12, 8))


def ev(key, h="h", d=date(2026, 12, 10), end=None):
    return ImportedEvent(key, h, "t", d, None, end, None, "")


class PlannerTest(unittest.TestCase):
    def test_first_import_adds_all(self):
        p = plan({}, [ev("a"), ev("b")], WIN)
        self.assertEqual([e.source_key for e in p.adds], ["a", "b"])
        self.assertEqual((p.updates, p.delete_ids), ([], []))

    def test_second_import_no_change(self):
        idx = {"a": (1, "h", date(2026, 12, 10), None)}
        p = plan(idx, [ev("a")], WIN)
        self.assertEqual((p.adds, p.updates, p.delete_ids), ([], [], []))

    def test_hash_change_updates(self):
        idx = {"a": (7, "old", date(2026, 12, 10), None)}
        e = ev("a", "new")
        p = plan(idx, [e], WIN)
        self.assertEqual(p.updates, [(7, e)])
        self.assertEqual((p.adds, p.delete_ids), ([], []))

    def test_missing_is_deleted(self):
        idx = {"a": (1, "h", date(2026, 12, 10), None),
               "b": (2, "h", date(2026, 12, 11), None)}
        p = plan(idx, [ev("a")], WIN)
        self.assertEqual(p.delete_ids, [2])

    def test_ended_before_window_kept(self):
        idx = {"old": (1, "h", date(2026, 10, 1), date(2026, 11, 7)),
               "oldsingle": (2, "h", date(2026, 11, 7), None)}
        self.assertEqual(plan(idx, [], WIN).delete_ids, [])

    def test_overlapping_start_deleted(self):
        idx = {"x": (1, "h", date(2026, 11, 1), date(2026, 11, 8)),
               "edge": (2, "h", date(2026, 11, 8), None),
               "last": (3, "h", date(2027, 12, 8), None),
               "after": (4, "h", date(2027, 12, 9), None)}
        self.assertEqual(sorted(plan(idx, [], WIN).delete_ids), [1, 2, 3])

    def test_duplicate_key_first_wins(self):
        a1, a2 = ev("a", "1"), ev("a", "2")
        p = plan({}, [a1, a2], WIN)
        self.assertEqual(p.adds, [a1])
        idx = {"a": (5, "0", date(2026, 12, 10), None)}
        p = plan(idx, [a1, a2], WIN)
        self.assertEqual(p.updates, [(5, a1)])
