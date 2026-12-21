"""Truy vấn sức khoẻ nạn nhân (DUT/backend) qua Prometheus HTTP API.

Zero dependency (urllib). Nếu không cấu hình Prometheus → trả None, runner vẫn chạy
dựa vào legit probe (vegeta) cho availability, chỉ thiếu TTM/TTR chi tiết.
"""
from __future__ import annotations
import json
import urllib.parse
import urllib.request


class PrometheusClient:
    def __init__(self, cfg: dict | None):
        self.cfg = cfg or {}
        self.url = self.cfg.get("url")
        self.enabled = bool(self.url)

    def query(self, promql: str) -> float | None:
        if not self.enabled:
            return None
        q = urllib.parse.urlencode({"query": promql})
        try:
            with urllib.request.urlopen(f"{self.url}/api/v1/query?{q}", timeout=5) as r:
                data = json.loads(r.read().decode())
        except Exception:
            return None
        res = data.get("data", {}).get("result", [])
        if not res:
            return None
        try:
            return float(res[0]["value"][1])
        except (KeyError, IndexError, ValueError):
            return None

    def is_healthy(self) -> bool | None:
        """So health_query với health_up_value (mặc định 1). None nếu không cấu hình."""
        hq = self.cfg.get("health_query")
        if not (self.enabled and hq):
            return None
        val = self.query(hq)
        if val is None:
            return False
        return val >= float(self.cfg.get("health_up_value", 1))

    def snapshot_metrics(self) -> dict:
        """Trả dict {ten: gia_tri} theo cfg['metrics']."""
        out = {}
        for name, promql in (self.cfg.get("metrics") or {}).items():
            out[name] = self.query(promql)
        return out
