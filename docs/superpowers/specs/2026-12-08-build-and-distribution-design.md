# 開発・ビルド・配布の構成 設計書

- 日付: 2026-12-08
- 位置づけ: `2026-12-07-desktop-calendar-design.md`（本体の設計書）の「EXE形式」「ビルドPC」に関する部分を置き換える追補。ここに書いていないことは本体の設計書に従う
- 状態: 承認済み（2026-12-08）。[設計者判断] の印は Claude が決めた点

## 1. 目的と背景

ユーザーの方針（2026-12-08）:

1. 開発中の確認は手元の Windows PC（Python 3.12 あり）で `run.pyw` から起動して行う。確認手順は README などに書く
2. 専用のビルドPCは用意しない。EXE は GitHub Actions の Windows 環境でビルドし、PyInstaller などは Actions 側でだけ入れる
3. 配布先PCには Python も PyInstaller も入れない。EXE と必要なファイルをまとめて配布し、単独で起動できること。予定データは EXE と分け、更新しても消えないこと

本体設計書は「ビルドPCで PyInstaller onefile」を前提にしていたため、ここで置き換える。

## 2. ゴール / やらないこと / 失敗とみなすこと

ゴール:
- タグを付けると、Actions が Windows 上でテスト → EXE ビルド → EXE の起動確認 → zip を GitHub Releases に置くところまで自動で行う
- 配布物は zip 1個。展開したフォルダの `DesktopCalendar.exe` をダブルクリックすれば Python のないPCで動く
- 更新はフォルダの入れ替えだけ。予定データ・設定・バックアップ・自動起動の設定はそのまま残る
- push のたびに Windows 上で自動テストが走り、Windows 固有部分（ctypes・レジストリ・ミューテックス）の壊れに早く気付ける

やらないこと:
- インストーラー（MSI / Inno Setup 等）、自動更新機能、コード署名、ストア配布
- 配布先PCへのランタイム追加（Python・VC++ 再頒布パッケージ等を別途入れさせない）
- アプリへの機能追加（バージョン表示画面なども作らない。版数はログと zip 名で分かる）

失敗とみなすこと:
- 更新・再配置で予定データが消える、または古いデータで上書きされる
- 配布先PCで追加インストールを求められる
- Actions では緑なのに、配布した EXE が起動しない（＝ EXE そのものを起動して確かめていない）

## 3. 決めたこと

| 項目 | 決定 | 決めた人 |
|------|------|----------|
| EXE の形 | **PyInstaller onedir（フォルダ配布）**。理由: 常駐アプリで Windows 起動のたびに立ち上がるため起動が速いこと、ウイルス対策ソフトの誤検知が onefile より起きにくいこと | ユーザー（2026-12-08、案A） |
| ビルド場所 | GitHub Actions `windows-latest`。PyInstaller は Actions 内でだけ pip install | ユーザー |
| 開発時の起動 | `run.pyw`（既存） | ユーザー |
| データの場所 | `%LOCALAPPDATA%\DesktopCalendar\`（既存実装のまま。EXE の場所に依存しない） | 既決（本体設計書 §7） |

## 4. 構成

### 4.1 リポジトリに足すもの

```
desktop-calendar/
  .github/workflows/
    test.yml                 push / pull_request: Windows で全テスト
    release.yml              タグ v* と手動実行: テスト → ビルド → EXE起動確認 → zip → Release
  packaging/                 （build/ は .gitignore 済みで PyInstaller の作業場所とぶつかるため別名にする）
    DesktopCalendar.spec     PyInstaller 設定（onedir, windowed, アイコン, assets 同梱）。入口は既存の run.pyw、pathex に src
    requirements-build.txt   PyInstaller と関連部品すべてを版と sha256 ハッシュで固定（Actions 専用。実行時の依存ではない）
    smoke_test.ps1           ビルドした EXE を実際に起動して確かめるスクリプト
    README.txt               zip に同梱する利用者向けの説明（日本語本文）
    make_zip.py              配布 zip を作る（標準ライブラリ zipfile）
  assets/app.ico             tools/make_icon.py で生成してコミット（Actions では生成しない）
  tools/make_icon.py         標準ライブラリだけで .ico を書く（既存計画 Task 13 のまま）
  README.md                  開発者向け + 実機確認の入口
  docs/windows-test-checklist.md   実機確認手順書（ソース起動版・EXE版）
```

`packaging/requirements-build.txt` は「実行時に標準ライブラリ以外を使わない」制約の例外ではない。ビルド時だけ Actions の中で使い、配布物にも開発PCにも入らない。

### 4.2 版数

- 正本は `src/desktop_calendar/__init__.py` の `__version__`（既存、`0.1.0`）
- リリースはタグ `v<__version__>`（例 `v0.1.0`）。release.yml はタグ名と `__version__` が一致しないと失敗させる
- zip 名: `DesktopCalendar-<版数>.zip`

### 4.3 配布物（zip の中身）

```
DesktopCalendar-0.1.0.zip
  DesktopCalendar/
    DesktopCalendar.exe
    _internal/               Python 本体・tkinter・Tcl/Tk・assets\app.ico など（PyInstaller が作る）
    README.txt
```

`README.txt` は UTF-8 BOM 付き（メモ帳で文字化けしない）。ファイル名は ASCII にする（日本語のファイル名は Windows のエクスプローラーで zip を展開したときに文字化けすることがあるため）[設計者判断]。書くこと:
- 置き場所のおすすめ: `%LOCALAPPDATA%\Programs\DesktopCalendar\`（管理者権限不要。Program Files は避ける）
- 起動: `DesktopCalendar.exe` をダブルクリック。初回に「WindowsによってPCが保護されました」が出たら「詳細情報」→「実行」
- 更新: トレイの「終了」→ フォルダを新しいものに丸ごと入れ替え → 起動。予定データは別の場所にあるので消えない
- 予定データの場所: `%LOCALAPPDATA%\DesktopCalendar\`。**このフォルダは消さない**。別PCへの移行はこのフォルダをコピー
- アンインストール: 自動起動を OFF → 終了 → プログラムのフォルダを削除（予定データも消す場合だけデータフォルダを削除）

### 4.4 EXE の中での動き（既存コードで済むことの確認）

- データ保存先: `win/paths.py` が `%LOCALAPPDATA%\DesktopCalendar` を使う。EXE の隣には何も書かない（onedir のフォルダが読み取り専用の場所にあっても動く）
- アイコン: `tools/make_icon.py`（新規、計画 Task 13 のとおり: 白地・灰色の枠・上部に赤 `#D6332A` の帯、16×16 と 32×32）で作った `assets/app.ico` を、EXE のアイコンとトレイ・窓のアイコンの両方に使う。`resource_path()` は凍結時 `sys._MEIPASS/assets/app.ico` を見る。PyInstaller 6 の onedir では `_MEIPASS` = `_internal` なので spec で `assets/app.ico` を `assets` に同梱する
- 自動起動: 凍結時は `"<EXEのフルパス>"` を登録。フォルダを移動・入れ替えても、起動時に `refresh_path_if_enabled` が登録を新しいパスへ直す
- 多重起動防止: 更新中に旧版が動いていても、ミューテックスで新版は旧版を前面に出して終了する（データの二重書き込みは起きない）

### 4.5 GitHub Actions

**test.yml**（push と pull_request）
- `windows-latest` / `actions/setup-python` で 3.12
- `python -m unittest discover -s tests -t . -v`（`PYTHONPATH=src`）。Windows では Xvfb 不要
- 追加の Windows 実機テスト（`@skipUnless(sys.platform == "win32")`、Linux では skip）:
  - `NOTIFYICONDATAW` などの構造体サイズを `ctypes.sizeof` で実測（x64 期待値と一致）
  - 同じミューテックス名で `SingleInstance` を2つ作ると2つ目が False（テスト用の別名を使い、実アプリの名前は使わない）
  - 自動起動のレジストリ読み書き往復（テスト用の値名を使い、実アプリの `DesktopCalendar` 値には触れない）
  - `get_monitors()` が1つ以上の作業領域を返す
  - `TrayIcon.start()` / `stop()` が例外なく往復し、スレッドが終わる（Actions は対話デスクトップが無いことがあるため、アイコン表示そのものは問わない）
- テスト用の名前を渡せるよう、`SingleInstance`（ミューテックス名・探すトレイ窓のクラス名）、`Autostart`（値名）、`TrayIcon`（窓クラス名）にキーワード引数を足す。既定値は今の名前で、アプリの挙動は変えない [設計者判断]

**release.yml**（タグ `v*` の push と手動実行 workflow_dispatch）
1. checkout → setup-python `3.12`（3.12 系の最新パッチ。利用者のソース実行と同じ系列）→ タグと `__version__` の一致確認（手動実行時は省略。zip 名は同じく `__version__` から作る）
2. 全テスト（test.yml と同じ）
3. `pip install --require-hashes --only-binary=:all: -r packaging/requirements-build.txt`（ハッシュの合わない部品は入れない。Actions の部品も commit の SHA で固定） → `pyinstaller --workpath <一時> --distpath dist packaging/DesktopCalendar.spec`
4. **EXE 起動確認**（`packaging/smoke_test.ps1`）: `DESKTOP_CALENDAR_HOME` を一時フォルダにして `DesktopCalendar.exe` を起動 → 最大20秒待って `calendar.db`・`backup\` の当日分・`logs\app.log` ができ、ログに `start (version <版数>)` があり、プロセスが生きていることを確認 → 強制終了。もう一度起動して、ログに2回目の `start` が出て生きていること（既存 DB を開き直せる）を確認 → 強制終了。`settings.json` は窓操作や終了時に書かれるため、ここでは確認しない [設計者判断]
   - 起動確認が失敗したらリリースしない（環境のせいでも止める）。GitHub の Windows ランナーは対話デスクトップで tkinter が動く前提。動かないと分かったら設計を見直す
   - CI 機には常駐中のアプリが無いので、実際の名前のままで起動する。手元で動かすときはアプリを終了してから（README に書く）
5. `packaging/README.txt` を入れて `packaging/make_zip.py` で zip 化 → ワークフローの成果物として保存（手動実行時はここまで）
6. タグのときだけ GitHub Release を作り zip を添付（`gh release create`、`GITHUB_TOKEN`、`permissions: contents: write`）。同じタグの Release が既にあれば**失敗させる**（配布済みの zip を黙って差し替えない）。やり直しは版数を上げて新しいタグで行う [設計者判断]

## 5. 開発時の確認（手元の Windows PC）

README.md に書く:
- 準備: Python 3.12（python.org 版。tkinter 同梱）。追加ライブラリなし
- 起動: `run.pyw` をダブルクリック、または `pyw -3.12 run.pyw`
- README は日本語
- 試すときにふだんの予定と混ぜない方法: `set DESKTOP_CALENDAR_HOME=%TEMP%\dc-test` してから起動
- 自動テスト: `set PYTHONPATH=src` → `py -3.12 -m unittest discover -s tests -t . -v`
- 実機確認手順書 `docs/windows-test-checklist.md` へのリンク（既存計画 Task 12 の項目。ソース起動で全項目、EXE 版では起動・保存・再起動・自動起動・更新（フォルダ入れ替え後に予定が残る）を確認）

## 6. 検討した案

| 案 | 内容 | 判断 |
|----|------|------|
| A. onedir（フォルダ配布） | zip 展開フォルダに exe と `_internal` | **採用**（ユーザー選択） |
| B. onefile（EXE 1個） | 毎回一時フォルダに展開して起動 | 起動が遅く誤検知が多い。常駐アプリに不向き |
| ビルドPCで手動ビルド | 旧計画の `build.bat` | ビルドPCを用意しない方針のため不採用 |
| インストーラー作成 | Inno Setup 等 | 管理と配布先の手間が増える。zip で要件を満たすため作らない |

## 7. 注意点・リスク

- リポジトリは公開設定のため、Releases の zip とソースは誰でも見られる（公開リポジトリなので Actions の Windows 実行は無料枠の対象）
- コード署名なし: SmartScreen の警告が出ることがある。会社の規定で署名なし EXE が禁止なら、別途対策が必要（今回は対象外）
- PyInstaller の版を固定する（アップデートで挙動が変わらないように）。上げるときは release.yml の起動確認で検証する
- Actions の Windows には対話ログオンのデスクトップが無い場合があり、トレイ表示・前面化はそこで確かめられない → 実機確認手順書で確認する

## 8. ビルダーに任せること

- spec ファイルの細部（`excludes` で不要モジュールを外すか等）。ただし tkinter / sqlite3 / ctypes / winreg を外さないこと
- Actions のキャッシュ有無、ジョブの分け方
- `smoke_test.ps1` の待ち方の細部（上の確認内容を満たすこと）
