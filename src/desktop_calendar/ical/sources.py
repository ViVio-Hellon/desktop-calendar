"""予定の取り込み元（Google・iCloud）の一覧。取得の流れはどちらも同じ。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Source:
    key: str                  # 画面・命令の識別子
    label: str                # 「Googleカレンダー」など
    origin: str               # events.origin の値
    url_file: str             # データフォルダに置く暗号化したURLのファイル名
    prefix: str               # 予定一覧の行の印
    allowed_host_suffix: str  # "." で始まれば末尾一致、そうでなければ完全一致
    help_text: str
    key_prefix: str = ""      # source_key の頭（UNIQUE を取り込み元ごとに分ける）
    state_suffix: str = ""    # sync_state のキーの末尾

    @property
    def last_fetch_key(self) -> str:
        return "last_fetch" + self.state_suffix

    @property
    def last_result_key(self) -> str:
        return "last_result" + self.state_suffix

    @property
    def settings_command(self) -> str:
        return "ical_settings" if self.key == "google" else f"{self.key}_settings"

    @property
    def detail_notice(self) -> str:
        name = self.label.replace("カレンダー", " カレンダー")
        return f"この予定は {name}で編集してください"

    def host_ok(self, host: str) -> bool:
        host = (host or "").lower()
        if self.allowed_host_suffix.startswith("."):
            return host.endswith(self.allowed_host_suffix)
        return host == self.allowed_host_suffix


GOOGLE = Source(
    key="google", label="Googleカレンダー", origin="google", url_file="google_ical.bin",
    prefix="G", allowed_host_suffix="calendar.google.com",
    help_text=("Googleカレンダー → 歯車 →［設定］→ 自分のカレンダー →"
               "［カレンダーの統合］→［iCal 形式の非公開アドレス］をコピーして貼り付けてください"))

ICLOUD = Source(
    key="icloud", label="iCloudカレンダー", origin="icloud", url_file="icloud_ical.bin",
    prefix="i", allowed_host_suffix=".icloud.com",
    help_text=("iPhone の［カレンダー］→ カレンダー名の ⓘ →［公開カレンダー］をオン →"
               "［リンクを共有］でコピーしたアドレス、または iCloud.com のカレンダーで共有 →"
               "［公開カレンダー］のリンクを貼り付けてください"),
    key_prefix="icloud:", state_suffix="_icloud")

SOURCES: tuple[Source, ...] = (GOOGLE, ICLOUD)


def by_origin(origin: str) -> Source | None:
    return next((s for s in SOURCES if s.origin == origin), None)


def by_command(cmd: str) -> Source | None:
    return next((s for s in SOURCES if s.settings_command == cmd), None)


def url_path(paths, source: Source) -> Path:
    return Path(paths.data) / source.url_file


def normalize_url(url: str) -> str:
    """前後の空白を除き、webcal:// を https:// に直す（iCloud は webcal で渡される）。"""
    url = url.strip()
    if url[:9].lower() == "webcal://":
        return "https://" + url[9:]
    return url
