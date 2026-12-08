# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 設定: onedir（フォルダ配布）・コンソールなし・アイコン付き。
# 使い方（リポジトリ直下で）:
#   pyinstaller --noconfirm --workpath <作業フォルダ> --distpath dist packaging/DesktopCalendar.spec
# → dist/DesktopCalendar/DesktopCalendar.exe と dist/DesktopCalendar/_internal/
import os

ROOT = os.path.dirname(os.path.abspath(SPECPATH))  # SPECPATH = packaging/ → その親がリポジトリ直下
ICON = os.path.join(ROOT, "assets", "app.ico")

a = Analysis(
    [os.path.join(ROOT, "run.pyw")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=[(ICON, "assets")],  # resource_path() は凍結時 _MEIPASS(_internal)/assets/app.ico を見る
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DesktopCalendar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=ICON,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="DesktopCalendar",
)
