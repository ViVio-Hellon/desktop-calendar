# Googleカレンダー予定の取り込み（iCal URL 方式）設計書

- 日付: 2026-12-09
- 位置づけ: 本体の設計書（`2026-12-07-desktop-calendar-design.md`）への追加機能。要件の正本は `requirements.md` §12
- 状態: 承認済み（2026-12-09。方針・見るだけ・期間「1か月前〜1年後」をユーザーが承認）
- これにより `2026-12-08-google-sync-design.md`（OAuth・双方向同期）と `plans/2026-12-08-google-import.md` は**取りやめ**

## 1. 目的

Googleカレンダーの「iCal 形式の非公開URL」から予定を読み込み、本ツールに「見るだけの予定」として表示する。Google Cloud・Calendar API・OAuth は使わない。

## 2. 決めたこと（ユーザー）

- 読み取り専用。Google 側の追加・編集・削除はしない
- 自動・定期・起動時の取得はしない。「Googleカレンダーから取得」を押したときだけ通信する
- 取得した予定は既存の SQLite に保存する。既存の予定と機能に影響を与えない
- URL は秘密情報として扱う（画面に出さない・ログに書かない）。登録・変更・削除ができる
- Google の予定は本ツールでは見るだけ（編集・削除できない）
- 取り込む期間: 今日の1か月前 〜 1年後

## 3. DB（スキーマ版数 2）

`events` に列を足す（既存の列・予定はそのまま）:

| 列 | 型 | 意味 |
|----|----|------|
| origin | TEXT NOT NULL DEFAULT 'local' | 'local'（本ツールで登録）/ 'google'（取り込み） |
| source_key | TEXT NULL UNIQUE | Google の予定の識別子 = `UID` ＋ `|` ＋ その回の開始（`RECURRENCE-ID` または展開した開始。終日は `YYYYMMDD`、時刻ありは UTC の `YYYYMMDDTHHMMSSZ`） |
| source_hash | TEXT NULL | 取り込んだ内容（予定名・日付・時刻・終了・メモ）の SHA-256。前回と違えば更新 |
| end_date | TEXT NULL | 複数日の最終日（その日を含む）。1日の予定は NULL |
| end_time | TEXT NULL | 終了時刻（表示用） |

追加の表 `sync_state(key TEXT PRIMARY KEY, value TEXT NOT NULL)`: `last_fetch`（ISO 日時）、`last_result`（`ok` / `error`）。索引 `idx_events_end ON events(end_date)`。

移行（v1 → v2）:
- 起動時に v1 を見つけたら、まず `backup\before_migration_v2_日時.db` を作る。作れなければ移行せず「開けない」エラー（既存の表示）で終了し、データに触らない
- 1つのトランザクションで列・表・索引を足し、`user_version=2`。失敗したら全部戻る
- 既存の予定は `origin='local'`
- v1 のバックアップから復元した DB も、開いたときに同じように移行する
- v2 の DB を古い版のアプリで開くと、既存の「新しい版のデータ」扱いで触らずに終了する（実装済み）

一覧の決まり:
- `list_by_date(d)` は `event_date <= d <= coalesce(end_date, event_date)`。並び（終日 → 時刻順 → id）は変えない
- `dates_with_events` も期間の重なりで判定する

## 4. URL の保存

- データフォルダの `google_ical.bin` に、Windows の DPAPI（`CryptProtectData`、ユーザー単位）で暗号化して保存。書き込みは一時ファイル → 置き換え
- 受け付けるのは `https://` で始まる URL だけ
- 別のPCへデータフォルダをコピーした場合は復号できない → 「URLを登録し直してください」と出して設定画面を開く
- 削除すると `google_ical.bin` を消す。取り込み済みの Google の予定は残す（設定画面で「取り込んだ予定も消す」を選んだときだけ origin=google を全部消す）[設計者判断]

## 5. 取得と反映

1. 同期ボタン → URL が無ければ設定画面
2. 別スレッドで `urllib` の GET（タイムアウト 30 秒、Windows のプロキシ設定を使う、応答 20MB まで）。この間ローカルは一切変えない
3. 読み取り（iCalendar の解析・繰り返しの展開）も別スレッド。失敗すれば中止（ローカルは何も変わらない）
4. 突き合わせ（`source_key` で）:
   - 無い → 追加 / ある・`source_hash` が違う → 更新 / 同じ → 何もしない
   - ローカルの origin=google で、期間内に重なり、今回の取得に無い → 削除
   - 期間より前に終わった origin=google は消さない（更新もされない）
   - origin=local は読みも書きもしない
5. 反映: `backup\before_fetch_日時.db` を作り（最新3つを残す）、1つのトランザクションで書く。成功したら `last_fetch` を記録
6. 結果: 「追加 N / 変更 N / 削除 N」、未対応の繰り返しがあれば「未対応の繰り返し N 件（最初の1回だけ表示）」。失敗は理由別の文言

取得中は、ボタンを「取得中…」で無効にし、予定の追加・編集・削除・トレイの「バックアップ」「復元」「設定」を「取得中です」で止める。「終了」は取得が終わってから終了する。

## 6. iCalendar の読み方（標準ライブラリだけ）

- 行の折り返しを戻す。`VEVENT` の `UID`・`SUMMARY`・`DESCRIPTION`・`DTSTART`・`DTEND`・`DURATION`・`RRULE`・`EXDATE`・`RECURRENCE-ID`・`STATUS` を読む。値のエスケープ（`\n` `\,` `\;` `\\`）を戻す
- `STATUS:CANCELLED` は取り込まない（繰り返しの1回のキャンセルはその回を除く）
- 予定名が空なら「（タイトルなし）」
- 日時: `VALUE=DATE` は終日（`DTEND` は翌日扱いなので1日戻して最終日）。`...Z` は UTC。`TZID=` は同じファイルの `VTIMEZONE`（`STANDARD`/`DAYLIGHT` の `TZOFFSETTO` と `RRULE`/`DTSTART`）で時差を求める。`VTIMEZONE` が無い TZID は `Asia/Tokyo` なら +09:00、それ以外は PC の時差 [設計者判断]。時差のない日時は PC の現地時刻
- 時刻ありは PC の現地時刻に直し、開始日・開始時刻・（日をまたげば）最終日・終了時刻にする。`DTEND` も `DURATION` も無ければ開始と同じ
- 繰り返し（`RRULE`）: `FREQ=DAILY/WEEKLY/MONTHLY/YEARLY`、`INTERVAL`、`COUNT`、`UNTIL`、`BYDAY`（`MO` や `2MO`・`-1FR`）、`BYMONTHDAY`（負の値を含む）、`BYMONTH`、`WKST`。期間内の回だけ作る。`EXDATE` の回を除き、`RECURRENCE-ID` を持つ `VEVENT` でその回を置き換える（取り消しなら除く）
- 上記以外（`BYSETPOS`・`BYWEEKNO`・`BYYEARDAY`・`HOURLY` など）は最初の1回だけ取り込み、件数を結果に出す
- 1つの予定が壊れていても、その予定だけ飛ばして件数を結果に出す。ファイル自体が iCalendar でなければ（`BEGIN:VCALENDAR` が無い）エラー

## 7. 画面

- 窓の一番下: 横幅いっぱいの「Googleカレンダーから取得」と「最終取得 MM/DD HH:MM」（未取得なら「未取得」）
- 設定画面（トレイの「Googleカレンダーの設定…」、または未登録で取得を押したとき）: URL の入力欄（●で隠す）、登録済みなら「登録済み」とだけ表示、[保存] [URLを削除] [閉じる]、「取り込んだ予定も消す」のチェック（削除時のみ有効）、URL の取得方法の一言（Googleカレンダーの「設定と共有」→「iCal 形式の非公開アドレス」）
- 一覧: Google の予定は予定名の前に薄い灰色の「G」。複数日の2日目以降の時刻ありは「〜」
- Google の予定のダブルクリック・Enter: 読み取り専用の詳細（予定名・日付・時刻・終了・メモ、「この予定は Google カレンダーで編集してください」、[閉じる]）。右クリックは「詳細」だけ。Delete キーは何もしない

## 8. ログ

URL・予定名・メモを書かない。件数・HTTP の状態番号・所要時間・例外の種類だけ。

## 9. テスト

自動（本物に接続しない。通信は差し替え）: 移行（予定が残る・失敗で戻る・バックアップ・v1 バックアップの復元）、URL の登録・変更・削除と暗号化、初回取得、再取得で重複しない、変更・削除の反映、終日・複数日・繰り返し（各種）・例外・取り消し・時差、通信エラー・壊れたファイルで DB が1バイトも変わらない、ローカルと Google の混在表示、ボタンを押さない限り通信しない、取得中の操作制限、ログに URL・予定名が出ない。

Windows 実機（手順書に追加）: 自分の Google カレンダーで終日・複数日・繰り返しを作る → 取得 → 表示 → Google で変更・削除 → 再取得で反映 → LAN を抜いて取得 → エラーが出て予定が消えない → URL の変更・削除。
