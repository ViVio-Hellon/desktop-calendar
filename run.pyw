"""ソース実行・自動起動用の入口。src を sys.path に入れて main() を呼ぶ。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

if __name__ == "__main__":
    from desktop_calendar.__main__ import main
    raise SystemExit(main())
