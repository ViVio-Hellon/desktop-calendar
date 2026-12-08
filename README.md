# デスクトップカレンダー（DesktopCalendar）

デスクトップに常駐する小さな月間カレンダーです。月の格子（日本の祝日は赤）と、選んだ日の予定パネルを備え、予定は自分の PC の中だけに保存します。Python 標準ライブラリだけで作っています（tkinter / sqlite3 / ctypes / winreg）。

- 予定の追加・編集・削除、同じ日に複数、開始時刻とメモ
- ウィンドウの「×」で完全に終了（トレイにも残らない）。起動中はトレイのアイコンの左クリックで窓を隠す・出す
- 常に手前に表示、Windows 起動時の自動起動、多重起動の防止
- 予定の自動バックアップ（1 日 1 回、7 世代）と、メニューからの手動バックアップ・復元
- Googleカレンダーの予定を見る（読み取り専用）: ボタンを押したときだけ取り込む。手順は下の「Googleカレンダーの取り込み」

## Googleカレンダーの取り込み

Google の予定を、見るだけの形で取り込みます。本ツールから Google へは何も送りません。通信は「Googleカレンダーから取得」を押したときだけです（起動時・定期の通信はありません）。

### 非公開アドレスの取り方と登録

1. ブラウザで Googleカレンダーを開く。
2. 右上の歯車 →［設定］を押す。
3. 左の「自分のカレンダーの設定」で自分のカレンダーを選び、［カレンダーの統合］を押す。
4. ［iCal 形式の非公開アドレス］をコピーする（`https://` で始まる長い URL）。
5. 本ツールの窓の下の「URLの設定…」を押す（タスクトレイのアイコンを右クリック →「Googleカレンダーの設定…」でも開けます）。
6. 開いた窓の欄に貼り付けて「保存」を押す。登録中のアドレスは、ホスト名（`calendar.google.com` など）だけが窓に出ます。Google 以外のアドレスのときは確認が出ます。入力中の文字は「入力中の文字を表示」で確かめられます。
7. 本ツールの窓の下の「Googleカレンダーから取得」を押す。

### 使い方

- 取得する範囲は、今日の 1 か月前から 1 年後までです。
- 取り込んだ予定は、日付の一覧で先頭に「G」が付き、見るだけです（編集・削除はできません）。自分で作った予定は今までどおり編集・削除できます。
- 窓の下に「最終取得 MM/DD HH:MM」（取得前は「未取得」）と出ます。
- 取得の前に、現在の予定を `C:\Users\（ユーザー名）\AppData\Local\DesktopCalendar\backup\before_fetch_日時.db` に保存します（最新 3 つだけ残ります）。取得に失敗したときは予定は変わりません。
- 取得中に窓の「×」を押すと、取得が終わってから終了します（その取得の結果は反映しません）。
- 取得に失敗して URL が間違っていそうなとき（エラー 403・404 など）は、エラーのあとに「URLを変更しますか？」と出ます。「はい」で設定の窓が開きます。
- URL を変える・消すときは、窓の下の「URLの設定…」（またはトレイの「Googleカレンダーの設定…」）を開き、新しいアドレスを貼り付けて「保存」すると置き換わります。「URLを削除」のとき「取り込んだ予定も消す」にチェックを入れると、取り込んだ予定も消えます。

### URL の扱い（大事）

- 非公開アドレスを知っている人は、あなたの予定をすべて見られます。他人に見せない・チャットや GitHub に貼らないでください。
- URL は Windows のユーザーごとの暗号化（DPAPI）をかけて `C:\Users\（ユーザー名）\AppData\Local\DesktopCalendar\google_ical.bin` に保存します。画面にもログにも出しません。別の Windows ユーザーや別の PC では読めないため、別の PC では登録し直してください。
- 漏れた（かもしれない）ときは、Googleカレンダーの［カレンダーの統合］で［iCal 形式の非公開アドレス］を「リセット」します。古い URL は使えなくなるので、新しい URL を上の手順で登録し直します。

## 動作環境

- Windows 10 / 11
- 開発時の起動・テストには Python 3.12（配布する EXE を使うだけなら Python は不要）

## 開発時の起動

Python 3.12 で、リポジトリのフォルダから次のどちらかで起動します。

- `run.pyw` をダブルクリックする（本物の保存場所 `%LOCALAPPDATA%\DesktopCalendar` を使います）
- コマンドプロンプトで `pyw -3.12 run.pyw`

予定データを本物と分けて試したいときは、コマンドプロンプトを開き、次の 2 行を**同じ窓で**実行します。`set` はその窓の中だけで有効なので、ダブルクリック・スタートメニュー・自動起動で起動したものは本物の保存場所を使います。

```
set DESKTOP_CALENDAR_HOME=%TEMP%\dc-test
pyw -3.12 run.pyw
```

各節の前に、動いているカレンダーを「×」かトレイの「終了」で終了しておく（動いていると、set しても既存の窓が前面に出るだけで本物のデータを操作してしまう）。

## 自動テスト

```
set PYTHONPATH=src
py -3.12 -m unittest discover -s tests -t . -v
```

Windows 専用のテスト（`tests/test_win_real.py`）は Windows でだけ実行され、Linux では skip されます。GitHub Actions の `test` ワークフローが `windows-latest` で実行します。

## データの保存場所と別 PC への移行

予定・設定・バックアップ・ログは次のフォルダにあります（EXE の隣には何も書きません）。

```
%LOCALAPPDATA%\DesktopCalendar\
  calendar.db     予定（SQLite）
  settings.json   窓の位置・大きさ、常に手前
  google_ical.bin Googleカレンダーの非公開アドレス（暗号化済み）
  backup\         バックアップ
  logs\app.log    ログ（予定名・メモは書きません）
```

別の PC へ移すときは、アプリを終了してから、このフォルダをフォルダごと新しい PC の同じ場所へコピーします。自動起動の設定は Windows のレジストリにあり、フォルダをコピーしても移りません。移行先で「Windows起動時に開く」を入れ直してください。

## バックアップと復元

タスクトレイのアイコンを右クリックしたメニューから行います。

- 「バックアップを作成」: その時点の予定を `backup\` に保存します
- 「バックアップから復元…」: 保存済みのバックアップを選んで復元します

起動時に 1 日 1 回、自動でもバックアップします（7 世代まで保持）。

`calendar.db` が壊れていた場合は、壊れたファイルを `calendar.db.broken_日時` に退避したうえで、起動時に次の確認が出ます（日時は最新のバックアップのものです）。「はい」で復元され、`calendar.db.broken_日時` は残ります。

```
予定データを読み込めませんでした。
2026/12/08 09:30 のバックアップから復元しますか？
（元のファイルは保存してあります）
```

バックアップが 1 つも無い場合は、「予定データを読み込めませんでした。元のファイルは calendar.db.broken_日時 として保存しました。バックアップが無いため、空の状態で起動します。」と出て、空の状態で起動します。

## EXE の作り方（配布）

EXE は GitHub Actions の Windows 上でだけ作ります（PyInstaller をビルド用に入れるのは Actions の中だけで、自分の PC には何も入れません）。形式は PyInstaller の onedir で、配布物は `DesktopCalendar-<版数>.zip` です。

1. 版数を決める（次の「版数の上げ方」）。
2. タグ `v<版数>`（例: `v0.1.0`）を push する。
3. Actions の `release` ワークフローが、テスト → ビルド → 起動確認 → zip 作成 → Releases への公開まで行う。

タグを push せず、Actions の画面から `release` を手動実行（workflow_dispatch）した場合は、Release は公開されず、実行結果の「Artifacts」に zip（`DesktopCalendar-<版数>`）が出ます。公開前の動作確認にはこちらを使います。zip の中に zip が入っています。Artifacts は一定期間で期限切れになります。見つからない・期限切れのときは、Actions → release → Run workflow を既定のブランチ（現在は `claude/quirky-wright-j5dcvk`）で実行し、その実行結果からダウンロードしてください。

利用者向けの説明（置き場所・更新・アンインストール）は `packaging/README.txt` です。これが配布 zip に `README.txt` として入ります。

## 版数の上げ方

版数の正本は `src/desktop_calendar/__init__.py` の `__version__` です。ここを書き換えてコミットし、同じ版数でタグ `v<版数>` を push します。タグと `__version__` が一致しないとリリースは失敗します。同じタグの Release が既にある場合も失敗します（上書き・差し替えはしません）。

## 祝日判定の保守

日本の祝日判定（`src/desktop_calendar/core/holiday.py`）は、`ViVio-Hellon/all-tools` の `tools/calendar/calendar_app/holiday.py` を流用したものです。祝日の規則を直すときは all-tools 側と内容を同期してください。照合用の内閣府の祝日データは `tests/data/` にあります。

## 手元で `smoke_test.ps1` を動かすとき

`packaging/smoke_test.ps1` は EXE を起動して終了を確認する Actions 用の起動確認スクリプトです。手元で動かすときは、先に常駐中のカレンダーを終了してください（多重起動の防止のため、起動中だと確認が正しく行えません）。

## Windows 実機での確認

Windows でしか確認できない項目（トレイ・自動起動・常に手前・EXE の入れ替えなど）の手順は [docs/windows-test-checklist.md](docs/windows-test-checklist.md) にあります。

## 関連ドキュメント

- `requirements.md` : 要件・仕様の記録（進捗表あり）
- `docs/superpowers/specs/` : 設計書
- `docs/superpowers/plans/` : 実装計画

## ビルド用の部品の更新

`packaging/requirements-build.txt` は PyInstaller と関連部品を版とハッシュで固定しています。更新するときは、Linux などで次を実行し、できた wheel の sha256 で書き直します（`pefile` と `pywin32-ctypes` は Windows 用の部品なので個別に取得します）。

```
pip download pyinstaller==<新しい版> --platform win_amd64 --python-version 3.12 --only-binary=:all: -d whl
pip download pefile pywin32-ctypes --platform win_amd64 --python-version 3.12 --only-binary=:all: --no-deps -d whl
```

`.github/workflows/` の `uses:` も、タグではなく commit の SHA で固定しています（行末のコメントが元のタグ）。
