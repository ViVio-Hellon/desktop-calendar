import sys
import unittest
from unittest import mock

from desktop_calendar.win import msgbox


class NativeErrorBoxTest(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "Windows 以外での動き")
    def test_returns_false_off_windows(self):
        self.assertIs(msgbox.native_error_box("t", "m"), False)

    def test_calls_message_box_with_error_icon(self):
        calls = []
        fake = mock.Mock()
        fake.MessageBoxW.side_effect = lambda hwnd, text, caption, flags: calls.append(
            (hwnd, text, caption, flags)) or 1
        with mock.patch.object(msgbox.sys, "platform", "win32"), \
             mock.patch.object(msgbox, "_user32", lambda: fake):
            self.assertIs(msgbox.native_error_box("カレンダー", "エラーです"), True)
        self.assertEqual(calls, [(None, "エラーです", "カレンダー",
                                  msgbox.MB_OK | msgbox.MB_ICONERROR | msgbox.MB_SETFOREGROUND)])


if __name__ == "__main__":
    unittest.main()
