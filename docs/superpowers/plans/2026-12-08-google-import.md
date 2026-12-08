# Google カレンダー読み込み（G1・G2）Implementation Plan

> **取りやめ（2026-12-09）:** ユーザーの指示で iCal 非公開URLの読み取り専用方式に変更。後継は `docs/superpowers/specs/2026-12-09-ical-import-design.md` と `docs/superpowers/plans/2026-12-09-ical-import.md`。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 「Googleカレンダーと同期」を押すと、Google の予定（終日・複数日・繰り返しを含む）を読み込んで、本ツールに「見るだけの予定」として表示する（設計書 §12 の G1・G2）。本ツール → Google の送信（G3）はこの計画に含めない。

**Architecture:** G1 で DB をスキーマ版数 2 に移行し、期間のある予定・Google の予定を表示できるようにする（通信なし）。G2 で `google/` パッケージ（暗号化保存・OAuth・API・変換・突き合わせ・流れ）と同期の小窓を足す。通信と突き合わせは別スレッドで行い、ローカルへの書き込みは画面側のスレッドで1つのトランザクションにまとめる。

**Tech Stack:** Python 3.12 標準ライブラリのみ（`urllib`・`http.server`・`hashlib`・`secrets`・`html.parser`・`ctypes`（DPAPI）・`threading`・`queue`・`webbrowser`）、tkinter、SQLite

**Spec:** `docs/superpowers/specs/2026-12-08-google-sync-design.md`（本体: `docs/superpowers/specs/2026-12-07-desktop-calendar-design.md`、要件の正本: `requirements.md` §12）

## Global Constraints

- 実行時に標準ライブラリ以外を import しない
- Google に接続するのは「Googleカレンダーと同期」を押したときだけ。起動時・定期・バックグラウンドの通信はしない
- 認証の待ち受けは `127.0.0.1` のみ、空き番号の一時ポート、1回受け取る・3分・キャンセルのどれかで閉じる
- 権限: `https://www.googleapis.com/auth/calendar.events openid email`。PKCE（S256）＋ `state` 確認
- カレンダーは `primary`。期間は今日の1か月前 〜 1年後
- Google で作った予定は本ツールでは見るだけ（編集・削除不可）。この計画では Google へ何も書き込まない（`events.list` / トークン窓口だけ）
- 読み込みと確認の間はローカルを一切変えない。反映は `backup\before_sync_日時.db` を作ってから1トランザクション（最新3つを残す）
- クライアント情報をリポジトリ・EXE に入れない。シークレットとリフレッシュトークンは DPAPI で暗号化して `google_client.json` / `google_token.bin` に保存。アクセストークンはメモリだけ
- ログにトークン・予定名・メモ・メールアドレスを書かない（件数・HTTP の状態番号・所要時間だけ）
- 通信のタイムアウト 30 秒。429・403（`rateLimitExceeded` / `userRateLimitExceeded`）・5xx は待って最大3回
- 既存の予定は移行で消さない・変えない。v1 の DB は移行前バックアップ `backup\before_migration_v2_日時.db` を作ってから1トランザクションで v2 に（作れなければ移行せずエラー表示して終了）
- 文言は日本語。テストは本物の Google に接続しない（通信は差し替え）
- `TEST` = `PYTHONPATH=src xvfb-run -a python3.12 -B -m unittest discover -s tests -t .`。全件 OK・警告なし
- コミットは各タスク末尾。メッセージ末尾に自分のハーネスの Co-Authored-By / Claude-Session 行

## Review Focus

1. 今の v1 の DB を新しい版で開くと「想定外の構造」で隔離されてしまう（`connect()` は `version != SCHEMA_VERSION` を壊れ扱いにしている）→ v1 は移行の対象として受け付け、隔離しないこと（Task 1 のテスト `test_v1_db_is_migrated_not_quarantined`）
2. v1 のバックアップから復元した直後の DB も v2 へ移行されること（Task 1 のテスト `test_restore_v1_backup_then_open_migrates`）
3. Google の予定の時刻が別の時差（UTC・`-08:00`）や日付をまたぐとき、PC の現地時刻の正しい日に出ること（Task 4 のテスト）
4. 予定名が空・`summary` が無い・メモが HTML の Google の予定でも取り込みが止まらないこと（Task 4 のテスト）
5. 同期の小窓を出している間・反映中に、トレイの「終了」「バックアップ」「復元」や予定の追加・編集・削除が割り込まないこと（Task 8 のテスト）

---

## G1: データと表示（通信なし）

### Task 1: スキーマ版数 2 と移行

**Files:**
- Modify: `src/desktop_calendar/core/database.py`
- Create: `src/desktop_calendar/core/migration.py`
- Modify: `src/desktop_calendar/core/recovery.py`（開いた後に移行を呼ぶ）
- Modify: `src/desktop_calendar/__main__.py`（移行前バックアップ失敗の表示）
- Test: `tests/test_migration.py`、`tests/test_database.py`、`tests/test_recovery.py`

**Interfaces:**
- Produces:
  - `database.SCHEMA_VERSION = 2`。`connect(db_path) -> Connection` は user_version 1 と 2 を受け付ける（1 は v1 の列、2 は v2 の列で構造を確かめる）。空ファイルは v2 で作る（`id_seed` も入れる）
  - `migration.needs_migration(conn) -> bool`
  - `migration.migrate_to_v2(conn, db_path: Path, backup_dir: Path, now: datetime) -> Path | None`（作った移行前バックアップのパス。不要なら None）
  - `class MigrationBackupFailed(DatabaseUnavailable)`（バックアップが作れない。データは触っていない）
  - v2 の `events` 列（この順）: `id, title, event_date, start_time, memo, created_at, updated_at, origin, google_id, google_etag, end_date, end_time, recurring_id, dirty, send_to_google`
  - 表 `google_pending_deletes(google_id TEXT PRIMARY KEY, deleted_at TEXT NOT NULL)`、`sync_state(key TEXT PRIMARY KEY, value TEXT NOT NULL)`、`CREATE INDEX idx_events_end ON events(end_date)`、`CREATE UNIQUE INDEX` は `google_id` 列の `UNIQUE` 制約で代用可
  - `sync_state` の `id_seed` = `secrets.token_hex(16)`（移行時・新規作成時に1回）

- [ ] **Step 1: 失敗するテストを書く**（`tests/test_migration.py`）
  - `test_v1_db_is_migrated_not_quarantined`: v1 の DB（予定3件、時刻あり・なし・メモ入り）→ `open_with_recovery` → user_version 2、3件とも `title/event_date/start_time/memo/created_at/updated_at` が元のまま、`origin='local'`、`send_to_google IS NULL`、`dirty=1`、`broken_*` ファイルが無い
  - `test_backup_made_before_migration`: `backup\before_migration_v2_YYYYMMDD_HHMMSS.db` ができ、その中身は user_version 1 で3件
  - `test_backup_failure_leaves_v1_untouched`: バックアップ先を作れない（`backup_dir` をファイルにしておく）→ `MigrationBackupFailed`、DB のバイト列が変わらない
  - `test_migration_failure_rolls_back`: 移行 SQL の途中で `sqlite3.OperationalError` を起こす（`migration._V2_SQL` を壊れた文に差し替え）→ user_version 1 のまま、列も v1 のまま
  - `test_new_db_is_v2_with_id_seed`: 空の場所で `connect` → v2、`sync_state` に 32 文字の16進 `id_seed`
  - `test_newer_than_v2_is_unavailable`: user_version 3 → `DatabaseUnavailable`（既存の動き）
  - `test_restore_v1_backup_then_open_migrates`: v1 のバックアップから `restore_backup` → `open_with_recovery` で v2
  - `test_migrated_backup_not_counted_as_daily`: `before_migration_v2_*` は `list_backups` の復元候補に出ない（既存の `before_restore_*` と同じ扱い）
- [ ] **Step 2: 実行して失敗を確かめる**: `PYTHONPATH=src python3.12 -m unittest tests.test_migration -v` → FAIL
- [ ] **Step 3: 実装**
  - `connect()`: `version == 1` かつ v1 の列 → そのまま返す（移行は `recovery` が行う）。`version == 2` かつ v2 の列 → 返す。それ以外は今までどおり
  - `migrate_to_v2`: `create_backup` と同じ方法（`conn.backup`）で `before_migration_v2_日時.db` を作る（`OSError` / `sqlite3.Error` → `MigrationBackupFailed`）。その後 `BEGIN; ALTER TABLE …（8列）; CREATE TABLE …; CREATE INDEX …; UPDATE events SET dirty=1; INSERT INTO sync_state('id_seed', …); PRAGMA user_version=2; COMMIT;`、失敗で `ROLLBACK`
  - `open_with_recovery`: 開いた後（復元後も）`needs_migration` なら `migrate_to_v2`
  - `__main__`: `MigrationBackupFailed` は既存の `DatabaseUnavailable` の表示（`UNAVAILABLE_MESSAGE`）で終了する
- [ ] **Step 4: `TEST` を実行** → 全件 OK
- [ ] **Step 5: コミット** `feat: スキーマ版数2と既存データを保ったままの移行`

### Task 2: 期間のある予定と Google の予定を扱うリポジトリ

**Files:**
- Modify: `src/desktop_calendar/core/repository.py`
- Test: `tests/test_repository.py`

**Interfaces:**
- Consumes: Task 1 の v2 の列
- Produces:
  - `Event` に追加（既存の引数の後ろ、既定値つき）: `origin: str = "local"`, `end_date: date | None = None`, `end_time: str | None = None`, `google_id: str | None = None`
  - `Event.is_google -> bool`（`origin == "google"`）
  - `class ReadOnlyEvent(Exception)`: Google の予定を `update` / `delete` しようとした
  - `add(...)` は `origin='local', dirty=1, send_to_google=1`。`update(...)` は `dirty=1` も立てる
  - `list_by_date(d)`: `event_date <= d <= coalesce(end_date, event_date)`、並びは今までどおり（終日 → 時刻順 → id）
  - `dates_with_events(start, end)`: 期間の重なりで判定し、複数日の予定は期間中の毎日を返す
  - `google_rows() -> dict[str, tuple[int, str | None, date, date | None, str]]`: origin=google の `google_id -> (id, google_etag, event_date, end_date, title)`
  - `apply_google_import(adds: list[GoogleEvent], updates: list[tuple[int, GoogleEvent]], delete_ids: list[int]) -> None`: 1つのトランザクション。`GoogleEvent` は Task 4 で定義（ここではテスト用に同じ形の dataclass を Task 4 の場所に先に作ってよい）。adds は `origin='google', dirty=0, send_to_google=0`、`recurring_id`・`google_etag` も書く。`validate_event` は通さない（Google の値をそのまま保存。日付の範囲外でも保存してよい）
  - `local_google_ids() -> set[str]`: origin=local で google_id のある行（G2 では空のはず。突き合わせで二重に取り込まないため）

- [ ] **Step 1: 失敗するテストを書く**
  - `test_multi_day_listed_every_day`: 12/30〜1/2 の予定が 12/30・12/31・1/1・1/2 に出て 12/29・1/3 に出ない。`dates_with_events(12/1, 1/31)` に4日とも入る
  - `test_order_unchanged_with_google_rows`: 終日の local、10:00 の google、9:00 の local → 終日、9:00、10:00
  - `test_google_event_is_read_only`: google の行に `update` / `delete` → `ReadOnlyEvent`、DB は変わらない
  - `test_add_sets_send_and_dirty` / `test_update_sets_dirty`
  - `test_apply_google_import_is_atomic`: adds 2件のうち2件目の `google_id` を既存と重複させる → 1件目も入っていない
  - `test_apply_google_import_update_and_delete`
- [ ] **Step 2: 実行して失敗を確かめる**
- [ ] **Step 3: 実装**
- [ ] **Step 4: `TEST`** → 全件 OK
- [ ] **Step 5: コミット** `feat: 期間のある予定と Google の予定（見るだけ）をリポジトリで扱う`

### Task 3: 一覧の「G」・期間の表示・読み取り専用の詳細

**Files:**
- Modify: `src/desktop_calendar/ui/day_panel.py`、`src/desktop_calendar/app.py`、`src/desktop_calendar/core/formatting.py`
- Create: `src/desktop_calendar/ui/event_detail.py`
- Test: `tests/test_day_panel.py`、`tests/test_app.py`、`tests/test_formatting.py`、`tests/test_event_detail.py`

**Interfaces:**
- Consumes: Task 2 の `Event`（`origin`・`end_date`・`end_time`・`is_google`）、`ReadOnlyEvent`
- Produces:
  - `formatting.time_label(ev: Event, d: date) -> str`: 時刻なし → `"終日"`、時刻あり → 開始時刻、複数日の2日目以降で時刻あり → `"〜"`
  - `DayPanel.show(d, holiday, rows)` の `rows` を `list[tuple[int, str, str, bool]]`（id・時刻欄・予定名・Google の予定か）に。Google の行は予定名の前に薄い灰色の `G`（`theme` の既存の灰色）を出す
  - `DayPanel` の右クリックメニュー・Delete キー・ダブルクリック／Enter は、Google の行では編集・削除を出さず `on_detail(id)` を呼ぶ（新しいコールバック `on_detail: Callable[[int], None]`）
  - `event_detail.show_detail(master, ev: Event) -> None`: モーダル。予定名・日付・時刻・終了（`end_date` / `end_time` があれば）・メモ（読み取り専用の Text）と「この予定は Google カレンダーで編集してください」、[閉じる] のみ。位置は既存の `monitors.dialog_origin`
  - `CalendarApp`: Google の予定は `edit_event` / `delete_event` に進まず詳細を出す。`ReadOnlyEvent` を受けても落ちない

- [ ] **Step 1: 失敗するテストを書く**
  - `test_time_label`: 終日 / `"10:00"` / 複数日2日目の時刻あり `"〜"` / 複数日2日目の終日 `"終日"`
  - `test_google_row_has_g_mark_and_no_edit_menu`: 右クリックメニューに「編集」「削除」が無く「詳細」がある
  - `test_delete_key_on_google_row_does_nothing`: 確認が出ず、予定が残る
  - `test_double_click_google_row_opens_detail`: `edit_event` が呼ばれず `on_detail` が呼ばれる
  - `test_detail_shows_fields_and_notice`（`event_detail`）: 予定名・`2026/12/30（水）〜 2027/01/02（土）` の形・メモ・案内の文言が出て、Text が編集不可
- [ ] **Step 2: 実行して失敗を確かめる**
- [ ] **Step 3: 実装**
- [ ] **Step 4: `TEST`** → 全件 OK
- [ ] **Step 5: コミット** `feat: Google の予定の「G」・期間の表示・読み取り専用の詳細`

**チェックポイント（G1 の終わり）:** 自動テストのみ。ユーザーに見せられる Google の予定はまだ無いので、実機確認は G2 の終わりにまとめる（既存の予定が移行後も表示・編集できることは G2 の実機確認の最初の項目にする）。

---

## G2: Google → 本ツールの取り込み

### Task 4: Google の予定の変換（純粋な関数）

**Files:**
- Create: `src/desktop_calendar/google/__init__.py`、`src/desktop_calendar/google/mapping.py`
- Test: `tests/test_google_mapping.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class GoogleEvent: google_id: str; etag: str; title: str; event_date: date; start_time: str | None; end_date: date | None; end_time: str | None; memo: str; recurring_id: str | None`
  - `from_api(item: dict, tz: tzinfo) -> GoogleEvent | None`: `status == "cancelled"`・`eventType == "workingLocation"` は None
  - `html_to_text(s: str) -> str`: `<br>`・`<br/>`・`</p>`・`</div>` を改行、その他のタグを外す、実体参照を戻す（`html.parser`）
  - `UNTITLED = "（タイトルなし）"`

- [ ] **Step 1: 失敗するテストを書く**（`tz` は `timezone(timedelta(hours=9))` を渡す）
  - 終日1日: `start.date=2026-12-08, end.date=2026-12-09` → `event_date=12/08, end_date=None, start_time=None`
  - 終日3日: `end.date=2026-12-11` → `end_date=12/10`
  - 時刻あり: `2026-12-08T10:00:00+09:00`〜`11:30` → `start_time="10:00", end_time="11:30", end_date=None`
  - 別の時差: `2026-12-08T17:00:00Z` → JST で `12/09 02:00`（`event_date=12/09`）
  - 日付をまたぐ時刻あり: `12/08 23:00`〜`12/09 01:00` → `end_date=12/09, end_time="01:00"`
  - 繰り返しの各回: `recurringEventId` を `recurring_id` に
  - `summary` 無し・空白だけ → `UNTITLED`
  - `description` が `"a<br>b<b>c</b>&amp;"` → `"a\nbc&"`
  - `cancelled` / `workingLocation` → None
- [ ] **Step 2〜4: 失敗を確かめる → 実装 → `TEST`**
- [ ] **Step 5: コミット** `feat: Google の予定をローカルの形に変換`

### Task 5: 突き合わせ（取り込みの計画）

**Files:**
- Create: `src/desktop_calendar/google/planner.py`
- Test: `tests/test_google_planner.py`

**Interfaces:**
- Consumes: Task 2 の `google_rows()` / `local_google_ids()` の形、Task 4 の `GoogleEvent`
- Produces:
  - `@dataclass(frozen=True) class ImportPlan: adds: list[GoogleEvent]; updates: list[tuple[int, GoogleEvent]]; deletes: list[tuple[int, date, str]]`（deletes は id・日付・予定名。確認画面に出す）
  - `plan_import(local: dict[str, tuple[int, str | None, date, date | None, str]], local_owned_ids: set[str], remote: list[GoogleEvent], window: tuple[date, date]) -> ImportPlan`
    - `local` は Task 2 の `google_rows()` の戻り値そのまま、`local_owned_ids` は `local_google_ids()`
  - `sync_window(today: date) -> tuple[date, date]`: `(today の1か月前, today の1年後)`（月末は `calendar.monthrange` で丸める。例: 3/31 → 2/28 または 2/29）

- [ ] **Step 1: 失敗するテストを書く**（設計書 §7.2 の表のうち G2 の範囲）
  - ローカルに無い → adds
  - origin=google・版が違う → updates、版が同じ → 何もしない
  - origin=google・期間内・Google に無い → deletes（予定名つき）
  - origin=google・期間外（終了日が window より前）・Google に無い → 消さない
  - 期間にまたがる予定（開始が window より前、終了が window 内）・Google に無い → deletes
  - `remote` の id が `local_owned_ids` にある → 何もしない（G3 で扱う。二重に取り込まない）
  - 同じ id が `remote` に2回 → 1件だけ
  - `sync_window(date(2026,3,31))` → `(date(2026,2,28), date(2027,3,31))`
- [ ] **Step 2〜4**
- [ ] **Step 5: コミット** `feat: Google の予定との突き合わせ（取り込みの計画）`

### Task 6: 暗号化保存と Calendar API の呼び出し

**Files:**
- Create: `src/desktop_calendar/google/secret_store.py`、`src/desktop_calendar/google/api.py`
- Test: `tests/test_google_secret_store.py`、`tests/test_google_api.py`

**Interfaces:**
- Produces:
  - `secret_store.protect(data: bytes) -> bytes` / `unprotect(blob: bytes) -> bytes`: Windows は `crypt32.CryptProtectData` / `CryptUnprotectData`（ctypes、`DATA_BLOB`、`LocalFree`、argtypes/restype 宣言、説明文字列なし、`CRYPTPROTECT_UI_FORBIDDEN`）。Windows 以外は `b"TEST:" + data`（テスト用。本番では使われない）。復号できなければ `SecretUnavailable`
  - `class ClientConfig(client_id: str, client_secret: str)`。`save_client(path, cfg)` は JSON `{"client_id": …, "client_secret_protected": base64(protect(secret))}`、`load_client(path) -> ClientConfig | None`（無ければ None、復号できなければ `SecretUnavailable`）
  - `save_token(path, refresh_token: str)` / `load_token(path) -> str | None` / `delete_token(path)`（`google_token.bin` = `protect(…)` のバイト列）。書き込みは一時ファイル → `os.replace`
  - `api.Transport = Callable[[urllib.request.Request, float], tuple[int, dict[str, str], bytes]]`。`default_transport` は `urllib.request.urlopen(req, timeout)`（プロキシは `urllib` の既定 = Windows の設定）。`HTTPError` も (status, headers, body) で返す
  - `class ApiError(Exception)`（`status: int`、`reason: str`）、`class AuthExpired(ApiError)`（401）
  - `CalendarApi(transport, access_token: str, *, sleep=time.sleep)`、`list_events(time_min: datetime, time_max: datetime) -> list[dict]`: `GET https://www.googleapis.com/calendar/v3/calendars/primary/events`、`singleEvents=true, showDeleted=false, maxResults=2500, timeMin, timeMax`（RFC 3339、時差つき）、`pageToken` を最後まで
  - 再試行: 429・5xx・403 で `error.errors[0].reason` が `rateLimitExceeded` / `userRateLimitExceeded` → `sleep(2 ** n)`（n=0,1,2）で最大3回。それ以外の 4xx はすぐ `ApiError`

- [ ] **Step 1: 失敗するテストを書く**
  - `test_round_trip`（Windows 以外の代替でも、Windows CI では本物の DPAPI で）・`test_unprotect_garbage_raises`
  - `test_client_file_has_no_plain_secret`: 保存したファイルに平文のシークレットの文字列が無い（Windows のみ。Windows 以外は skip）
  - `test_pagination_reads_all_pages`: 偽の transport が `nextPageToken` を2回返す → 3ページ分の items、2回目以降の URL に `pageToken`
  - `test_params`: URL に `singleEvents=true`・`showDeleted=false`・`maxResults=2500`・`timeMin`・`timeMax`、ヘッダー `Authorization: Bearer …`、タイムアウト 30
  - `test_retry_then_success_on_429` / `test_rate_limit_403_retried` / `test_other_403_not_retried` / `test_gives_up_after_3_retries`（sleep の回数と値 1, 2, 4）
  - `test_401_raises_auth_expired`
- [ ] **Step 2〜4**
- [ ] **Step 5: コミット** `feat: DPAPI での保存と Calendar API の読み込み`

### Task 7: ログイン（OAuth・PKCE・一時ポート）

**Files:**
- Create: `src/desktop_calendar/google/oauth.py`
- Test: `tests/test_google_oauth.py`

**Interfaces:**
- Consumes: Task 6 の `Transport`・`ClientConfig`
- Produces:
  - `SCOPES = "https://www.googleapis.com/auth/calendar.events openid email"`、`AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"`、`TOKEN_URL = "https://oauth2.googleapis.com/token"`、`LOGIN_TIMEOUT = 180`
  - `make_pkce() -> tuple[str, str]`: verifier（`secrets.token_urlsafe(64)` を 43〜128 文字に）と challenge（`base64url(sha256(verifier))` の `=` なし）
  - `class LoopbackReceiver`: `__init__()` で `127.0.0.1`・ポート 0 の `http.server.HTTPServer` を作る、`redirect_uri -> str`（`http://127.0.0.1:<port>/`）、`wait(state: str, timeout: float, cancel: threading.Event) -> str`（認可コードを返す。`state` 不一致・`error=` は `LoginFailed`、時間切れ・キャンセルは `LoginCancelled`）。どの終わり方でも `server_close()`。ブラウザには「ログインが終わりました。この画面を閉じてカレンダーに戻ってください。」の HTML を返す
  - `login(cfg, transport, *, open_browser=webbrowser.open, cancel: threading.Event) -> Tokens`: 認可 URL（`response_type=code, client_id, redirect_uri, scope, code_challenge, code_challenge_method=S256, state, access_type=offline, prompt=consent`）を開き、コードをトークン窓口で交換
  - `refresh(cfg, refresh_token, transport) -> Tokens`。`invalid_grant` は `RefreshRejected`
  - `@dataclass Tokens(access_token: str, refresh_token: str | None, email: str | None)`。`email` は `id_token` の中身（2番目の部分を base64url で読む JSON の `email`）。署名検証はしない（設計書 §9）

- [ ] **Step 1: 失敗するテストを書く**
  - `test_pkce_challenge_matches_verifier`（長さ 43〜128、文字種 `[A-Za-z0-9-._~]`）
  - `test_receiver_binds_loopback_only`: `server.server_address[0] == "127.0.0.1"`
  - `test_receiver_returns_code`（別スレッドから `urllib` で `/?code=abc&state=s` に GET）
  - `test_state_mismatch_rejected` / `test_error_param_rejected`
  - `test_timeout_closes_port`: `timeout=0.2` → `LoginCancelled`、その後同じポートに接続すると `ConnectionRefusedError`
  - `test_cancel_closes_port`
  - `test_login_exchanges_code`（偽の `open_browser` が URL の `redirect_uri`・`state` を読んで受け取り口に GET。偽の transport がトークン窓口の POST 本文に `code_verifier`・`grant_type=authorization_code` を確かめる）
  - `test_email_from_id_token` / `test_refresh_invalid_grant_raises`
- [ ] **Step 2〜4**
- [ ] **Step 5: コミット** `feat: Google へのログイン（PKCE・認証のときだけの一時ポート）`

### Task 8: 同期の流れと画面

**Files:**
- Create: `src/desktop_calendar/google/sync_service.py`、`src/desktop_calendar/ui/sync_dialogs.py`
- Modify: `src/desktop_calendar/app.py`（同期ボタン・最終同期日時・同期中の制限）、`src/desktop_calendar/__main__.py`（`AppServices` に同期を渡す）、`src/desktop_calendar/core/backup.py`（`before_sync_*` の作成と3つ残し）、`src/desktop_calendar/win/paths.py`（`google_client` / `google_token` のパス）
- Test: `tests/test_sync_service.py`、`tests/test_sync_dialogs.py`、`tests/test_app.py`

**Interfaces:**
- Consumes: Task 2・4〜7 のすべて
- Produces:
  - `AppPaths.google_client`（`google_client.json`）・`AppPaths.google_token`（`google_token.bin`）
  - `backup.create_sync_backup(conn, backup_dir, now) -> Path`（`before_sync_YYYYMMDD_HHMMSS.db`、作った後に `before_sync_*` を新しい3つだけ残す）
  - `sync_service.SyncService(paths, conn, *, transport=default_transport, open_browser=webbrowser.open, now=datetime.now, tz=None)`:
    - `fetch(cancel: threading.Event, report: Callable[[str], None]) -> FetchResult`（別スレッドで呼ぶ。設定読み込み → トークン更新、無効ならログイン → `list_events` → `from_api` → `plan_import`。ローカルは読むだけ）。`FetchResult(plan: ImportPlan, email: str | None, window: tuple[date, date])`
    - `apply(result: FetchResult) -> ApplyResult`（画面側のスレッドで呼ぶ。`create_sync_backup` → `apply_google_import` → `sync_state` に `last_sync`（ISO 日時）・`last_result`（`"ok"`）・`account`（メール）を書く）
    - `last_sync() -> datetime | None`
    - 例外: `NotConfigured`（設定が無い）、`SecretUnavailable`（別の PC にコピーした）、`LoginCancelled`、`LoginFailed`、`ApiError`（ネットワーク・Google のエラー）
  - `sync_dialogs`: `ask_client_config(master) -> ClientConfig | None`（クライアントID・シークレットの貼り付け、[保存]/[キャンセル]、「連携を解除」ボタンで `google_token.bin` を消す）、`ProgressDialog(master, text, on_cancel)`（「ブラウザで Google にログインしてください（最長3分）」・「Googleから読み込み中…」、[キャンセル]）、`confirm_import(master, email, window, plan) -> bool`（設計書 §5.2 の確認画面の Google → 本ツール の行と削除の一覧。削除が1件以上なら一覧を開いておく。[やめる]/[同期する]）、`show_result(master, text)`
  - `CalendarApp`: 窓の一番下に横幅いっぱいの「Googleカレンダーと同期」ボタンと「最終同期 MM/DD HH:MM」（未同期なら「未同期」）。押すと `start_sync()`:
    1. 同期中フラグを立て、ボタンを「同期中…」で無効に
    2. 設定が無ければ `ask_client_config`（キャンセルなら終わり）
    3. 別スレッドで `fetch`、進み具合はキュー経由で `ProgressDialog` に
    4. 終わったら `confirm_import`。[同期する] なら `apply` → `refresh()` → 結果「Google から 追加 N / 変更 N / 削除 N 件を取り込みました」
    5. どこで終わってもフラグを下ろし、ボタンを戻す。エラーは文言を分けて表示（ネットワーク: 「Google に接続できませんでした。インターネットとプロキシの設定を確かめてください。」、別PC: 「Google連携の設定をやり直してください」→ 設定小窓、ログイン失敗・キャンセル: 「ログインを中止しました」）
  - 同期中は、予定の追加・編集・削除・トレイの「バックアップを作成」「バックアップから復元…」に「同期中です」と出して何もしない。トレイの「終了」は「同期が終わってから終了します」と出し、終わり次第終了する

- [ ] **Step 1: 失敗するテストを書く**（通信は偽の transport・偽の `open_browser`）
  - `test_fetch_does_not_touch_local`: `fetch` の前後で DB ファイルのバイト列が同じ
  - `test_fetch_failure_midway_keeps_local`: 2ページ目で 500 を4回 → `ApiError`、DB のバイト列が同じ
  - `test_apply_writes_in_one_transaction_and_backup`: `before_sync_*` ができ、`apply_google_import` 失敗時は予定が1件も変わらない
  - `test_before_sync_keeps_3`
  - `test_refresh_rejected_falls_back_to_login`
  - `test_secret_unavailable_reported`
  - `test_last_sync_recorded_only_on_success`
  - `test_no_titles_tokens_or_email_in_log`: 予定名・トークン・メールアドレスの文字列がログに無い
  - `test_sync_button_disabled_while_running_and_second_press_ignored`（`test_app`）
  - `test_add_edit_delete_blocked_during_sync`（`test_app`）
  - `test_tray_quit_during_sync_waits_then_quits`（`test_app`）
  - `test_confirm_lists_deletes_open_when_any`（`test_sync_dialogs`）
  - `test_no_network_without_button`: 起動・月の移動・予定の追加で transport が1回も呼ばれない
- [ ] **Step 2〜4**
- [ ] **Step 5: コミット** `feat: Googleカレンダーと同期（読み込み）の流れと画面`

### Task 9: 準備手順・手順書・記録

**Files:**
- Modify: `README.md`（「Google連携の準備」）、`docs/windows-test-checklist.md`（「3. Google 連携」）、`requirements.md`（§0・§11・§12）、`packaging/README.txt`（ラインPCでは設定しない旨を1行）

- [ ] **Step 1: README「Google連携の準備」**: 設計書 §9 の手順を、Google Cloud の画面の順に番号付きで（プロジェクト作成 → Google Calendar API を有効化 → OAuth 同意画面「外部」・「本番環境に公開」→ 認証情報「OAuth クライアント ID」・種類「デスクトップ アプリ」→ 表示されたクライアントIDとシークレットを、その場で本ツールの設定小窓に貼る）。「Google はこのアプリを確認していません」は「詳細」→「（安全ではないページ）に移動」で進むこと、別のPCではやり直しになることも書く。パスは `C:\Users\（ユーザー名）\AppData\Local\DesktopCalendar` の形で書く（`%LOCALAPPDATA%` だけで書かない）
- [ ] **Step 2: 手順書「3. Google 連携」**: 移行後も既存の予定が表示・編集できる → 設定 → ログイン → Google で終日・複数日・繰り返しの予定を作って同期 → 表示（G の印・期間・詳細）→ Google で編集・削除 → 同期で反映 → 同期中に LAN を抜く → データが壊れない・エラーが出る → 押さない限り通信しない（設定を開かずに起動・操作）
- [ ] **Step 3: requirements.md** の進捗と変更履歴を更新
- [ ] **Step 4: `TEST`** → 全件 OK
- [ ] **Step 5: コミット** `docs: Google連携の準備と実機確認の手順`

**チェックポイント（G2 の終わり）:** ユーザーの PC で手順書「3. Google 連携」を確認してもらう。G3（送信）はその後に別の計画で。
