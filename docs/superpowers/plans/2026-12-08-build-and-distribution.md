# 開発・ビルド・配布 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 手元の Windows で `run.pyw` から確認でき、GitHub Actions の Windows でテスト・EXE（onedir）ビルド・EXE 起動確認・zip 配布までできるようにする。

**Architecture:** アプリ本体は変えず、テスト用の名前引数・アイコン・窓アイコンだけを足す。ビルド用のファイルは `packaging/`、CI は `.github/workflows/` に置く。zip 作成と版数確認は標準ライブラリの小さなスクリプトにして Linux でもテストする。

**Tech Stack:** Python 3.12 標準ライブラリ（実行時）、PyInstaller 6.x（Actions 内のみ）、GitHub Actions `windows-latest`、PowerShell 7（Actions の既定シェル）

**Spec:** `docs/superpowers/specs/2026-12-08-build-and-distribution-design.md`（本体は `docs/superpowers/specs/2026-12-07-desktop-calendar-design.md`）。この計画は旧計画 `docs/superpowers/plans/2026-12-07-desktop-calendar.md` の Task 12・13 を置き換える。

## Global Constraints

- 実行時に標準ライブラリ以外を import しない。PyInstaller は `packaging/requirements-build.txt` で Actions の中だけで入れる（`requirements.txt` は作らない）
- 配布形式は PyInstaller **onedir**、`--windowed`、名前 `DesktopCalendar`、入口 `run.pyw`、`pathex` に `src`、`assets/app.ico` を `assets` に同梱し EXE アイコンにも使う
- 配布 zip: `DesktopCalendar-<__version__>.zip`、中身は `DesktopCalendar/DesktopCalendar.exe`・`DesktopCalendar/_internal/…`・`DesktopCalendar/README.txt`（UTF-8 BOM 付き、ファイル名は ASCII）
- 版数の正本は `src/desktop_calendar/__init__.py` の `__version__`。タグは `v<__version__>`、不一致ならリリース失敗
- 同じタグの Release が既にあれば失敗させる（上書き・差し替えをしない）
- 予定データは `%LOCALAPPDATA%\DesktopCalendar\`（既存）。EXE の隣に何も書かない
- テスト用の名前引数の既定値は今の名前（`Local\DesktopCalendar_SingleInstance`、`DesktopCalendarTrayWnd`、`DesktopCalendar`）。アプリの挙動は変えない。Windows 実機テストは実アプリの名前・レジストリ値に触れない
- 文書（README.md・README.txt・手順書）は日本語
- `TEST` = `PYTHONPATH=src xvfb-run -a python3.12 -m unittest discover -s tests -t . -v`（Linux）。全件 OK・警告なし
- コミットは各タスク末尾。メッセージ末尾に自分のハーネスの Co-Authored-By / Claude-Session 行

## Review Focus

1. Actions の Windows ランナーで tkinter の窓が作れない → 起動確認が失敗したら release を止め、ログ（app.log・EXE の終了コード）を成果物に残して原因が分かること（Task B4）
2. 日本語を含むパス（ユーザー名が日本語の `%LOCALAPPDATA%`、展開先フォルダ）で EXE とソース起動が動くこと → smoke_test は一時フォルダ名に日本語を含める（Task B3）
3. 古い版が常駐中に新しい版のフォルダへ入れ替えて起動 → 新しい版は旧版を前面に出して終了し、データに触れない（Task B5 の手順書の項目）
4. タグを付け間違えた（`v0.1.1` なのに `__version__` が `0.1.0`）→ ビルド前に失敗して何も公開しない（Task B4、`check_version.py` のテスト）
5. 自動起動を ON にしたままフォルダを移動・更新 → 次の起動で登録先が新しい EXE に直る（Task B5 の手順書の項目。コードは既存の `refresh_path_if_enabled`）

---

### Task B1: アイコンを作り、EXE・窓・トレイに使う

**Files:**
- Create: `tools/make_icon.py`, `assets/app.ico`（生成物をコミット）, `tests/test_icon.py`
- Modify: `src/desktop_calendar/__main__.py`（窓アイコンの設定）

**Interfaces:**
- Produces: `tools/make_icon.make_ico(path: Path) -> None` — 標準ライブラリ（`struct`）だけで 16×16 と 32×32 の 32bit BMP 形式を含む .ico を書く。図柄: 白地 `#FFFFFF`・灰色の枠 `#B4B5BB`・上部に赤 `#D6332A` の帯（高さは全体の約 1/4）。`python3.12 tools/make_icon.py` で `assets/app.ico` を上書き生成
- Produces: `__main__._apply_window_icon(root: tk.Tk, icon: Path | None) -> None` — Windows で icon があれば `root.iconbitmap(default=str(icon))`。Windows 以外・None・`tk.TclError` は何もしない（ログに debug）
- Consumes: `resource_path`, `__main__._icon_path()`（既存）

- [ ] **Step 1: テストを書く**（`tests/test_icon.py`）
  - `test_header_and_entries`: 一時ファイルに `make_ico` → 先頭6バイトが `struct.unpack("<HHH")` で `(0, 1, 2)`、エントリの幅・高さが `(16,16)` と `(32,32)`、各画像の `bpp == 32`
  - `test_red_band_and_white_body`: 32×32 画像の BMP 画素（下から上の順に注意）で、最上段付近の中央が `#D6332A`、中央付近が `#FFFFFF`、左端の列が `#B4B5BB`
  - `test_committed_icon_matches_generator`: `assets/app.ico` のバイト列 == 一時ファイルに生成したバイト列（コミット忘れ・手編集を検出）
  - `test_window_icon_noop_off_windows`: Linux では `_apply_window_icon(root, Path("x.ico"))` が例外を出さず `iconbitmap` を呼ばない
- [ ] **Step 2: 失敗を確認** — `TEST` → 上の4件が FAIL/ERROR
- [ ] **Step 3: 実装** — `make_ico`、`assets/app.ico` を生成、`_run` で `tk.Tk()` の直後に `_apply_window_icon(root, _icon_path())`
- [ ] **Step 4: 通過を確認** — `TEST` → 全件 OK
- [ ] **Step 5: コミット** — `git commit -m "build: アプリのアイコン（EXE・窓・トレイ）"`

---

### Task B2: テスト用の名前引数と Windows 実機テスト

**Files:**
- Modify: `src/desktop_calendar/win/single_instance.py`, `src/desktop_calendar/win/autostart.py`, `src/desktop_calendar/win/tray.py`
- Create: `tests/test_win_real.py`
- Modify: `tests/test_win_fallbacks.py`（既定値のテストを足す）

**Interfaces:**
- Produces:
  - `SingleInstance(*, mutex_name: str = MUTEX_NAME, tray_class: str = TRAY_CLASS)` — `acquire()` は `mutex_name`、`notify_existing()` は `tray_class` を使う
  - `Autostart(*, value_name: str = VALUE_NAME)` — `is_enabled` / `set_enabled` / `refresh_path_if_enabled` / `_read` が `value_name` を使う（`_read` は staticmethod からインスタンスメソッドへ）
  - `TrayIcon(on_command, *, tooltip="カレンダー", icon_path=None, class_name: str = TRAY_CLASS)` — 窓クラスの登録・作成・解除に `class_name` を使う
- Consumes: `tray._api()` の `NOTIFYICONDATAW` / `WNDCLASSW`、`monitors._api()` の `MONITORINFO`、`get_monitors(root)`

- [ ] **Step 1: テストを書く**
  - `tests/test_win_fallbacks.py`: `test_default_names_unchanged` — 引数なしで作った各クラスが既定名を使う（偽の kernel32 / winreg / user32 に渡った名前で確認）
  - `tests/test_win_real.py`（クラス全体に `@unittest.skipUnless(sys.platform == "win32", "Windows only")`、名前は `f"Local\\DesktopCalendar_Test_{uuid4().hex}"` などテストごとに一意）:
    - `test_struct_sizes`: `sizeof(NOTIFYICONDATAW) == 976`、`sizeof(WNDCLASSW) == 72`、`sizeof(MONITORINFO) == 40`
    - `test_second_instance_refused`: 同じテスト用 mutex 名で `a.acquire()` → True、`b.acquire()` → False、`a.release()` 後に新しい `c.acquire()` → True
    - `test_autostart_roundtrip`: テスト用値名で `set_enabled(True)` → `is_enabled()` True かつ値が `build_command(...)` と同じ → `set_enabled(False)` → False。`addCleanup` で値を必ず消す。実アプリの値 `DesktopCalendar` の有無が前後で変わらないことも確認
    - `test_monitors_real`: `get_monitors(root)` の作業領域が1つ以上、各 `right > left` かつ `bottom > top`
    - `test_tray_start_stop`: テスト用クラス名で `start()` が True を返し、`stop()` 後にスレッドが終了（`icon_visible` は問わない）
    - `test_notify_existing_finds_tray`: テスト用クラス名で `TrayIcon` を start → 同じクラス名の `SingleInstance.notify_existing()` が True、トレイの `on_command` に `"show"` が届く（最大2秒待つ）
- [ ] **Step 2: 失敗を確認** — `TEST` → `test_default_names_unchanged` が FAIL（引数が無い）、`test_win_real` は Linux で skip
- [ ] **Step 3: 実装** — 3クラスにキーワード引数を足し、モジュール定数の直接参照をインスタンスの値に置き換える
- [ ] **Step 4: 通過を確認** — `TEST` → 全件 OK、skip は `test_win_real` の分だけ（件数を報告）
- [ ] **Step 5: コミット** — `git commit -m "test: Windows 実機テストとテスト用の名前引数"`

（Windows 上での実行は Task B4 の test.yml で確かめる）

---

### Task B3: パッケージング（spec・起動確認・zip・利用者向け説明）

**Files:**
- Create: `packaging/DesktopCalendar.spec`, `packaging/requirements-build.txt`, `packaging/smoke_test.ps1`, `packaging/README.txt`, `packaging/make_zip.py`, `packaging/check_version.py`, `tests/test_packaging.py`

**Interfaces:**
- Produces:
  - `packaging/make_zip.py`: `make_zip(dist_dir: Path, readme: Path, out_dir: Path, version: str) -> Path` — `dist_dir`（PyInstaller の `dist/DesktopCalendar`）の中身と README.txt を、zip 内 `DesktopCalendar/` 以下に入れて `out_dir/DesktopCalendar-<version>.zip` を作り、そのパスを返す。`DesktopCalendar.exe` が無ければ `FileNotFoundError`。CLI: `python packaging/make_zip.py <dist_dir> <out_dir>`（版数は `src/desktop_calendar/__init__.py` から読む）
  - `packaging/check_version.py`: `read_version(init_py: Path) -> str`（import せず正規表現で `__version__ = "x.y.z"` を読む）、`check_tag(tag: str, version: str) -> None`（`tag != "v" + version` なら `SystemExit(1)` とメッセージ）。CLI: `python packaging/check_version.py <tag>` → 一致で 0、不一致で 1。`--print` で版数だけ出力
  - `packaging/smoke_test.ps1 -Exe <path> -Version <x.y.z>`: 成否は終了コード（0=合格）
- Consumes: `__main__` のログ行 `start (version <版数>)`（既存）、`DESKTOP_CALENDAR_HOME`（既存）

- [ ] **Step 1: テストを書く**（`tests/test_packaging.py`、Linux で動く）
  - `test_zip_layout`: 偽の dist（`DesktopCalendar.exe`・`_internal/base_library.zip` の空ファイル）で `make_zip` → zip のメンバーが `DesktopCalendar/DesktopCalendar.exe`・`DesktopCalendar/_internal/base_library.zip`・`DesktopCalendar/README.txt`、名前が `DesktopCalendar-0.1.0.zip`
  - `test_zip_member_names_ascii`: 全メンバー名が ASCII
  - `test_zip_missing_exe`: exe が無い dist → `FileNotFoundError`
  - `test_readme_bom_and_content`: `packaging/README.txt` が `b"\xef\xbb\xbf"` で始まり、`%LOCALAPPDATA%\Programs\DesktopCalendar`・`%LOCALAPPDATA%\DesktopCalendar`・`詳細情報`・`フォルダごと` を含む
  - `test_read_version`: 一時の `__init__.py`（`__version__ = "1.2.3"`）→ `"1.2.3"`。実リポジトリ → `desktop_calendar.__version__` と一致
  - `test_check_tag`: `check_tag("v0.1.0", "0.1.0")` は何も起きない、`check_tag("v0.1.1", "0.1.0")` と `check_tag("0.1.0", "0.1.0")` は `SystemExit`
  - `test_spec_mentions_required_settings`: spec の文字列に `run.pyw`・`assets`・`app.ico`・`DesktopCalendar`・`console=False`・`COLLECT(` を含み、`a.binaries` を EXE に渡す onefile の書き方（`EXE(... a.binaries ...)`）でない
  - `test_requirements_build_pinned`: `requirements-build.txt` の非空行がすべて `name==x.y.z` 形式で、`pyinstaller==6.` を含む
- [ ] **Step 2: 失敗を確認** — `TEST` → 新規テストが FAIL/ERROR
- [ ] **Step 3: 実装**
  - `DesktopCalendar.spec`: onedir（`EXE(pyz, a.scripts, [], exclude_binaries=True, name="DesktopCalendar", console=False, icon=<repo>/assets/app.ico)` ＋ `COLLECT`）、`Analysis([<repo>/run.pyw], pathex=[<repo>/src], datas=[(<repo>/assets/app.ico, "assets")])`。リポジトリ直下は `SPECPATH` の親から求める
  - `requirements-build.txt`: 実装時点の PyInstaller 6.x 最新版を `==` で固定（PyPI で確認し、版数を報告）
  - `README.txt`: 設計書 §4.3 の5項目（置き場所・起動と警告・更新・データの場所と「消さない」・アンインストール）。UTF-8 BOM
  - `smoke_test.ps1`: 設計書 §4.5 手順4のとおり。`DESKTOP_CALENDAR_HOME` は `$env:RUNNER_TEMP`（無ければ `$env:TEMP`）配下の `dc-smoke-テスト-<乱数>`。1回目: 最大20秒で `calendar.db`・`backup\calendar_<今日>_*.db`・`logs\app.log` 内の `start (version <Version>)` を待ち、プロセスが生きていることを確認して `Stop-Process`。2回目: ログの `start (version` 行が2つになり生きていることを確認して停止。失敗時は app.log の中身と EXE の終了コードを出力して `exit 1`
- [ ] **Step 4: 通過を確認** — `TEST` → 全件 OK
- [ ] **Step 5: Linux での試しビルド（spec の確認）** — スクラッチの venv に `requirements-build.txt` を入れて `pyinstaller --noconfirm --workpath <scratch>/work --distpath <scratch>/dist packaging/DesktopCalendar.spec` → `dist/DesktopCalendar/DesktopCalendar` と `_internal/assets/app.ico` ができる。`DESKTOP_CALENDAR_HOME=<一時> xvfb-run -a timeout 8 <scratch>/dist/DesktopCalendar/DesktopCalendar; echo $?` → 124（起動して常駐）、一時フォルダに `calendar.db` と `logs/app.log`（`start (version 0.1.0)`）。リポジトリ内に `build/`・`dist/` を残さない
- [ ] **Step 6: コミット** — `git commit -m "build: PyInstaller onedir 設定・起動確認・配布 zip"`

---

### Task B4: GitHub Actions（テストとリリース）

**Files:**
- Create: `.github/workflows/test.yml`, `.github/workflows/release.yml`

**Interfaces:**
- Consumes: Task B3 の `check_version.py`・`make_zip.py`・`smoke_test.ps1`・spec・`requirements-build.txt`、Task B2 の `tests/test_win_real.py`

- [ ] **Step 1: `test.yml`** — `on: push`（全ブランチ）と `pull_request`。`runs-on: windows-latest`、`actions/checkout@v4`、`actions/setup-python@v5`（`python-version: "3.12"`）、`env: PYTHONPATH: src`、`python -m unittest discover -s tests -t . -v`。`permissions: contents: read`
- [ ] **Step 2: `release.yml`** — `on: push: tags: ["v*"]` と `workflow_dispatch`。`permissions: contents: write`。手順:
  1. checkout → setup-python 3.12
  2. タグのときだけ `python packaging/check_version.py ${{ github.ref_name }}`。版数は `python packaging/check_version.py --print` で取り `GITHUB_ENV` へ
  3. 全テスト（test.yml と同じコマンド）
  4. `pip install -r packaging/requirements-build.txt` → `pyinstaller --noconfirm --workpath "$env:RUNNER_TEMP\pyi" --distpath dist packaging/DesktopCalendar.spec`
  5. `pwsh packaging/smoke_test.ps1 -Exe dist/DesktopCalendar/DesktopCalendar.exe -Version $env:VERSION`。失敗時も `if: always()` で smoke のデータフォルダ（app.log）を `actions/upload-artifact@v4` で保存
  6. `python packaging/make_zip.py dist/DesktopCalendar out` → `actions/upload-artifact@v4`（名前 `DesktopCalendar-<版数>`）
  7. タグのときだけ: `gh release view $TAG` が成功したら `exit 1`（既存は差し替えない）、無ければ `gh release create $TAG out/DesktopCalendar-<版数>.zip --title "DesktopCalendar <版数>" --notes "..."`（`GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}`）
- [ ] **Step 3: 構文の確認** — 手元にある YAML 読み取り手段（`ruby -ryaml -e 'YAML.load_file(ARGV[0])' <file>` など）で2ファイルがエラーなく読めること。手段が無ければその旨を報告し、Step 5 の Actions 実行結果で確かめる
- [ ] **Step 4: コミットして push** — `git commit -m "ci: Windows でのテストと EXE リリース"` → push（コントローラーが行う）
- [ ] **Step 5: 実行の確認（コントローラー）** — push で走った test.yml の結果を `gh api repos/ViVio-Hellon/desktop-calendar/actions/runs?branch=claude/quirky-wright-j5dcvk&per_page=5` で確認 → `conclusion: success`。`test_win_real` が skip されずに走ったことをジョブのログで確認。続けて `gh api -X POST repos/ViVio-Hellon/desktop-calendar/actions/workflows/release.yml/dispatches -f ref=claude/quirky-wright-j5dcvk` で手動実行 → ビルド・起動確認・zip 成果物まで success（Release は作られない）。失敗したらログを読み、原因を直して再実行

> **タグ付け（`v0.1.0` の Release 公開）はこの計画では行わない。** 公開は外から見える操作なので、工程8の実機確認の後にユーザーの了承を得てから行う。

---

### Task B5: README・実機確認手順書・記録の更新

**Files:**
- Create: `README.md`, `docs/windows-test-checklist.md`
- Modify: `requirements.md`（進捗表・§8 技術構成の EXE 化の行・§10 確認事項・§11 変更履歴）、`docs/superpowers/specs/2026-12-07-desktop-calendar-design.md`（§6.3 ソース実行時の自動起動コマンドを `"<pythonw.exe>" "<repo>\run.pyw"` に、§7.3 `dates_with_events(start, end)` に、EXE 形式の節を「2026-12-08 設計書で onedir に変更」と追記）、`docs/superpowers/plans/2026-12-07-desktop-calendar.md`（Task 12・13 の見出しの下に「2026-12-08 の計画 `2026-12-08-build-and-distribution.md` に置き換え」と1行）

- [ ] **Step 1: 全テスト** — `TEST` → 全件 OK、skip は `test_win_real` の分だけ
- [ ] **Step 2: `docs/windows-test-checklist.md`** — 冒頭に「自動テストで確認済み」「Actions の Windows で確認済み（test_win_real・EXE 起動確認）」「手で確認が必要」の対応表。続いて項目ごとに「操作」「期待結果」「結果（OK/NG/メモ）」の表:
  - **ソース起動（`run.pyw`）**: 旧計画 Task 12 Step 3 の全項目（月切替・年またぎ・うるう年 2028/2・祝日の赤、予定の追加・編集・削除・同日複数、終了→再起動、トレイ格納（×）・左クリック・右クリックメニュー全項目、常に手前、自動起動 ON→Windows 再起動→起動している / OFF→起動しない、多重起動で既存の窓が前面、窓位置サイズ復元、エクスプローラー再起動後のトレイアイコン、`calendar.db` を壊して起動→復元の案内、拡大率150%で文字がにじまない）。試すときは `set DESKTOP_CALENDAR_HOME=%TEMP%\dc-test` を使う
  - **EXE（Actions の成果物 zip）**: Python の無い状態（または PATH から外した状態）で起動、予定の保存→再起動で残る、自動起動 ON→再起動で起動、**常駐中に新しいフォルダへ入れ替えて起動→旧版が前面に出て新版は終了**、終了→入れ替え→起動で予定が残る、フォルダを移動して起動→自動起動の登録先が新しいパスになる（`reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v DesktopCalendar`）、SmartScreen の表示と「詳細情報→実行」で起動できる
- [ ] **Step 3: `README.md`**（日本語）— 概要、動作環境、開発時の起動（Python 3.12、`run.pyw` ダブルクリック / `pyw -3.12 run.pyw`、`DESKTOP_CALENDAR_HOME` で試用データを分ける）、自動テスト（`set PYTHONPATH=src` → `py -3.12 -m unittest discover -s tests -t . -v`）、データ保存場所と別PCへの移行（データフォルダをコピー）、バックアップと復元（トレイメニュー）、EXE の作り方（タグ `v<版数>` を push → Actions → Releases。手動実行は Actions の成果物）、版数の上げ方、祝日判定の保守（`core/holiday.py` は all-tools と同期）、`smoke_test.ps1` を手元で動かすときはアプリを終了してから、実機確認手順書へのリンク
- [ ] **Step 4: 記録の更新** — `requirements.md`: 進捗表の工程7「完了（自動テスト N 件・Actions の Windows で実行）」、工程8「手順書を用意、ユーザー確認待ち」、工程9「Actions で EXE ビルドと起動確認まで完了、Release 公開は実機確認後」。§8 の EXE 化の行を「PyInstaller onedir（GitHub Actions の Windows でのみ導入）」に。§10 の4・5を解決済みに。§11 に1行。設計書・旧計画の修正は Files のとおり
- [ ] **Step 5: コミット** — `git commit -m "docs: README・実機確認手順書・記録の更新"`

> **CHECKPOINT（工程8）:** 全体像のアーティファクトを更新し、ユーザーに手順書（ソース起動版）と Actions の成果物 zip（EXE 版）での Windows 実機確認を依頼する。結果を requirements.md に記録し、NG は systematic-debugging で直す。全項目 OK の後、ユーザーの了承を得て `v0.1.0` のタグを push し Release を公開する（工程9）。
