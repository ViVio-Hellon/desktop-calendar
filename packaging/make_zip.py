"""配布 zip を作る: DesktopCalendar-<版数>.zip（中身は DesktopCalendar/ 以下）。

使い方: python packaging/make_zip.py <dist_dir> <out_dir>
  dist_dir は PyInstaller の dist/DesktopCalendar。版数は src/desktop_calendar/__init__.py から読む。
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

APP_NAME = "DesktopCalendar"
EXE_NAME = APP_NAME + ".exe"
README_NAME = "README.txt"


def make_zip(dist_dir: Path, readme: Path, out_dir: Path, version: str) -> Path:
    """dist_dir の中身と README.txt を zip 内 DesktopCalendar/ 以下に入れ、zip のパスを返す。"""
    dist_dir = Path(dist_dir)
    if not (dist_dir / EXE_NAME).is_file():
        raise FileNotFoundError(f"{EXE_NAME} not found in {dist_dir}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{APP_NAME}-{version}.zip"
    files = sorted(p for p in dist_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            zf.write(path, f"{APP_NAME}/{path.relative_to(dist_dir).as_posix()}")
        zf.write(readme, f"{APP_NAME}/{README_NAME}")
    return target


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: make_zip.py <dist_dir> <out_dir>", file=sys.stderr)
        return 2
    from check_version import INIT_PY, read_version  # 同じフォルダ（スクリプト実行時は sys.path[0]）

    readme = Path(__file__).resolve().parent / README_NAME
    path = make_zip(Path(argv[0]), readme, Path(argv[1]), read_version(INIT_PY))
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
