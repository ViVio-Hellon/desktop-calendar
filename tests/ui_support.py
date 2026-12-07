"""UIテスト共通: Tk ルートの生成（tkinter/ディスプレイが無ければスキップ）。"""
import unittest


def make_root():
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception as e:  # ImportError / TclError
        raise unittest.SkipTest(f"Tk を利用できません: {e}")
    return root
