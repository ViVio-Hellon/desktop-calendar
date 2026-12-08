"""アプリのアイコン assets/app.ico を標準ライブラリだけで生成する。

使い方: python3.12 tools/make_icon.py
図柄: 白地・灰色の枠・上部に赤い帯（カレンダーの見出し）。16x16 と 32x32 の32bit BMP形式。
"""
from __future__ import annotations

import struct
from pathlib import Path

WHITE = (0xFF, 0xFF, 0xFF)
BORDER = (0xB4, 0xB5, 0xBB)
RED = (0xD6, 0x33, 0x2A)
SIZES = (16, 32)


def _pixel(x: int, y: int, size: int) -> tuple[int, int, int]:
    """y は上からの行。赤い帯は高さの約1/4。"""
    if y < size // 4:
        return RED
    if x in (0, size - 1) or y == size - 1:
        return BORDER
    return WHITE


def _image(size: int) -> bytes:
    """ICO 内の BMP（BITMAPINFOHEADER + XOR 画素 + AND マスク）。行は下から上。"""
    # ICO では高さを2倍にして書く（XOR と AND マスクの合計）
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    xor = bytearray()
    for y in range(size - 1, -1, -1):
        for x in range(size):
            r, g, b = _pixel(x, y, size)
            xor += bytes((b, g, r, 0xFF))
    mask_row = ((size + 31) // 32) * 4  # 1bpp、行は4バイト境界。0 = 不透明
    return header + bytes(xor) + bytes(mask_row * size)


def make_ico(path: Path) -> None:
    images = [_image(s) for s in SIZES]
    out = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for s, img in zip(SIZES, images):
        out += struct.pack("<BBBBHHII", s, s, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    for img in images:
        out += img
    Path(path).write_bytes(bytes(out))


if __name__ == "__main__":
    make_ico(Path(__file__).resolve().parents[1] / "assets" / "app.ico")
