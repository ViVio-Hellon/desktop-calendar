"""版数の確認（リリース用）。版数の正本は src/desktop_calendar/__init__.py の __version__。

使い方:
  python packaging/check_version.py <タグ>   タグが v<版数> なら 0、違えば 1
  python packaging/check_version.py --print  版数だけを出力
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

INIT_PY = Path(__file__).resolve().parents[1] / "src" / "desktop_calendar" / "__init__.py"
_VERSION_RE = re.compile(r"""^__version__\s*=\s*["']([^"']+)["']""", re.MULTILINE)


def read_version(init_py: Path) -> str:
    """__init__.py を import せずに __version__ の値を読む。見つからなければ ValueError。"""
    match = _VERSION_RE.search(Path(init_py).read_text(encoding="utf-8"))
    if match is None:
        raise ValueError(f"__version__ not found in {init_py}")
    return match.group(1)


def check_tag(tag: str, version: str) -> None:
    """タグが v<版数> でなければ、理由を stderr に出して SystemExit(1)。"""
    expected = "v" + version
    if tag != expected:
        print(f"tag {tag!r} does not match __version__ {version!r} (expected {expected!r})",
              file=sys.stderr)
        raise SystemExit(1)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: check_version.py <tag> | --print", file=sys.stderr)
        return 2
    version = read_version(INIT_PY)
    if argv[0] == "--print":
        print(version)
        return 0
    check_tag(argv[0], version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
