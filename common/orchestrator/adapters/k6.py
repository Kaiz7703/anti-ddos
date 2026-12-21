"""Adapter k6 — LEGIT FLEET (không phải attacker).

Vì sao k6 cho legit mà vegeta cho attack: chất lượng test False-Positive = legit trông
"người" tới đâu. vegeta phẳng (1 nguồn, 1 URL, không think-time/session) là **proxy yếu**
→ bị chặn CHƯA CHẮC là FP, vì nó vốn trông như bot. k6 có think-time, session, đa UA.

⚠️ RÀNG BUỘC RAM: VU = rps × think_time × 1,5; mỗi VU ≈ 3 MB.
   500 rps × think 1s → 750 VU ≈ 2,3 GB · think 2s → 1.500 VU ≈ 4,5 GB.
   MAX_VUS chặn trần để k6 không OOM TRƯỚC DUT (số đo sẽ thành rác).
   50 rps × 4s  =   200 VU ≈ 0,6 GB  ✅
  500 rps × 4s  = 2.000 VU ≈   6 GB  ⚠️ cần node 8GB
  5k  rps × 4s  = 20.000 VU ≈  60 GB ❌ bất khả thi
→ legit chạy ĐÚNG ở legit_rated_rps (500) — xem techniques/00-legit-baseline/README.md.
"""
from __future__ import annotations
import json
import os
import shlex
import subprocess
import tempfile

from .base import ToolAdapter

_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "legit", "fleet.js")


class K6Adapter(ToolAdapter):
    name = "k6"
    license = "AGPL-3.0"   # chạy subprocess riêng → mere aggregation, không nhiễm

    def preflight(self) -> None:
        if not self._has_binary("k6"):
            raise RuntimeError("k6 chưa cài (https://k6.io/docs/get-started/installation/)")
        if not os.path.exists(_SCRIPT):
            raise RuntimeError(f"thiếu script legit fleet: {_SCRIPT}")

    def build_cmd(self, target: str, params: dict) -> str:
        rate = int(params.get("rate", 500))
        dwell = int(params.get("dwell_sec", 60))
        think = float(params.get("think_time_sec", 1))
        max_vus = int(params.get("max_vus", 0) or 0)
        out = os.path.join(tempfile.gettempdir(), f"k6_{os.getpid()}.json")
        self._summary = out
        return (
            f"k6 run --quiet --summary-export={shlex.quote(out)} "
            f"-e BASE_URL={shlex.quote(target)} "
            f"-e RATE={rate} -e DURATION={dwell}s -e THINK={think} "
            f"-e POST_PCT={int(params.get('post_pct', 30))} "
            f"-e MAX_VUS={max_vus} "
            f"{shlex.quote(_SCRIPT)}"
        )

    def run_blocking(self, target: str, params: dict) -> dict:
        cmd = self.build_cmd(target, params)
        self._last_cmd = cmd
        if self.dry_run:
            print(f"  [DRY-RUN] legit-fleet: {cmd}")
            return {"dry_run": True, "requested_rate": int(params.get("rate", 50))}

        subprocess.run(shlex.split(cmd), check=False)
        try:
            with open(self._summary, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, json.JSONDecodeError):
            return {"error": "parse k6 summary fail"}

        m = d.get("metrics", {})
        reqs = m.get("http_reqs", {}).get("count", 0)
        failed = m.get("http_req_failed", {}).get("value", 0)
        dur = m.get("http_req_duration", {})
        blocked = m.get("legit_blocked", {}).get("count", 0)
        return {
            "availability_pct": round((1 - failed) * 100, 2),
            "p95_ms": round(dur.get("p(95)", 0), 1),
            "mean_ms": round(dur.get("avg", 0), 1),
            "requests": reqs,
            "requested_rate": int(params.get("rate", 50)),
            "rate_achieved": round(m.get("http_reqs", {}).get("rate", 0), 1),
            "blocked": blocked,
            "fpr_pct": round(blocked / reqs * 100, 3) if reqs else None,
            "status_breakdown": {
                k: m.get(k, {}).get("count", 0)
                for k in ("legit_403", "legit_429", "legit_503", "legit_timeout")
            },
        }
