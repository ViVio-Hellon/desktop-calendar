import importlib.util
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.ui_support import make_root
from desktop_calendar import __main__ as main_mod

REPO = Path(__file__).resolve().parents[1]


def _load_generator():
    spec = importlib.util.spec_from_file_location("make_icon", REPO / "tools" / "make_icon.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _entries(data):
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    out = []
    for i in range(count):
        w, h, _c, _r, _planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        out.append((w or 256, h or 256, bpp, data[offset:offset + size]))
    return (reserved, kind, count), out


def _pixel(image, size, x, y):
    """BMP は下から上の順。y は画面上の上からの行。BGRA → #RRGGBB。"""
    header = struct.unpack_from("<IiiHHI", image, 0)
    assert header[2] == size * 2  # XOR + AND マスクで高さは2倍
    row = size - 1 - y
    b, g, r, _a = image[header[0] + (row * size + x) * 4:][:4]
    return f"#{r:02X}{g:02X}{b:02X}"


class IconTest(unittest.TestCase):
    def setUp(self):
        self.mod = _load_generator()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "app.ico"
        self.mod.make_ico(self.path)

    def test_header_and_entries(self):
        head, entries = _entries(self.path.read_bytes())
        self.assertEqual(head, (0, 1, 2))
        self.assertEqual([(w, h) for w, h, _b, _d in entries], [(16, 16), (32, 32)])
        self.assertEqual([b for _w, _h, b, _d in entries], [32, 32])

    def test_red_band_and_white_body(self):
        _head, entries = _entries(self.path.read_bytes())
        image = entries[1][3]
        self.assertEqual(_pixel(image, 32, 16, 1), "#D6332A")
        self.assertEqual(_pixel(image, 32, 16, 16), "#FFFFFF")
        self.assertEqual(_pixel(image, 32, 0, 16), "#B4B5BB")

    def test_committed_icon_matches_generator(self):
        self.assertEqual((REPO / "assets" / "app.ico").read_bytes(), self.path.read_bytes())

    def test_window_icon_noop_off_windows(self):
        root = make_root()
        self.addCleanup(root.destroy)
        with mock.patch.object(root, "iconbitmap") as ib, mock.patch("os.name", "posix"):
            main_mod._apply_window_icon(root, Path("x.ico"))
        ib.assert_not_called()


if __name__ == "__main__":
    unittest.main()
