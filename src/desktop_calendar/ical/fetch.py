"""iCal の取得（https の GET だけ）。URL はログにも例外にも出さない。"""
from __future__ import annotations

import http.client
import urllib.error
import urllib.request

DEFAULT_TIMEOUT = 30
DEFAULT_LIMIT = 20 * 1024 * 1024


class FetchError(Exception):
    """kind: "http" | "network" | "too_large" | "decode"。メッセージにURLは含めない。"""

    def __init__(self, kind: str, status: int | None = None):
        super().__init__(kind if status is None else f"{kind} {status}")
        self.kind = kind
        self.status = status


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl[:8].lower() != "https://":
            raise urllib.error.URLError("redirect to non-https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_text(url: str, *, opener=None, timeout: float = DEFAULT_TIMEOUT,
               limit: int = DEFAULT_LIMIT) -> str:
    if not url[:8].lower() == "https://":
        raise ValueError("https:// のURLだけ取得できます")
    if opener is None:
        opener = urllib.request.build_opener(_HttpsOnlyRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "DesktopCalendar"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = resp.read(limit + 1)
    except urllib.error.HTTPError as exc:  # URLError より先
        raise FetchError("http", exc.code) from None
    except (OSError, ValueError, http.client.HTTPException):  # URLError・timeout・接続切断など（文面は使わない）
        raise FetchError("network") from None
    if len(data) > limit:
        raise FetchError("too_large")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FetchError("decode") from None
