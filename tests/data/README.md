# 照合データ

- `syukujitsu.csv`: 内閣府「国民の祝日について」の祝日一覧
  (https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv)
- 取得日: 2026-12-07
- 加工: 文字コードを CP932 から UTF-8 に変換し、改行の CR を除いたのみ（全行を保持、内容は無加工）
- 用途: `tests/test_holiday_csv.py` で `core/holiday.py` の判定を照合する
