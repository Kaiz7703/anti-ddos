"""Bộ đếm phía ORIGIN → drop-ratio.

    drop_ratio = 1 − arrived_tại_origin / sent_tại_generator

Đây là chỉ số đo HIỆU QUẢ MITIGATION THẬT, và là nguồn dữ liệu #6 mà bộ gốc còn thiếu
(bộ gốc chỉ suy ra mitigation gián tiếp qua availability của legit).

Nguồn: endpoint /stats và /reset của common/origin/origin.go (zero dependency, urllib).
"""
from __future__ import annotations
import json
import urllib.request


class OriginCounter:
    def __init__(self, stats_url: str | None, reset_url: str | None = None,
                 timeout: float = 3.0):
        self.stats_url = stats_url
        self.reset_url = reset_url or (
            stats_url.replace("/stats", "/reset") if stats_url else None)
        self.timeout = timeout
        self.enabled = bool(stats_url)

    def _get(self, url: str, method: str = "GET") -> dict | None:
        if not url:
            return None
        try:
            req = urllib.request.Request(url, method=method)
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read().decode()
            return json.loads(body) if body.strip().startswith("{") else {}
        except Exception:
            return None

    def reset(self) -> bool:
        if not self.enabled:
            return False
        return self._get(self.reset_url, method="POST") is not None

    def snapshot(self) -> dict:
        return self._get(self.stats_url) or {}

    def arrived(self) -> int | None:
        s = self.snapshot()
        v = s.get("total")
        return int(v) if v is not None else None


def drop_ratio(sent: int | None, arrived: int | None) -> float | None:
    """1 − arrived/sent. None nếu thiếu dữ liệu. Kẹp [0,1] vì nhiễu đo có thể vượt biên."""
    if not sent or arrived is None:
        return None
    return round(max(0.0, min(1.0, 1.0 - arrived / sent)), 4)
