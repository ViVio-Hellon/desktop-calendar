# Googleカレンダー予定の取り込み（iCal URL）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 「Googleカレンダーから取得」を押すと、登録した iCal 非公開URLから予定を読み、本ツールに見るだけの予定として表示する。

**Architecture:** DB を v2 に移行して期間のある予定と Google の予定を持てるようにする。`ical/` パッケージ（解析・時差・繰り返し展開・突き合わせ・URL の暗号化保存・取得）は純粋な関数中心で、通信だけ差し替え可能にする。取得と解析は別スレッド、DB への反映は画面側のスレッドで1トランザクション。

**Tech Stack:** Python 3.12 標準ライブラリのみ（`urllib`・`hashlib`・`ctypes`（DPAPI）・`threading`・`queue`）、tkinter、SQLite

**Spec:** `docs/superpowers/specs/2026-12-09-ical-import-design.md`（本体: `docs/superpowers/specs/2026-12-07-desktop-calendar-design.md`）

## Global Constraints

- 実行時に標準ライブラリ以外を import しない。`zoneinfo` は使わない（Windows に時差データが無い）
- 通信は「Googleカレンダーから取得」を押したときだけ。ポートを開かない。`https://` だけ。タイムアウト 30 秒、応答 20MB まで
- 取得・解析の間はローカルを一切変えない。反映は `backup\before_fetch_日時.db`（最新3つ）を作ってから1トランザクション
- origin=local の予定は読み書きしない（突き合わせ・削除の対象外）
- Google の予定は見るだけ（`update` / `delete` は `ReadOnlyEvent`）
- 期間: 今日の1か月前 〜 1年後（`window(today)`）
- URL は DPAPI で暗号化して `google_ical.bin`。画面に出さない。ログに URL・予定名・メモを書かない
- 既存の予定は移行で消さない・変えない。移行前バックアップ `backup\before_migration_v2_日時.db`、作れなければ移行せず既存の「開けない」表示で終了
- 文言は日本語
- `TEST` = `PYTHONPATH=src xvfb-run -a python3.12 -B -m unittest discover -s tests -t .`。全件 OK・警告なし
- コミットは各タスク末尾。メッセージ末尾に自分のハーネスの Co-Authored-By / Claude-Session 行

## Review Focus

1. 今の v1 の DB が「想定外の構造」として隔離されないこと（`connect()` は今 `version != SCHEMA_VERSION` を壊れ扱い）→ Task 1 `test_v1_db_is_migrated_not_quarantined`
2. 時差: `TZID=America/New_York` の予定と `...Z` の予定が、PC の現地時刻（テストでは +09:00 を渡す）の正しい日・時刻に出る。夏時間の切り替えをまたぐ繰り返しも → Task 4・5
3. 繰り返しの1回だけ変更・取り消し・`EXDATE` が二重に出たり残ったりしない → Task 5
4. 壊れた予定が1件あっても残りは取り込まれ、ファイル全体が HTML（URL 間違い・ログイン画面）ならエラーで DB は変わらない → Task 4・6
5. 取得中・小窓の表示中に、トレイの「終了」「バックアップ」「復元」「設定」や予定の追加・編集・削除が割り込まない → Task 7

---

### Task 1: スキーマ版数 2 と移行

**Files:** Modify `src/desktop_calendar/core/database.py`、`core/recovery.py`、`core/backup.py`、`__main__.py`。Create `core/migration.py`。Test `tests/test_migration.py`（＋既存テストの更新）

**Interfaces:**
- Produces:
  - `database.SCHEMA_VERSION = 2`。`connect()` は v1（v1 の列）と v2（v2 の列）を受け付ける。空ファイルは v2 で作る
  - v2 の `events` の列（この順）: `id, title, event_date, start_time, memo, created_at, updated_at, origin, source_key, source_hash, end_date, end_time`
  - 表 `sync_state(key TEXT PRIMARY KEY, value TEXT NOT NULL)`、索引 `idx_events_end ON events(end_date)`、`source_key` は `UNIQUE`
  - `migration.needs_migration(conn) -> bool`、`migration.migrate_to_v2(conn, backup_dir: Path, now: datetime) -> Path`（移行前バックアップのパス）、`class MigrationBackupFailed(DatabaseUnavailable)`
  - `recovery.open_with_recovery` は開いた後（復元後も）必要なら移行する
  - `backup.list_backups` は `before_migration_v2_*` / `before_fetch_*` を復元候補に含めない（`before_restore_*` と同じ扱い）

- [ ] **Step 1: 失敗するテスト**（`tests/test_migration.py`）
  - `test_v1_db_is_migrated_not_quarantined`: v1（3件: 時刻あり・なし・メモ）→ `open_with_recovery` → v2、元の6列が同じ、`origin='local'`、`source_key IS NULL`、`broken_*` が無い
  - `test_backup_made_before_migration`: `before_migration_v2_YYYYMMDD_HHMMSS.db` は v1 で3件
  - `test_backup_failure_leaves_v1_untouched`: `backup_dir` がファイル → `MigrationBackupFailed`、DB のバイト列が同じ
  - `test_migration_failure_rolls_back`: `migration._V2_SQL` を途中で失敗する文に差し替え → v1 のまま
  - `test_new_db_is_v2` / `test_v3_is_unavailable`
  - `test_restore_v1_backup_then_open_migrates`
  - `test_special_backups_not_offered_for_restore`
  - `test_main_shows_unavailable_on_migration_backup_failure`（`test_main` の既存の形で）
- [ ] **Step 2:** `PYTHONPATH=src python3.12 -m unittest tests.test_migration -v` → FAIL
- [ ] **Step 3: 実装**（移行は `ALTER TABLE ... ADD COLUMN` ×5、`CREATE TABLE sync_state`、`CREATE INDEX`、`UNIQUE` は `CREATE UNIQUE INDEX idx_events_source ON events(source_key)` で。新規作成の v2 も同じ索引名にする。`BEGIN`…`COMMIT`、失敗で `ROLLBACK`。バックアップは `conn.backup`）
- [ ] **Step 4:** `TEST` → OK
- [ ] **Step 5:** コミット `feat: スキーマ版数2と既存データを保ったままの移行`

### Task 2: 期間のある予定と Google の予定（リポジトリ）

**Files:** Modify `src/desktop_calendar/core/repository.py`。Test `tests/test_repository.py`

**Interfaces:**
- Consumes: Task 1 の列
- Produces:
  - `Event` に既定値つきで追加: `origin: str = "local"`, `end_date: date | None = None`, `end_time: str | None = None`。`Event.is_google -> bool`
  - `class ReadOnlyEvent(Exception)`。`update` / `delete` は origin=google なら送出（DB は変えない）
  - `list_by_date(d)` は期間で、並びは今までどおり。`dates_with_events(start, end)` は期間の重なりで毎日を返す
  - `@dataclass(frozen=True) class ImportedEvent: source_key: str; source_hash: str; title: str; event_date: date; start_time: str | None; end_date: date | None; end_time: str | None; memo: str`（`core/repository.py` に置く。Task 4〜6 もこれを使う）
  - `google_index() -> dict[str, tuple[int, str, date, date | None]]`: `source_key -> (id, source_hash, event_date, end_date)`
  - `apply_import(adds: list[ImportedEvent], updates: list[tuple[int, ImportedEvent]], delete_ids: list[int]) -> None`: 1トランザクション、origin=google の行だけに作用（`WHERE origin='google'`）。`validate_event` は通さない
  - `delete_all_google() -> int`
  - `get_state(key) -> str | None` / `set_state(key, value)`（`sync_state`）

- [ ] **Step 1: 失敗するテスト**: 複数日が毎日に出る（12/30〜1/2）・`dates_with_events`・混在の並び・`ReadOnlyEvent`・`apply_import` の原子性（2件目が `source_key` 重複 → 1件目も入らない）・更新と削除・`apply_import` の delete_ids に local の id を混ぜても消えない・`delete_all_google` が local を残す
- [ ] **Step 2〜4:** 失敗 → 実装 → `TEST`
- [ ] **Step 5:** コミット `feat: 期間のある予定と Google の予定（見るだけ）をリポジトリで扱う`

### Task 3: 一覧の「G」・期間の表示・読み取り専用の詳細

**Files:** Modify `ui/day_panel.py`、`app.py`、`core/formatting.py`。Create `ui/event_detail.py`。Test `tests/test_day_panel.py`、`tests/test_app.py`、`tests/test_formatting.py`、`tests/test_event_detail.py`

**Interfaces:**
- Consumes: Task 2 の `Event`・`ReadOnlyEvent`
- Produces:
  - `formatting.time_label(ev: Event, d: date) -> str`: 時刻なし `"終日"`、時刻あり開始時刻、複数日の2日目以降の時刻あり `"〜"`
  - `DayPanel.show(d, holiday, rows)` の rows を `list[tuple[int, str, str, bool]]`（id・時刻欄・予定名・Google か）。Google の行は予定名の前に薄い灰色の `G`（theme の既存の灰色）
  - `DayPanel(..., on_detail: Callable[[int], None])`: Google の行のダブルクリック・Enter は `on_detail`、右クリックは「詳細」だけ、Delete は何もしない
  - `event_detail.show_detail(master, ev: Event) -> None`: モーダル、予定名・日付（複数日は `2026/12/30（水）〜 2027/01/02（土）`）・時刻と終了・メモ（編集不可の Text）・「この予定は Google カレンダーで編集してください」・[閉じる]、位置は `monitors.dialog_origin`
- [ ] **Step 1: 失敗するテスト**: `test_time_label`（4通り）・`test_google_row_has_g_mark_and_detail_only_menu`・`test_delete_key_on_google_row_does_nothing`・`test_double_click_google_row_opens_detail`・`test_detail_shows_fields_and_notice`・`test_local_rows_unchanged`（既存の編集・削除の動きがそのまま）
- [ ] **Step 2〜4**
- [ ] **Step 5:** コミット `feat: Google の予定の「G」・期間の表示・読み取り専用の詳細`

### Task 4: iCalendar の解析と時差

**Files:** Create `src/desktop_calendar/ical/__init__.py`、`ical/parser.py`、`ical/tz.py`。Test `tests/test_ical_parser.py`、`tests/test_ical_tz.py`

**Interfaces:**
- Produces:
  - `parser.parse(text: str) -> Calendar`。`BEGIN:VCALENDAR` が無ければ `NotICalendar`
  - `@dataclass Calendar: events: list[VEvent]; timezones: dict[str, tz.VTimezone]; skipped: int`（壊れた VEVENT の件数）
  - `@dataclass VEvent: uid: str; summary: str; description: str; start: Moment; end: Moment | None; duration: timedelta | None; rrule: str | None; exdates: list[Moment]; recurrence_id: Moment | None; cancelled: bool`
  - `@dataclass(frozen=True) Moment: value: date | datetime; tzid: str | None; is_utc: bool`（`date` なら終日）
  - 行の折り返しを戻す（CRLF/LF、先頭の空白・タブ）。パラメータ（`;TZID=…`・`;VALUE=DATE`）を読む。値のエスケープ（`\n` `\N` `\,` `\;` `\\`）を戻す。`EXDATE` は複数値（カンマ区切り）と複数行
  - `tz.VTimezone.utcoffset(local: datetime) -> timedelta`（`STANDARD`/`DAYLIGHT` の `DTSTART`・`TZOFFSETTO`・`RRULE`（`FREQ=YEARLY;BYMONTH=…;BYDAY=…`）から、その時点で有効なもの）
  - `tz.to_local(m: Moment, zones: dict[str, VTimezone], local_tz: tzinfo) -> datetime | date`: 終日は `date` のまま。UTC・TZID・時差なし（PC の現地）を `local_tz` の時刻に直す。未知の TZID は `Asia/Tokyo` → +09:00、それ以外 → `local_tz`
- [ ] **Step 1: 失敗するテスト**（サンプルの .ics は `tests/data/ical/*.ics` に置く。Google の実際の形: `PRODID:-//Google Inc//Google Calendar 70.9054//EN`、`VTIMEZONE` 付き）
  - 終日1日・終日3日・時刻あり・UTC（`T170000Z` → +09:00 で翌日 02:00）・`TZID=America/New_York`（1月と7月で -5/-4 時間）・折り返し行・エスケープ・`EXDATE` 複数・`STATUS:CANCELLED`・`DESCRIPTION` 無し・`SUMMARY` 空・壊れた VEVENT（`DTSTART` 無し）は `skipped=1` で残りは読む・HTML を渡すと `NotICalendar`
- [ ] **Step 2〜4**
- [ ] **Step 5:** コミット `feat: iCalendar の解析と時差`

### Task 5: 繰り返しの展開とローカルの形への変換

**Files:** Create `ical/rrule.py`、`ical/expand.py`。Test `tests/test_ical_rrule.py`、`tests/test_ical_expand.py`

**Interfaces:**
- Consumes: Task 4 の `Calendar`・`VEvent`・`Moment`・`to_local`、Task 2 の `ImportedEvent`
- Produces:
  - `rrule.occurrences(rule: str, dtstart: date | datetime, until_limit: date) -> Iterator[date | datetime]`（壁時計の時刻で展開。`dtstart` 自身を含む）。対応: `FREQ=DAILY/WEEKLY/MONTHLY/YEARLY`、`INTERVAL`、`COUNT`、`UNTIL`（DATE または UTC の DATE-TIME）、`BYDAY`（序数つき、MONTHLY/YEARLY で）、`BYMONTHDAY`（負も）、`BYMONTH`、`WKST`。それ以外のキーがあれば `Unsupported`
  - `expand.to_imported(cal: Calendar, window: tuple[date, date], local_tz: tzinfo) -> ExpandResult`
  - `@dataclass ExpandResult: events: list[ImportedEvent]; unsupported: int; skipped: int`
  - 決まり: 期間に重なる回だけ。`EXDATE` を除く。`RECURRENCE-ID` の VEVENT でその回を置き換え（取り消しなら除く）。`Unsupported` の予定は最初の1回だけ・`unsupported += 1`。`source_key = f"{uid}|{key}"`（`key` は終日 `YYYYMMDD`、時刻あり UTC `YYYYMMDDTHHMMSSZ`、元の回の開始で）。`source_hash` は `title・event_date・start_time・end_date・end_time・memo` を `\x1f` でつないだ SHA-256。終日の終了は1日戻す。1日の予定は `end_date=None`。予定名が空なら `"（タイトルなし）"`。時刻は `"HH:MM"`
  - `window(today: date) -> tuple[date, date]`: 1か月前（月末は丸める）〜 1年後
- [ ] **Step 1: 失敗するテスト**
  - rrule: 毎日 `COUNT=5`・毎週 `BYDAY=MO,WE,FR;INTERVAL=2`・毎月 `BYMONTHDAY=31`（31日の無い月は無し）・毎月 `BYDAY=2MO`・毎月 `BYDAY=-1FR`・`BYMONTHDAY=-1`・毎年 2/29・`UNTIL` が UTC・`BYSETPOS` は `Unsupported`
  - expand: 毎週の予定の1回だけ時間変更（その回だけ新しい時刻、二重にならない）・1回だけ取り消し・`EXDATE`・期間外の回は出ない・夏時間をまたぐ `TZID=America/New_York` 毎週 9:00 が +09:00 で 23:00 → 22:00 に変わる・`window(date(2026,3,31)) == (date(2026,2,28), date(2027,3,31))`・同じ入力から同じ `source_key`/`source_hash`
- [ ] **Step 2〜4**
- [ ] **Step 5:** コミット `feat: 繰り返しの展開と取り込み用の形への変換`

### Task 6: URL の保存・取得・突き合わせ

**Files:** Create `ical/url_store.py`、`ical/fetch.py`、`ical/planner.py`。Modify `win/paths.py`（`AppPaths.google_ical`）、`core/backup.py`（`create_fetch_backup`）。Test `tests/test_ical_url_store.py`、`tests/test_ical_fetch.py`、`tests/test_ical_planner.py`

**Interfaces:**
- Consumes: Task 2 の `google_index`・`ImportedEvent`、Task 5 の結果
- Produces:
  - `url_store.save_url(path, url: str)`（`https://` 以外は `ValueError`）/ `load_url(path) -> str | None` / `delete_url(path)`。Windows は `crypt32.CryptProtectData`/`CryptUnprotectData`（ctypes、argtypes/restype、`LocalFree`、`CRYPTPROTECT_UI_FORBIDDEN`）。Windows 以外はテスト用の `b"TEST:" + data`。復号できなければ `UrlUnavailable`。一時ファイル → `os.replace`
  - `fetch.fetch_text(url, *, opener=None, timeout=30, limit=20*1024*1024) -> str`: `urllib.request` の GET（プロキシは既定）。HTTP エラー → `FetchError(kind="http", status=…)`、接続失敗・タイムアウト → `FetchError(kind="network")`、大きすぎ → `FetchError(kind="too_large")`。UTF-8 で読み、BOM を外す
  - `planner.plan(index, incoming: list[ImportedEvent], window) -> ImportPlan`、`@dataclass ImportPlan: adds; updates: list[tuple[int, ImportedEvent]]; delete_ids: list[int]`。削除は index のうち期間に重なり（`coalesce(end_date, event_date) >= window[0]` かつ `event_date <= window[1]`）incoming に無いもの。同じ `source_key` が2回来たら最初だけ
  - `backup.create_fetch_backup(conn, backup_dir, now) -> Path`（`before_fetch_*`、新しい3つを残す）
- [ ] **Step 1: 失敗するテスト**: 保存→読み込み・`http://` は拒否・削除・壊れたファイル → `UrlUnavailable`・Windows ではファイルに URL の平文が無い（他は skip）／偽の opener で 200・404・接続失敗・タイムアウト・21MB／planner: 初回は全部追加・2回目は変化なし・ハッシュ違いは更新・無くなったら削除・期間前に終わったものは消さない・重複キー／`before_fetch` 3つ残し
- [ ] **Step 2〜4**
- [ ] **Step 5:** コミット `feat: iCal URL の暗号化保存・取得・突き合わせ`

### Task 7: 取得ボタン・設定画面・取得中の制限

**Files:** Create `ical/service.py`、`ui/ical_dialogs.py`。Modify `app.py`、`__main__.py`、`win/tray.py`（メニュー「Googleカレンダーの設定…」を「バックアップから復元…」の後・区切り線の前に）。Test `tests/test_ical_service.py`、`tests/test_ical_dialogs.py`、`tests/test_app.py`、`tests/test_main.py`、`tests/test_win_fallbacks.py`

**Interfaces:**
- Consumes: Task 2・5・6
- Produces:
  - `service.IcalService(paths, *, fetch=fetch_text, local_tz=None, today=date.today, now=datetime.now)`:
    - `prepare(index) -> Prepared`（別スレッド用。URL 読み込み → 取得 → 解析 → 展開 → `plan`。ローカルは読まない: `index` は呼び出し側が画面側のスレッドで `google_index()` を取って渡す）。`Prepared(plan, unsupported, skipped)`
    - `apply(repo, conn, prepared) -> tuple[int, int, int]`（画面側。`create_fetch_backup` → `apply_import` → `set_state('last_fetch', …)`・`set_state('last_result', 'ok')`）
    - 例外: `NotConfigured`、`UrlUnavailable`、`FetchError`、`NotICalendar`
  - `ical_dialogs.edit_url(master, registered: bool) -> UrlEdit | None`（`UrlEdit(action: "save"|"delete", url: str | None, delete_events: bool)`。入力欄は `show="●"`、登録済みなら「登録済み」の表示、説明文「Googleカレンダーの［設定と共有］→［iCal 形式の非公開アドレス］を貼り付けてください」）、`show_result(master, text)`
  - `CalendarApp`: 窓の一番下に「Googleカレンダーから取得」と「最終取得 MM/DD HH:MM」/「未取得」。押すと `start_fetch()`（取得中フラグ・ボタン「取得中…」無効 → スレッドで `prepare` → キューで受け取り → `apply` → `refresh` → 結果）。トレイの `ical_settings` コマンドで `edit_url`
  - 結果の文言: `"追加 {a} 件 / 変更 {u} 件 / 削除 {d} 件"`、未対応があれば改行して `"未対応の繰り返し {n} 件（最初の1回だけ表示）"`、読めなかった予定があれば `"読み取れなかった予定 {n} 件"`
  - エラーの文言: 未登録 → 設定画面、`UrlUnavailable` → 「URLを登録し直してください」→ 設定画面、`FetchError(network)` → 「Googleカレンダーに接続できませんでした。インターネットとプロキシの設定を確かめてください。」、`FetchError(http, 404/403)` → 「URLが正しくないか、無効になっています。Googleカレンダーで非公開アドレスを確かめてください。」、その他の http → 「Googleカレンダーから取得できませんでした（エラー {status}）。」、`NotICalendar` → 「予定の形式ではありませんでした。URLを確かめてください。」、`too_large` → 「予定のデータが大きすぎます。」。どれも「予定は変更していません。」を添える
  - 取得中: 追加・編集・削除・トレイの「バックアップを作成」「バックアップから復元…」「Googleカレンダーの設定…」は「取得中です」と出して何もしない。「終了」は取得が終わってから終了。取得中に終了が来たら反映はせずに終了してよい（反映前ならローカルは無変更）
- [ ] **Step 1: 失敗するテスト**
  - service: 初回取得で追加 → 同じ内容で2回目は 0/0/0 → 1件変えて更新 1 → 1件消して削除 1／取得エラー・`NotICalendar` で DB のバイト列が同じ／`apply_import` 失敗で予定が変わらない／`last_fetch` は成功時だけ／ログに URL・予定名が無い（`assertLogs` の全文で）
  - app: ボタンを押すまで `fetch` が呼ばれない（起動・月移動・予定追加）／取得中は2回目を押しても始まらない／取得中の追加・編集・削除・トレイの操作が止まる／取得中の「終了」は終わってから／未登録で押すと設定画面／URL の削除で「取り込んだ予定も消す」なら Google の予定だけ消える
  - dialogs: 入力欄が `●` で隠れる・登録済みでも URL を表示しない・`http://` で保存するとエラー表示
  - tray: メニューの並びに「Googleカレンダーの設定…」
- [ ] **Step 2〜4**
- [ ] **Step 5:** コミット `feat: Googleカレンダーから取得（ボタン・設定・取得中の制限）`

### Task 8: 手順と記録

**Files:** Modify `README.md`（「Googleカレンダーの取り込み」）、`docs/windows-test-checklist.md`（「3. Googleカレンダーの取り込み」）、`requirements.md`（§0・§11・§12 を iCal 方式に）、`packaging/README.txt`（使い方1段落）、`docs/superpowers/specs/2026-12-08-google-sync-design.md` と `plans/2026-12-08-google-import.md` の先頭に「取りやめ（2026-12-09 iCal 方式へ変更）」

- [ ] **Step 1: README**: 非公開アドレスの取り方（Googleカレンダーをブラウザで開く → 右上の歯車 →［設定］→ 左の自分のカレンダー →［カレンダーの統合］→［iCal 形式の非公開アドレス］をコピー → 本ツールのトレイ →「Googleカレンダーの設定…」に貼る）、URL を他人に見せない（知っている人は予定を見られる。漏れたら Google 側で「リセット」）、パスは `C:\Users\（ユーザー名）\AppData\Local\DesktopCalendar` の形で書く
- [ ] **Step 2: 手順書**: 移行後も既存の予定が表示・編集できる → URL 登録 → 取得 → 終日・複数日・繰り返し・1回だけ変更した繰り返しの表示 → 再取得で増えない → Google で変更・削除 → 再取得で反映 → LAN を抜いて取得 → エラー・予定は残る → URL の変更・削除 → ボタンを押さない限り通信しない
- [ ] **Step 3: requirements.md 更新**
- [ ] **Step 4:** `TEST` → OK
- [ ] **Step 5:** コミット `docs: Googleカレンダーの取り込みの手順と記録`

**チェックポイント:** ユーザーの PC で手順書「3」を確認してもらう。
