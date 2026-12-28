#!/usr/bin/env python3
"""Bắn một phát L7 rồi in ĐÚNG ba con số: bắn đi bao nhiêu, chạm đích bao nhiêu, rớt bao nhiêu.

Không ma trận, không ramp, không repeat, không pass/fail, không report.md.
Dùng khi chỉ cần thông đường hoặc muốn một phép đo nhanh.

    python3 common/scripts/quick-l7.py --rate 1000 --duration 15
    python3 common/scripts/quick-l7.py --rate 50000 --duration 60 --mode post
    python3 common/scripts/quick-l7.py --rate 1000 --duration 15 --dry-run

Lấy dut_url, origin_stats_url, attacker_laddr và khối `challenge` từ common/targets.yaml,
tự harvest cookie và tự gắn header trình duyệt — y hệt orchestrator, nên số đo so sánh được.

KHÔNG kiểm tra sức khoẻ backend: tự xem bằng `curl /stats` hoặc trên máy origin.
"""
from __future__ import annotations
import argparse
import io
import json
import os
import subprocess
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_COMMON = os.path.dirname(_HERE)
sys.path.insert(0, _COMMON)

import yaml  # noqa: E402

from orchestrator import browser  # noqa: E402
from orchestrator.adapters.vegeta import make_targets  # noqa: E402
from orchestrator.challenge import DEFAULT_PATTERN, harvest  # noqa: E402
from orchestrator.metrics.origin import OriginCounter, drop_ratio  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=int, required=True, help="request/giây")
    ap.add_argument("--duration", type=int, default=15, help="giây")
    ap.add_argument("--mode", default="get", choices=("get", "post", "mix"))
    ap.add_argument("--targets", default=os.path.join(_COMMON, "targets.yaml"))
    ap.add_argument("--timeout", type=int, default=2)
    ap.add_argument("--max-workers", type=int, default=60000)
    ap.add_argument("--dry-run", action="store_true", help="in lệnh rồi thoát")
    a = ap.parse_args()

    t = yaml.safe_load(io.open(a.targets, encoding="utf-8"))
    url = t["dut_url"]
    origin = OriginCounter(t.get("origin_stats_url"), t.get("origin_reset_url"))

    # 1) cookie thử thách ------------------------------------------------
    cookie = None
    ch = t.get("challenge") or {}
    if ch.get("enabled"):
        if a.dry_run:
            cookie = "D1N=<harvest-khi-chay-that>"
        else:
            r = harvest(ch.get("url") or url,
                        laddr=t.get("attacker_laddr"),
                        pattern=ch.get("cookie_regex") or DEFAULT_PATTERN,
                        insecure=bool(t.get("tls_insecure", True)))
            cookie = r.get("cookie")
            if cookie:
                print(f"cookie   : {cookie}  (nguồn: {r['source']})")
            else:
                print(f"cookie   : ⚠️  KHÔNG lấy được — {r.get('error')}")
                print("           Bắn tiếp thì mọi request sẽ dừng ở cổng thử thách.")

    # 2) chốt mốc bộ đếm origin -----------------------------------------
    a0 = 0
    if not a.dry_run and origin.enabled:
        origin.reset()
        a0 = origin.arrived() or 0

    # 3) bắn --------------------------------------------------------------
    tgt = make_targets(a.mode, url, t.get("endpoints", {}),
                       header_sets=browser.variants(cookie))
    out = os.path.join(tempfile.gettempdir(), "quick-l7.bin")
    cmd = ["vegeta", "attack", f"-targets={tgt}", f"-rate={a.rate}",
           f"-duration={a.duration}s", f"-timeout={a.timeout}s",
           f"-max-workers={a.max_workers}", f"-output={out}"]
    if url.startswith("https") and t.get("tls_insecure", True):
        cmd.append("-insecure")
    if t.get("attacker_laddr"):
        cmd.append(f"-laddr={t['attacker_laddr']}")

    print("lệnh     :", " ".join(cmd))
    if a.dry_run:
        return 0

    subprocess.run(cmd, check=False)
    rep = subprocess.run(["vegeta", "report", "-type=json", out],
                         capture_output=True, text=True, check=False)
    try:
        d = json.loads(rep.stdout)
    except json.JSONDecodeError:
        print("⚠️  không đọc được report của vegeta:", rep.stderr[:200])
        return 1
    finally:
        try:
            os.remove(out)
        except OSError:
            pass

    # 4) ba con số --------------------------------------------------------
    sent = d.get("requests")
    arrived = (origin.arrived() - a0) if (origin.enabled and origin.arrived() is not None) else None
    dr = drop_ratio(sent, arrived)
    codes = {str(k): v for k, v in (d.get("status_codes") or {}).items()}

    print()
    print(f"  bắn đi    {sent:>12,}   ({d.get('rate', 0):,.0f} rps thực, "
          f"yêu cầu {a.rate:,})")
    if arrived is None:
        print("  chạm đích          —     (chưa cấu hình origin_stats_url)")
    else:
        print(f"  chạm đích {arrived:>12,}")
        print(f"  rớt       {dr * 100:>11.1f}%" if dr is not None else "  rớt   —")
    print(f"  status    {codes}")

    # Cảnh báo quan trọng nhất: cổng thử thách trả 200, vegeta đếm là thành công.
    if arrived is not None and sent and arrived < sent * 0.05 and codes.get("200", 0) > sent * 0.5:
        print()
        print("  ⚠️  200 nhiều nhưng gần như không gì chạm origin.")
        print("      Đây là dấu hiệu KINH ĐIỂN của cổng thử thách: nó trả 200 kèm")
        print("      trang JS, vegeta đếm là thành công. Kiểm tra cookie:")
        print(f"      curl -sk -H \"Cookie: {cookie}\" {url}/health")
        print("      ra `ok` = cookie đúng, DUT chặn thật.")
        print("      ra `<script>document.cookie=` = cookie bị từ chối.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
