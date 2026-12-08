# デスクトップ常駐カレンダー（案B）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 案B「カレンダー＋予定パネル」の常駐カレンダーを Python 標準ライブラリだけで作り、SQLite に予定を保存し、トレイ常駐・自動起動・多重起動防止まで備えた EXE 化可能なアプリにする。

**Architecture:** `core/`（画面にも Windows にも依存しない純粋ロジック。Linux 上で自動テスト）、`ui/`（tkinter 画面。Xvfb 上でスモークテスト）、`win/`（ctypes / winreg の Windows 固有機能。Windows 以外では何もしない代替動作）の3層。`app.py` が3層をつなぎ、`__main__.py` が起動手順を担う。

**Tech Stack:** Python 3.12 標準ライブラリのみ（tkinter/ttk, sqlite3, ctypes, winreg, json, logging, unittest）。ビルドPCのみ PyInstaller。

**Spec:** `docs/superpowers/specs/2026-12-07-desktop-calendar-design.md`（仕様の正本は `requirements.md`）

**参照元:** `ViVio-Hellon/all-tools` の `tools/calendar`（日付の格子・月移動の範囲・祝日判定。ユーザー指示で流用）

## Global Constraints

- 実行時に標準ライブラリ以外を import しない（`requirements.txt` は作らない）。Python 3.12 で動くこと
- ブラウザ・Webサーバー・ソケット・ポートを使わない
- 画面文言は日本語。曜日表記は `["月","火","水","木","金","土","日"]`（`date.weekday()` の順）
- 色（`ui/theme.py` に定義、他所で直書きしない）: 背景 `#FFFFFF` / 文字 `#1B1B1F` / 日曜・祝日 `#D6332A` / 土曜 `#1F5FD1` / 今日の丸 `#EF8200`・文字 `#FFFFFF` 太字 / 選択セル背景 `#E9F0FE` / 前後月 通常 `#B4B5BB`・日曜祝日 `#EDA9A4`・土曜 `#A8BEEE` / 予定の点 `#555B66` 直径5px / 罫線 `#E6E6EA`
- フォント: `Yu Gothic UI` → `Meiryo UI` → Tk 既定。日付 10pt、月見出し 12pt 太字、曜日・補助 9pt
- 窓: 既定 260×430、最小 220×360。週は日曜始まり、格子は常に 6×7
- 予定名 1〜100文字（前後空白除去後）、メモ 0〜1000文字、時刻 `HH:MM`（00:00〜23:59）または未設定、日付 `YYYY-MM-DD`
- 予定の並び: 時刻なし → 時刻昇順 → id 昇順
- 表示できる月: 2000年1月〜2100年12月。祝日判定は `core/holiday.py`（all-tools から流用、中身を変えない）のみを使う
- データ保存先: `DESKTOP_CALENDAR_HOME` 環境変数 → `%LOCALAPPDATA%\DesktopCalendar` → （Windows 以外）`~/.local/share/DesktopCalendar`
- 予定データを黙って消さない・上書きしない。ログに予定名・メモを書かない
- テスト実行コマンド（以降 `TEST` と表記）: `PYTHONPATH=src xvfb-run -a python3.12 -m unittest discover -s tests -t . -v`
- コミットは各タスク末尾。メッセージ末尾にセッションの Co-Authored-By / Claude-Session 行を付ける
- 各フェーズ終了時に `requirements.md` の進捗表を更新する

## Review Focus

1. **トレイが起動できない環境で「×」を押す** → 窓が隠れたまま戻せなくなってはいけない。トレイ無効時は「×」で通常終了する（Task 9 のテスト `test_close_without_tray_quits`）
2. **保存した窓位置が今のモニター構成の外**（外部モニターを外した等）→ 主モニター作業領域の右上に出す（Task 7 のテスト `test_offscreen_position_is_reset`）
3. **深夜0時をまたいで常駐** → 今日の強調が翌日に移り、表示中の月と選択日は動かない（Task 9 のテスト `test_date_rollover_moves_today_only`）
4. **バックアップ自体が壊れている状態で復元** → 現在のDBを壊さずエラーを出す（Task 6 のテスト `test_restore_rejects_corrupt_backup`）
5. **2回目の起動** → 既存の窓が前面に出て、2つ目は何も作らず終了する（Task 11 のテスト `test_second_instance_exits_without_opening_db`）

---

## フェーズ1（工程4: 画面）

### Task 1: プロジェクト骨格と月の格子計算（all-tools の方式）

参照元: `ViVio-Hellon/all-tools` の `tools/calendar/calendar_app/presenters/calendar.py`（`clamp` / `grid_start` / `shift_month` / `_tone`）。読むだけなら `git clone --depth 1 https://github.com/ViVio-Hellon/all-tools /home/user/vivio-hellon/all-tools`。同じ規則で書き、docstring に「all-tools presenters/calendar.py と同じ規則」と出典を書く。

**Files:**
- Create: `src/desktop_calendar/__init__.py`（`__version__ = "0.1.0"`）, `src/desktop_calendar/core/__init__.py`, `src/desktop_calendar/core/calendar_grid.py`, `tests/__init__.py`, `tests/test_calendar_grid.py`, `.gitignore`（`__pycache__/`, `*.pyc`, `build/`, `dist/`, `.venv/`）
- Create: `run.pyw`（`src` を `sys.path` に入れて `desktop_calendar.__main__.main()` を呼ぶ。ソース実行・自動起動用）

**Interfaces:**
- Produces:
  - `CELL_COUNT = 42`, `MIN_YEAR = 2000`, `MAX_YEAR = 2100`
  - `@dataclass(frozen=True) class DayCell: date: datetime.date; in_month: bool`
  - `clamp(year: int, month: int) -> tuple[int, int]` — 範囲外は端の月（2100年13月→2100年12月、1999年→2000年1月）
  - `grid_start(year: int, month: int) -> date` — 1日を含む週の日曜
  - `month_grid(year: int, month: int) -> list[list[DayCell]]` — `grid_start` から42日を6行×7列に
  - `grid_range(year: int, month: int) -> tuple[date, date]` — 格子の最初と最後の日
  - `shift_month(year: int, month: int, delta: int) -> tuple[int, int]` — `clamp` 付き
  - `can_shift(year: int, month: int, delta: int) -> bool` — ◀▶ の有効・無効判定
  - `move_selection(selected: date, delta_months: int) -> date` — 移動先の月の同じ日、無ければ月末。範囲外へは動かない
  - `day_tone(d: date, holiday: str) -> str` — `"holiday"`（日曜または祝日）/ `"sat"` / `"weekday"`。all-tools の `_tone` と同じ優先順位だが、前後月でも `"out"` にしない（案Bは前後月も薄い赤・青で出すため）。薄くするかどうかは `in_month` を見て `theme.day_fg` が決める
  - `month_holidays(year: int, month: int) -> dict[date, str]` — 格子の42日のうち祝日のものだけ（Task 2 の `holiday_name` を使う。Task 2 の後に追加）

- [ ] **Step 1: 失敗するテストを書く** (`tests/test_calendar_grid.py`)

```python
def test_grid_is_6x7_and_starts_sunday(self):
    for y in range(MIN_YEAR, MAX_YEAR + 1):
        for m in range(1, 13):
            g = month_grid(y, m)
            self.assertEqual(len(g), 6); self.assertTrue(all(len(r) == 7 for r in g))
            for row in g:
                self.assertEqual(row[0].date.weekday(), 6)  # 日曜
                for i, c in enumerate(row[1:], 1):
                    self.assertEqual(c.date - row[i-1].date, timedelta(days=1))
            in_month = [c.date for r in g for c in r if c.in_month]
            self.assertEqual(in_month[0], date(y, m, 1))
            self.assertEqual(len(in_month), calendar.monthrange(y, m)[1])
def test_december_2026(self):
    g = month_grid(2026, 12)
    self.assertEqual(g[0][0].date, date(2026, 11, 29)); self.assertFalse(g[0][0].in_month)
    self.assertEqual(g[0][2].date, date(2026, 12, 1))
    self.assertEqual(g[5][6].date, date(2027, 1, 9))
def test_month_starting_on_sunday(self):            # 2026年2月1日は日曜 → 左上が2/1
    self.assertEqual(grid_start(2026, 2), date(2026, 2, 1))
def test_leap_february(self):
    for y, days in [(2000, 29), (2024, 29), (2028, 29), (2100, 28), (2026, 28)]:
        self.assertEqual(sum(c.in_month for r in month_grid(y, 2) for c in r), days)
def test_shift_month_across_years_and_edges(self):
    self.assertEqual(shift_month(2026, 12, 1), (2027, 1))
    self.assertEqual(shift_month(2027, 1, -1), (2026, 12))
    self.assertEqual(shift_month(2026, 5, -17), (2024, 12))
    self.assertEqual(shift_month(2100, 12, 1), (2100, 12))
    self.assertEqual(shift_month(2000, 1, -1), (2000, 1))
    self.assertFalse(can_shift(2100, 12, 1)); self.assertFalse(can_shift(2000, 1, -1)); self.assertTrue(can_shift(2026, 12, 1))
def test_move_selection_clamps_to_month_end(self):
    self.assertEqual(move_selection(date(2026, 3, 31), -1), date(2026, 2, 28))
    self.assertEqual(move_selection(date(2028, 3, 31), -1), date(2028, 2, 29))
    self.assertEqual(move_selection(date(2026, 1, 31), 1), date(2026, 2, 28))
    self.assertEqual(move_selection(date(2026, 12, 15), 1), date(2027, 1, 15))
    self.assertEqual(move_selection(date(2100, 12, 15), 1), date(2100, 12, 15))
def test_grid_range(self):
    self.assertEqual(grid_range(2026, 12), (date(2026, 11, 29), date(2027, 1, 9)))
def test_day_tone(self):
    self.assertEqual(day_tone(date(2026, 12, 6), ""), "holiday")     # 日曜
    self.assertEqual(day_tone(date(2026, 12, 5), ""), "sat")
    self.assertEqual(day_tone(date(2026, 12, 7), ""), "weekday")
    self.assertEqual(day_tone(date(2027, 1, 1), "元日"), "holiday")  # 前後月でも同じ（薄くするのは theme 側）
    self.assertEqual(day_tone(date(2026, 11, 3), "文化の日"), "holiday")
```

- [ ] **Step 2: 失敗を確認** — Run: `TEST` → Expected: `ModuleNotFoundError: desktop_calendar.core.calendar_grid`
- [ ] **Step 3: 実装** — `grid_start` は `first - timedelta(days=(first.weekday() + 1) % 7)`、`shift_month` は `index = year*12 + (month-1) + delta` から `clamp`（all-tools と同じ）
- [ ] **Step 4: 通過を確認** — Run: `TEST` → Expected: 全件 OK
- [ ] **Step 5: コミット** — `git add -A && git commit -m "feat: 月の6x7格子計算（all-tools と同じ規則）"`

### Task 2: 日本の祝日判定（all-tools の holiday.py を流用）

**Files:**
- Create: `src/desktop_calendar/core/holiday.py`（all-tools からコピー、中身は変えない）, `tests/test_holiday.py`（all-tools から移植）, `tests/test_holiday_csv.py`, `tests/data/syukujitsu.csv`, `tests/data/README.md`
- Modify: `src/desktop_calendar/core/calendar_grid.py`（`month_holidays` を追加）, `tests/test_calendar_grid.py`

**Interfaces:**
- Produces（all-tools と同じ）:
  - `holiday.holiday_name(d: date) -> str` — 祝日でなければ `""`（None ではない）
  - `holiday.is_holiday(d: date) -> bool`
  - `calendar_grid.month_holidays(year: int, month: int) -> dict[date, str]`

- [ ] **Step 1: 祝日判定をコピー** — `cp /home/user/vivio-hellon/all-tools/tools/calendar/calendar_app/holiday.py src/desktop_calendar/core/holiday.py`。冒頭の AddinBox 著作権表示コメントは引用条件なので削らない。docstring の末尾に1行「出典: ViVio-Hellon/all-tools tools/calendar/calendar_app/holiday.py（同期して保守する）」だけ追記
- [ ] **Step 2: all-tools のテストを移植** — `tests/test_holiday.py` をコピーし、import を `from desktop_calendar.core.holiday import holiday_name, is_holiday` に変える（テスト内容は変えない）
- [ ] **Step 3: 照合データを置く** — 内閣府 `https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv`（CP932）を UTF-8 に変換して全行を `tests/data/syukujitsu.csv` に保存。`tests/data/README.md` に出典（内閣府「国民の祝日について」）・取得日・加工内容（文字コード変換のみ）を書く

```bash
curl -sS -o /tmp/claude-0/s/470860368978/scratchpad/dl/syukujitsu.csv https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv
iconv -f cp932 -t utf-8 /tmp/claude-0/s/470860368978/scratchpad/dl/syukujitsu.csv | tr -d '\r' > tests/data/syukujitsu.csv
```

- [ ] **Step 4: CSV 照合テストを書く** (`tests/test_holiday_csv.py`)

```python
NAME_ALIASES = {"休日": {"振替休日", "国民の休日"},
                "休日（祝日扱い）": {"即位の日", "即位礼正殿の儀"},
                "体育の日（スポーツの日）": {"体育の日"}}
def test_dates_match_cabinet_office_csv(self):
    expected = load_csv()                                   # {date: name}、1955年〜
    first, last = min(expected), date(max(expected).year, 12, 31)
    actual = {d: n for d in daterange(first, last) if (n := holiday_name(d))}
    self.assertEqual(sorted(set(actual) - set(expected)), [])  # 余分な祝日
    self.assertEqual(sorted(set(expected) - set(actual)), [])  # 抜けた祝日
def test_names_match_since_2000(self):
    for d, name in load_csv().items():
        if d.year >= 2000:
            self.assertIn(holiday_name(d), NAME_ALIASES.get(name, {name}), d)
def test_month_holidays(self):                              # test_calendar_grid.py に追加
    h = month_holidays(2026, 12)
    self.assertEqual(h, {date(2027, 1, 1): "元日"})          # 格子に見える翌月分も含む
```

- [ ] **Step 5: 実行** — Run: `TEST` → Expected: 移植テストは OK。CSV 照合で差分が出た場合は、**holiday.py を勝手に直さず**差分の一覧をユーザーに報告し、all-tools 側と同じ直し方を相談する（両方のツールで判定をそろえるため）
- [ ] **Step 6: `month_holidays` を実装して通過を確認** — `TEST` → OK
- [ ] **Step 7: コミット** — `git commit -m "feat: 祝日判定を all-tools から流用し内閣府CSVで照合"`

### Task 3: 表示用の純粋関数とテーマ

**Files:**
- Create: `src/desktop_calendar/core/formatting.py`, `src/desktop_calendar/ui/__init__.py`, `src/desktop_calendar/ui/theme.py`, `tests/test_formatting.py`, `tests/test_theme.py`

**Interfaces:**
- Produces:
  - `formatting.WEEKDAYS_JA = ("月","火","水","木","金","土","日")`
  - `formatting.month_title(year, month) -> str` → `"2026年12月"`
  - `formatting.panel_heading(d: date, holiday: str) -> str`（holiday は `""` なら祝日なし） → `"12月7日（月）の予定"` / `"1月1日（金）元日"`
  - `formatting.time_label(start_time: str | None) -> str` → `"09:00"` / `"—"`
  - `theme` の色定数: `BG, INK, SUN, SAT, TODAY_FILL, TODAY_INK, SELECTED_BG, OTHER_INK, OTHER_SUN, OTHER_SAT, DOT, RULE`（値は Global Constraints）
  - `theme.day_fg(tone: str, in_month: bool) -> str` — `tone` は Task 1 の `day_tone` の戻り値。`("holiday", True)→SUN`, `("sat", True)→SAT`, `("weekday", True)→INK`, `("holiday", False)→OTHER_SUN`, `("sat", False)→OTHER_SAT`, `("weekday", False)→OTHER_INK`
  - `theme.pick_font_family(available: Iterable[str]) -> str | None` — `Yu Gothic UI` → `Meiryo UI` → None
  - `theme.fonts(root) -> dict[str, tkinter.font.Font]` キー `"day"`, `"day_bold"`, `"title"`, `"small"`

- [ ] **Step 1: テストを書く** — `panel_heading(date(2026,12,7), "") == "12月7日（月）の予定"`、`panel_heading(date(2027,1,1), "元日") == "1月1日（金）元日"`、`month_title(2026,12) == "2026年12月"`、`time_label(None) == "—"`、`day_fg("holiday", True) == SUN`、`day_fg("sat", True) == SAT`、`day_fg("holiday", False) == OTHER_SUN`、`day_fg("weekday", True) == INK`、`pick_font_family(["Arial","Meiryo UI"]) == "Meiryo UI"`、`pick_font_family([]) is None`
- [ ] **Step 2: 失敗を確認** — `TEST` → ImportError
- [ ] **Step 3: 実装**（`theme.fonts` は `tkinter.font.families(root)` を `pick_font_family` に渡す。テストしない）
- [ ] **Step 4: 通過を確認** — `TEST` → OK
- [ ] **Step 5: コミット** — `git commit -m "feat: 表示用文字列とテーマ"`

### Task 4: カレンダー画面と予定パネル（データはダミー）

**Files:**
- Create: `src/desktop_calendar/ui/calendar_view.py`, `src/desktop_calendar/ui/day_panel.py`, `src/desktop_calendar/ui/preview.py`, `tests/ui_support.py`, `tests/test_ui_views.py`

**Interfaces:**
- Consumes: Task 1 `month_grid`, `day_tone`, `can_shift`, Task 3 `theme`, `formatting`
- Produces:
  - `class CalendarView(tk.Frame)`:
    - `__init__(master, *, on_shift: Callable[[int], None], on_today: Callable[[], None], on_select: Callable[[date], None], on_activate: Callable[[date], None])`
    - `show(year: int, month: int, *, selected: date, today: date, marked: set[date], holidays: dict[date, str]) -> None` — ◀▶ は `can_shift` が False なら無効。今日の丸は表示月に含まれる今日だけ
    - `cell_center(d: date) -> tuple[int, int] | None`（テスト用・クリック位置算出）
    - 属性 `canvas: tk.Canvas`
  - `class DayPanel(tk.Frame)`:
    - `__init__(master, *, on_add: Callable[[], None], on_edit: Callable[[int], None], on_delete: Callable[[int], None])`
    - `show(d: date, holiday: str, rows: list[tuple[int, str | None, str]]) -> None` — (id, start_time, title)、holiday は `""` で祝日なし
    - `heading_text() -> str`, `row_ids() -> list[int]`, `selected_id() -> int | None`
  - `tests/ui_support.py`: `make_root() -> tk.Tk`（tkinter 不在・ディスプレイ不在なら `unittest.SkipTest`）
  - `ui/preview.py`: `python -m desktop_calendar.ui.preview` でダミー予定（設計書モックの 12/3, 7, 10, 15, 18, 22, 28）付きの窓を表示（DBなし）

- [ ] **Step 0: tkinter を開発環境に用意** — Run: `apt-get install -y python3-tk` → `xvfb-run -a python3.12 -c "import tkinter;tkinter.Tk().destroy()"` が成功
- [ ] **Step 1: テストを書く**

```python
def test_calendar_click_selects_date(self):
    picked = []
    v = CalendarView(self.root, on_shift=lambda d: None, on_today=lambda: None,
                     on_select=picked.append, on_activate=lambda d: None)
    v.pack(fill="both", expand=True); self.root.geometry("260x300")
    v.show(2026, 12, selected=date(2026,12,7), today=date(2026,12,7), marked={date(2026,12,7)}, holidays={})
    self.root.update()
    x, y = v.cell_center(date(2026, 12, 18))
    v.canvas.event_generate("<Button-1>", x=x, y=y); self.root.update()
    self.assertEqual(picked, [date(2026, 12, 18)])
def test_other_month_cell_is_clickable(self):   # 11/29 をクリック → on_select(date(2026,11,29))
def test_nav_disabled_at_range_edge(self):      # show(2100, 12, ...) で ▶ が disabled、show(2000, 1, ...) で ◀ が disabled
def test_today_in_other_month_not_highlighted(self):  # show(2026,12, today=date(2027,1,1)) → 1/1 欄に丸が描かれない（canvas のタグ "today" が無い）
def test_double_click_activates(self):          # <Double-1> → on_activate
def test_cells_follow_resize(self):             # 260x300 → 400x500 で cell_center(12/31) の x,y が大きくなる
def test_panel_heading_and_rows(self):
    p = DayPanel(self.root, on_add=..., on_edit=edited.append, on_delete=deleted.append)
    p.show(date(2027,1,1), "元日", [(5, None, "初詣"), (3, "09:00", "年始挨拶")])
    self.assertEqual(p.heading_text(), "1月1日（金）元日"); self.assertEqual(p.row_ids(), [5, 3])
def test_panel_empty_shows_placeholder(self):   # rows=[] → "予定はありません" を表示、row_ids()==[]
def test_panel_keys(self):                      # 行を選択して <Return> → on_edit(id)、<Delete> → on_delete(id)
```

- [ ] **Step 2: 失敗を確認** — `TEST` → ImportError
- [ ] **Step 3: 実装** — CalendarView は上部ヘッダー（◀ / 月見出し / ▶ / 今日、ttk.Button）＋ Canvas。Canvas は `<Configure>` で再描画し、セル寸法は幅/7・(高さ−曜日行)/6。今日は円（直径 = min(セル幅,セル高)×0.8、上限 24px）、選択はセル背景矩形、予定の点は数字の下。DayPanel は見出し Label ＋「＋ 追加」ボタン ＋ `ttk.Treeview(show="", columns=("time","title"))`、空のときは Treeview の代わりに「（予定はありません）」Label。右クリックで「編集」「削除」メニュー
- [ ] **Step 4: 通過を確認** — `TEST` → OK
- [ ] **Step 5: 画面を撮影して確認** — Run: `PYTHONPATH=src xvfb-run -a -s "-screen 0 600x600x24" sh -c 'python3.12 -m desktop_calendar.ui.preview & sleep 2; import -window root /tmp/claude-0/s/470860368978/scratchpad/preview.png; kill %1'` → 画像を開き、日曜・祝日赤／土曜青／今日オレンジ丸／前後月薄色／予定の点／パネル見出しを目視確認
- [ ] **Step 6: コミット** — `git commit -m "feat: 案Bのカレンダー画面と予定パネル"`

> **CHECKPOINT（工程4完了）:** 撮影画像を全体像アーティファクトに追加してユーザーに見せ、見た目の了承を得てからフェーズ2へ進む。`requirements.md` 進捗表の工程4を「完了」に更新。

---

## フェーズ2（工程5: データベース）

### Task 5: 保存先・入力検証・リポジトリ

**Files:**
- Create: `src/desktop_calendar/win/__init__.py`, `src/desktop_calendar/win/paths.py`, `src/desktop_calendar/core/validation.py`, `src/desktop_calendar/core/database.py`, `src/desktop_calendar/core/repository.py`, `tests/test_paths.py`, `tests/test_validation.py`, `tests/test_repository.py`

**Interfaces:**
- Produces:
  - `paths.AppPaths`（frozen dataclass）: `root, db, settings, backup_dir, log_dir: Path`
  - `paths.app_paths(create: bool = True) -> AppPaths` — `calendar.db`, `settings.json`, `backup/`, `logs/`
  - `paths.resource_path(name: str) -> Path` — PyInstaller 実行時は `sys._MEIPASS` 基準、通常はリポジトリの `assets/`
  - `validation.ValidationError(ValueError)` 属性 `field: str`（`"title" | "date" | "time" | "memo"`）、`message: str`
  - `validation.TITLE_MAX = 100`, `MEMO_MAX = 1000`
  - `validation.parse_date(text: str) -> date` — `YYYY-MM-DD` / `YYYY/M/D` / `YYYY-M-D`
  - `validation.parse_time(text: str) -> str | None` — 空→None、`H:MM`/`HH:MM` → `HH:MM`
  - `validation.validate_event(title: str, event_date: str | date, start_time: str | None, memo: str) -> tuple[str, date, str | None, str]`
  - `database.SCHEMA_VERSION = 1`, `class DatabaseError(Exception)`
  - `database.connect(db_path: Path) -> sqlite3.Connection` — 作成・`PRAGMA quick_check`・スキーマ適用。壊れていれば `DatabaseError`。`user_version > SCHEMA_VERSION` も `DatabaseError`（新しい版のデータ）
  - `database.quarantine(db_path: Path, now: datetime) -> Path` — `calendar.db.broken_YYYYMMDD_HHMMSS` に改名
  - `repository.Event`（frozen dataclass）: `id: int, title: str, event_date: date, start_time: str | None, memo: str, created_at: str, updated_at: str`
  - `class EventRepository(conn)`: `add(title, event_date, start_time=None, memo="") -> int` / `update(event_id, title, event_date, start_time, memo) -> None`（無ければ `KeyError`）/ `delete(event_id) -> None` / `get(event_id) -> Event | None` / `list_by_date(d: date) -> list[Event]` / `dates_with_events(start: date, end: date) -> set[date]`。add/update は `validate_event` を通す

- [ ] **Step 1: テストを書く**
  - paths: `DESKTOP_CALENDAR_HOME` を一時フォルダにすると `app_paths().db == tmp/"calendar.db"` で、`backup/` と `logs/` が作られる
  - validation（エラーメッセージはこの文言で固定）:
    - `validate_event("  ", ...)` → field `"title"`, `"予定名を入力してください"`
    - 101文字 → `"予定名は100文字以内にしてください"`
    - `parse_date("2026/12/7") == date(2026,12,7)`、`"2026-02-30"` → `"存在しない日付です"`、`"12/7"` → `"日付は 2026-12-07 の形式で入力してください"`
    - `parse_time("9:00") == "09:00"`、`parse_time("") is None`、`"23:59"` OK、`"24:00"`, `"9:5"`, `"9時"` → `"時刻は 9:00 や 18:30 の形式で入力してください"`
    - メモ1001文字 → `"メモは1000文字以内にしてください"`
  - repository（`:memory:` ではなく一時ファイルで）:
    - 追加→`get` で同じ値。`list_by_date` の順 = 時刻なし→時刻順→id 順（`[(None,"B"),("09:00","C"),("09:00","D"),("14:00","A")]` の登録順を混ぜて確認）
    - 更新で日付を変えると元の日の一覧から消え新しい日に出る、`updated_at` が変わる
    - 削除、存在しない id の update → `KeyError`
    - `dates_with_events(date(2026,11,29), date(2027,1,9))` が範囲内の日付だけ返す
    - 永続化: 子プロセス（`subprocess.run([sys.executable, "-c", ...])`）で追加 → 親で再 `connect` して読める
    - `connect` に 0 バイトのファイル → 正常に初期化される。ランダムな 4KB のバイト列のファイル → `DatabaseError`
    - `test_newer_schema_is_rejected`: `user_version=99` のDB → `DatabaseError`
- [ ] **Step 2: 失敗を確認** — `TEST` → ImportError
- [ ] **Step 3: 実装** — スキーマは設計書 §7.2 のまま。`created_at/updated_at` は `datetime.now().isoformat(timespec="seconds")`。接続は `sqlite3.connect(path)`、書き込みごとに commit
- [ ] **Step 4: 通過を確認** — `TEST` → OK
- [ ] **Step 5: コミット** — `git commit -m "feat: 保存先・入力検証・予定リポジトリ"`

### Task 6: バックアップ・復元・破損時の復旧

**Files:**
- Create: `src/desktop_calendar/core/backup.py`, `src/desktop_calendar/core/recovery.py`, `tests/test_backup.py`, `tests/test_recovery.py`

**Interfaces:**
- Consumes: Task 5 `database.connect`, `database.quarantine`, `DatabaseError`, `AppPaths`
- Produces:
  - `backup.BACKUP_KEEP = 7`
  - `backup.BackupInfo`（frozen）: `path: Path, created: datetime`
  - `backup.create_backup(conn, backup_dir: Path, now: datetime) -> Path` — `calendar_YYYYMMDD_HHMMSS.db`、`conn.backup()` を使用、作成後 `rotate`
  - `backup.list_backups(backup_dir) -> list[BackupInfo]` — 新しい順、`calendar_*.db` のみ
  - `backup.rotate(backup_dir, keep: int = BACKUP_KEEP) -> list[Path]`（削除したもの）
  - `backup.daily_backup(conn, backup_dir, now) -> Path | None` — 当日分が無いときだけ作成
  - `backup.restore_backup(backup: Path, db_path: Path, backup_dir: Path, now: datetime) -> Path | None` — 呼び出し側が接続を閉じてから呼ぶ。先にバックアップを `quick_check`（失敗→`DatabaseError`、現DBは無変更）、次に現DBを `before_restore_YYYYMMDD_HHMMSS.db` へコピー（そのパスを返す。現DBが無ければ None）、最後に置き換え
  - `recovery.open_with_recovery(paths: AppPaths, *, ask_restore: Callable[[BackupInfo], bool], inform: Callable[[str], None], now: Callable[[], datetime] = datetime.now) -> sqlite3.Connection` — 設計書 §7.6 の手順

- [ ] **Step 1: テストを書く**
  - 8回 `create_backup`（now を1日ずつずらす）→ `list_backups` は7件、最古が消えている。`before_restore_*.db` は数えず消さない
  - `daily_backup` を同じ日に2回 → 2回目は None
  - 復元: 予定A を入れてバックアップ → 予定B を追加 → 接続を閉じて復元 → A のみ。`before_restore_*` には A と B
  - `test_restore_rejects_corrupt_backup`: 中身がゴミのバックアップ → `DatabaseError`、現DBのバイト列が変わらない
  - recovery: 壊れたDB＋正常なバックアップ、`ask_restore` が True → 予定が戻る、`calendar.db.broken_*` が残る
  - recovery: 壊れたDB＋`ask_restore` False → 空DB、`broken_*` が残る
  - recovery: 壊れたDB＋バックアップなし → `inform` が1回呼ばれ空DB
  - recovery: 正常DB → `ask_restore`・`inform` とも呼ばれない
- [ ] **Step 2: 失敗を確認** — `TEST` → ImportError
- [ ] **Step 3: 実装** — `inform` の文言: `"予定データを読み込めませんでした。元のファイルは {name} として保存しました。バックアップが無いため、空の状態で起動します。"`。`ask_restore` に渡す側の文言は Task 11 で決める
- [ ] **Step 4: 通過を確認** — `TEST` → OK
- [ ] **Step 5: コミット** — `git commit -m "feat: バックアップ・復元・破損時の復旧"`

### Task 7: 設定と窓位置の補正

**Files:**
- Create: `src/desktop_calendar/core/settings.py`, `src/desktop_calendar/core/geometry.py`, `tests/test_settings.py`, `tests/test_geometry.py`

**Interfaces:**
- Produces:
  - `settings.Settings`（dataclass）: `x: int | None = None, y: int | None = None, width: int = 260, height: int = 430, topmost: bool = False, visible: bool = True`
  - `settings.MIN_WIDTH = 220`, `MIN_HEIGHT = 360`
  - `settings.load_settings(path: Path) -> Settings` — 無い・壊れた・型違いは既定値（項目単位で採用できるものは採用）、小さすぎるサイズは最小に
  - `settings.save_settings(path: Path, s: Settings) -> None` — 一時ファイル → `os.replace`、`{"version": 1, ...}`
  - `geometry.Rect`（frozen）: `left, top, right, bottom: int`
  - `geometry.place_window(x: int | None, y: int | None, w: int, h: int, monitors: list[Rect], work_area: Rect) -> tuple[int, int, int, int]`

- [ ] **Step 1: テストを書く**
  - 保存→読込で一致、壊れた JSON → 既定値、`{"width": "abc", "topmost": true}` → width 既定・topmost True、`width: 100` → 220
  - `test_offscreen_position_is_reset`: monitors=[Rect(0,0,1920,1080)], work=Rect(0,0,1920,1040), (x,y)=(2500,100), 260×430 → `(1920-260-16, 16, 260, 430)`
  - x,y が None → 同じ既定位置。タイトルバー帯（上端から30px）が一部でもモニター内にあれば位置はそのまま
  - 作業領域より大きい窓は作業領域サイズに縮める（最小サイズは下回らない）
- [ ] **Step 2: 失敗を確認** — `TEST`
- [ ] **Step 3: 実装**
- [ ] **Step 4: 通過を確認** — `TEST` → OK
- [ ] **Step 5: コミット** — `git commit -m "feat: 設定保存と窓位置の補正"`

> **CHECKPOINT（工程5完了）:** `requirements.md` の §7 を「決定」に更新し、進捗表の工程5を完了に。ユーザーへ短く報告して先へ進む（ユーザー判断が必要な事項が無ければ待たない）。

---

## フェーズ3（工程6: 機能の実装）

### Task 8: 予定の登録・編集画面

**Files:**
- Create: `src/desktop_calendar/ui/event_dialog.py`, `tests/test_event_dialog.py`

**Interfaces:**
- Consumes: Task 5 `validate_event`, `ValidationError`
- Produces:
  - `@dataclass(frozen=True) class DialogResult: action: str  # "save" | "delete"; title: str; event_date: date; start_time: str | None; memo: str`
  - `class EventDialog(tk.Toplevel)`: `__init__(master, *, title: str = "", event_date: date, start_time: str | None = None, memo: str = "", editing: bool = False)`; `save() -> bool`; `cancel() -> None`; `request_delete() -> None`; 属性 `result: DialogResult | None`; `error_text(field: str) -> str`; 入力部品 `title_entry, date_entry, time_entry, memo_text`
  - `ask_event(master, **kwargs) -> DialogResult | None` — モーダル（`grab_set` + `wait_window`）
  - 窓タイトル: 新規 `"予定の追加"`、編集 `"予定の編集"`。ボタン `[削除]`（編集時のみ）`[キャンセル]` `[保存]`

- [ ] **Step 1: テストを書く** — 不正な時刻で `save()` → False・`error_text("time")` が Task 5 の文言・`result is None`／正しい値 → True・`result.start_time == "09:00"`（入力 `9:00`）／新規では削除ボタンが無い／`request_delete()` → `result.action == "delete"`／`cancel()` → None／日付欄は `YYYY-MM-DD` で初期化
- [ ] **Step 2: 失敗を確認** — `TEST`
- [ ] **Step 3: 実装** — 各欄の下に赤字エラー Label（`theme.SUN`）。Enter（メモ欄以外）=保存、Esc=キャンセル。親窓の近くに置き、画面外に出たら画面内へ寄せる。削除の確認ダイアログは app 側で出す
- [ ] **Step 4: 通過を確認** — `TEST` → OK
- [ ] **Step 5: コミット** — `git commit -m "feat: 予定の登録・編集画面"`

### Task 9: アプリ本体（画面・DB・窓の振る舞いをつなぐ）

**Files:**
- Create: `src/desktop_calendar/app.py`, `tests/test_app.py`
- Modify: `src/desktop_calendar/ui/preview.py`（`CalendarApp` を一時DBで起動する形に置き換え）

**Interfaces:**
- Consumes: Task 1, 2, 3, 4, 5, 6, 7, 8 の公開関数・クラス
- Produces:
  - `@dataclass class AppServices: paths: AppPaths; autostart: AutostartLike; tray_available: bool = False; monitors: Callable[[], tuple[list[Rect], Rect]] | None = None`
  - `AutostartLike`（Protocol）: `is_enabled() -> bool`, `set_enabled(on: bool) -> None`
  - `class CalendarApp`: `__init__(root: tk.Tk, conn: sqlite3.Connection, settings: Settings, services: AppServices, *, today: Callable[[], date] = date.today, ask_event=ask_event, confirm: Callable[[str], bool] = <messagebox.askyesno>)`
    - 操作: `shift_month(delta: int)`, `go_today()`, `select(d: date)`, `add_event(d: date | None = None)`, `edit_event(event_id: int)`, `delete_event(event_id: int)`, `refresh()`
    - 窓: `show_window()`, `hide_window()`, `toggle_window()`, `on_close()`, `set_topmost(on: bool)`, `save_settings()`, `quit()`
    - 定期処理: `check_date_rollover()`（1分ごと）
    - トレイ連携: `handle_command(cmd: str)` — `"toggle" | "show" | "topmost" | "autostart" | "backup" | "restore" | "quit"`
    - 状態（テスト用に読み取り可）: `year, month, selected, today_date`
  - 削除確認の文言: `"「{title}」を削除しますか？"`

- [ ] **Step 1: テストを書く**（`ask_event` と `confirm` はテスト用の関数を注入）
  - 起動直後: 今日の月を表示、選択＝今日、パネルに今日の予定
  - `add_event()` → 注入した結果で保存され、パネルとマーク集合に反映
  - `edit_event` で日付変更 → 元の日のマークが消え、新しい日に付く
  - `delete_event` → confirm False なら残る、True なら消える。ダイアログの `"delete"` でも confirm を経由
  - `shift_month(-1)` を 2027/1/31 選択中に → 2026/12/31、`shift_month(1)` で 1/31 → 2/28
  - PageUp / PageDown / Home のキーで同じ動き
  - `test_date_rollover_moves_today_only`: today を 12/31 → 1/1 に差し替えて `check_date_rollover()` → `today_date` が 1/1、`year/month/selected` は不変
  - `test_close_without_tray_quits`: `tray_available=False` で `on_close()` → `quit` が呼ばれる（root は destroy 済み）。`tray_available=True` → `root.state() == "withdrawn"`、`settings.visible is False`
  - 設定 `visible=False` かつ `tray_available=True` で起動 → 窓は隠れたまま（`withdrawn`）。`tray_available=False` なら `visible=False` でも表示する
  - `set_topmost(True)` → `root.attributes("-topmost")` が真、設定に保存
  - 窓を動かす（`root.geometry("+50+60")` → update → 600ms 待ち）→ settings ファイルの x,y が 50,60
  - `handle_command("backup")` → `backup_dir` にファイルが1つ増える
- [ ] **Step 2: 失敗を確認** — `TEST`
- [ ] **Step 3: 実装** — `<Configure>` で 500ms デバウンスして保存。`WM_DELETE_WINDOW` → `on_close`。起動時に `geometry.place_window` で位置を決め、`minsize(220, 360)`。`refresh()` は表示月の `grid_range` で `dates_with_events` を、`month_holidays` で祝日を取り直す。`restore` は `list_backups` から選ぶ小窓（ttk.Treeview、日時表示）→ confirm → 接続を閉じて `restore_backup` → 再接続 → refresh
- [ ] **Step 4: 通過を確認** — `TEST` → OK
- [ ] **Step 5: 撮影確認** — Task 4 Step 5 と同じ方法で preview を撮影し、予定の追加後の状態を確認
- [ ] **Step 6: コミット** — `git commit -m "feat: アプリ本体（予定の追加・編集・削除、窓の振る舞い）"`

### Task 10: Windows 固有機能（多重起動・自動起動・DPI・モニター・トレイ）

**Files:**
- Create: `src/desktop_calendar/win/single_instance.py`, `win/autostart.py`, `win/dpi.py`, `win/monitors.py`, `win/tray.py`, `tests/test_win_fallbacks.py`

**Interfaces:**
- Produces:
  - `single_instance`: `MUTEX_NAME = "Local\\DesktopCalendar_SingleInstance"`, `TRAY_CLASS = "DesktopCalendarTrayWnd"`, `WM_APP_SHOW = 0x8001`; `class SingleInstance: acquire() -> bool; release() -> None; notify_existing() -> bool`（Windows 以外: acquire は常に True、notify は False）
  - `autostart`: `RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"`, `VALUE_NAME = "DesktopCalendar"`; `build_command(frozen: bool, executable: str, script: str | None) -> str`; `class Autostart: is_enabled() -> bool; set_enabled(on: bool) -> None; refresh_path_if_enabled() -> None`（Windows 以外: 常に False・何もしない）
  - `dpi.enable_dpi_awareness() -> None`（失敗しても例外を出さない）
  - `monitors.get_monitors(root: tk.Tk) -> tuple[list[Rect], Rect]`（Windows: `EnumDisplayMonitors` と `SystemParametersInfoW(SPI_GETWORKAREA)`。それ以外: `root.winfo_screenwidth/height` の1枚）
  - `tray.TrayIcon`: `__init__(on_command: Callable[[str], None], *, tooltip: str = "カレンダー", icon_path: Path | None = None)`; `start() -> bool`; `stop() -> None`; `set_checks(topmost: bool, autostart: bool) -> None`（Windows 以外: start は False）
  - `tray.CommandPump(root, queue, handler, interval_ms=100)` — tkinter スレッドで queue を取り出し `handler(cmd)` を呼ぶ

- [ ] **Step 1: テストを書く**（Linux で動く部分のみ）
  - `build_command(True, r"C:\Apps\DesktopCalendar.exe", None) == '"C:\\Apps\\DesktopCalendar.exe"'`
  - `build_command(False, r"C:\Py\python.exe", r"C:\src\run.pyw") == '"C:\\Py\\pythonw.exe" "C:\\src\\run.pyw"'`（python.exe → pythonw.exe に置換）
  - Windows 以外で `SingleInstance().acquire() is True`、`TrayIcon(...).start() is False`、`Autostart().is_enabled() is False`、`enable_dpi_awareness()` が例外を出さない
  - `CommandPump`: queue に `"show"` を入れて root.update → handler が `"show"` で呼ばれる
- [ ] **Step 2: 失敗を確認** — `TEST`
- [ ] **Step 3: 実装** — 注意点（レビューで確認する）:
  - ctypes の全 Win32 関数に `argtypes` / `restype` を設定（64bit で HWND・LPARAM・LRESULT が切れないように `wintypes` と `ctypes.c_ssize_t` を使う）
  - `WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)` の参照をインスタンスに保持（GC で落ちないように）
  - トレイは専用スレッドで `RegisterClassW(TRAY_CLASS)` → `CreateWindowExW`（不可視）→ `Shell_NotifyIconW(NIM_ADD)` → `GetMessageW` ループ。コールバック `WM_APP+2`: 左ボタン UP → `"toggle"`、右ボタン UP → メニュー。`WM_APP_SHOW` → `"show"`。`RegisterWindowMessageW("TaskbarCreated")` で再登録
  - メニュー表示前に `SetForegroundWindow`、`TrackPopupMenu(TPM_RETURNCMD)` 後に `PostMessageW(hwnd, WM_NULL)`
  - メニュー項目（順番・文言固定）: 表示する / ― / 常に手前に表示 ✓ / Windows起動時に開く ✓ / ― / バックアップを作成 / バックアップから復元… / ― / 終了
  - `stop()` は `NIM_DELETE` → `PostMessageW(WM_CLOSE)` → スレッド join（2秒）
  - tkinter はトレイスレッドから一切触らない。命令は `queue.Queue` 経由のみ
  - アイコンは `LoadImageW(icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)`、失敗時 `LoadIconW(None, IDI_APPLICATION)`
- [ ] **Step 4: 通過を確認** — `TEST` → OK。加えて `python3.12 -c "import ast,sys;[ast.parse(open(f).read()) for f in sys.argv[1:]]" src/desktop_calendar/win/*.py` で構文確認
- [ ] **Step 5: コミット** — `git commit -m "feat: トレイ・多重起動防止・自動起動・DPI（Windows固有）"`

### Task 11: 起動手順・ログ・例外処理

**Files:**
- Create: `src/desktop_calendar/__main__.py`, `src/desktop_calendar/core/logsetup.py`, `tests/test_main.py`

**Interfaces:**
- Consumes: Task 5〜10 の全部
- Produces:
  - `logsetup.setup_logging(log_dir: Path) -> logging.Logger` — `RotatingFileHandler(app.log, maxBytes=1_000_000, backupCount=3, encoding="utf-8")`
  - `__main__.main(argv: list[str] | None = None) -> int`
  - 起動順: `enable_dpi_awareness` → `app_paths` → `setup_logging` → `SingleInstance.acquire`（失敗→`notify_existing` して 0 を返す）→ `tk.Tk()`（withdraw）→ `open_with_recovery` → `daily_backup`（失敗はログのみ）→ `load_settings` → `Autostart.refresh_path_if_enabled` → `CalendarApp` → `TrayIcon.start` → `mainloop` → finally で設定保存・トレイ停止・接続クローズ・ミューテックス解放
  - 復元確認の文言: `"予定データを読み込めませんでした。\n{日時} のバックアップから復元しますか？\n（元のファイルは保存してあります）"`
  - 想定外の例外: ログに記録し `messagebox.showerror("カレンダー", "エラーが発生しました。詳しくはログを確認してください。\n{log_path}")`

- [ ] **Step 1: テストを書く**
  - `test_second_instance_exits_without_opening_db`: `SingleInstance.acquire` を False に差し替え → `main()` が 0 を返し、`notify_existing` が呼ばれ、`calendar.db` が作られない
  - 正常起動（`DESKTOP_CALENDAR_HOME`=一時フォルダ、`mainloop` を差し替えて即 return）→ `calendar.db`・`settings.json`・`logs/app.log`・当日バックアップができる
  - ログに予定名が出ない: 予定「秘密の予定」を入れて起動・終了 → `app.log` にその文字列が無い
- [ ] **Step 2: 失敗を確認** — `TEST`
- [ ] **Step 3: 実装**
- [ ] **Step 4: 通過を確認** — `TEST` → 全件 OK。`PYTHONPATH=src xvfb-run -a timeout 5 python3.12 -m desktop_calendar; echo $?` が 124（タイムアウト＝起動して常駐）
- [ ] **Step 5: コミット** — `git commit -m "feat: 起動手順・ログ・例外処理"`

> **CHECKPOINT（工程6完了）:** 撮影画像をアーティファクトに反映してユーザーに報告。`requirements.md` 進捗表を更新。

---

## フェーズ4（工程7〜8: テストと実機確認の準備）

### Task 12: 機能別テストの総点検と実機確認手順書

> 2026-12-08 の計画 `2026-12-08-build-and-distribution.md` に置き換え。

**Files:**
- Create: `docs/windows-test-checklist.md`, `README.md`
- Modify: `requirements.md`（進捗表、§11 変更履歴）

- [ ] **Step 1: 全テスト実行** — `TEST` → 全件 OK、skip 0 件（Xvfb 上）
- [ ] **Step 2: requirements.md §9 の各テスト項目と自動テスト名の対応表を `docs/windows-test-checklist.md` の冒頭に書く**（自動で済んだもの／実機が必要なもの）
- [ ] **Step 3: 実機確認手順書を書く** — 項目ごとに「操作」「期待結果」「結果欄（OK/NG/メモ）」: ソースからの起動（`pythonw run.pyw`）、月切替・年またぎ・うるう年（2028/2）・祝日の赤、予定の追加・編集・削除・同日複数、終了→再起動で予定が残る、トレイ格納（×）・左クリック復帰・右クリックメニュー全項目、常に手前、自動起動（ON → Windows 再起動 → 起動している／OFF → 起動しない）、多重起動（2回起動 → 既存の窓が前面）、窓位置サイズ復元、エクスプローラー再起動後のトレイアイコン、`calendar.db` を壊して起動（メモ帳で中身を書き換え）→ 復元の案内、高DPI（拡大率150%）で文字がにじまない
- [ ] **Step 4: README** — 概要・動作環境・起動方法・データ保存場所・別PCへの移行（フォルダごとコピー）・バックアップと復元・祝日判定の保守方法（`core/holiday.py` は all-tools と同期）・開発者向けテスト実行方法
- [ ] **Step 5: コミット** — `git commit -m "docs: 実機確認手順書とREADME"`

> **CHECKPOINT（工程8）:** ユーザーに手順書を渡し、Windows 実機での確認を依頼。結果を requirements.md に記録し、NG は systematic-debugging で直してから工程9へ。

---

## フェーズ5（工程9: EXE化）

### Task 13: アイコンと PyInstaller ビルド

> 2026-12-08 の計画 `2026-12-08-build-and-distribution.md` に置き換え。

**Files:**
- Create: `tools/make_icon.py`, `assets/app.ico`, `build.bat`, `tests/test_icon.py`
- Modify: `README.md`（ビルド手順）

**Interfaces:**
- Produces: `tools/make_icon.py` の `make_ico(path: Path) -> None` — 標準ライブラリ（`struct`）だけで 16×16 と 32×32 の 32bit BMP を含む .ico を書く。図柄: 白地・灰色の枠・上部に赤（`#D6332A`）の帯

- [ ] **Step 1: テストを書く** — 生成した .ico の先頭6バイトが `reserved=0, type=1, count=2`、各エントリの幅が 16 と 32
- [ ] **Step 2: 失敗を確認 → 実装 → 通過を確認** — `TEST`
- [ ] **Step 3: `build.bat`** — `pyinstaller --noconfirm --onefile --windowed --name DesktopCalendar --icon assets\app.ico --add-data "assets\app.ico;assets" --paths src run.pyw`
- [ ] **Step 4: コミット** — `git commit -m "build: アイコンとEXEビルド手順"`

> **CHECKPOINT（工程9）:** ビルドPCで `build.bat` を実行してもらい、Python 未導入PCで手順書の EXE 項目と起動時間（目安3秒以内）を確認。3秒を超える場合のみ onedir 版を提案する。
