#!/usr/bin/env python3
"""ddos-eval-500rps — orchestrator đánh giá Anti-DDoS, calibrate theo rating của DUT.

Mặc định DRY-RUN. Phải có --live + targets.authorized=true + targets.isolated_confirmed=true
mới thực sự bắn traffic.

    python3 main.py                              # dry-run toàn bộ
    python3 main.py --scale 10                   # chạy ở mốc 10× (ghi đè targets.yaml)
    python3 main.py --only A2-post-flood
    python3 main.py --priority P0                # chỉ vector bắt buộc
    python3 main.py --live --report-format all
"""
from __future__ import annotations
import argparse
import json
import os
import sys
from datetime import datetime, timezone

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

try:
    import yaml
except ImportError:
    sys.exit("Thiếu PyYAML: pip install pyyaml")

from orchestrator.ramp import legit_rated, mitigation_rated
from orchestrator.report.export import save_reports
from orchestrator.runner import run_scenario


def _load(path: str):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _safety_gate(targets: dict, live: bool) -> None:
    if not live:
        return
    if not targets.get("authorized"):
        sys.exit("TỪ CHỐI --live: targets.authorized != true. "
                 "Chỉ chạy khi có uỷ quyền bằng văn bản.")
    if not targets.get("isolated_confirmed"):
        sys.exit("TỪ CHỐI --live: targets.isolated_confirmed != true. "
                 "Xác nhận mạng cô lập, KHÔNG route ra internet.")


def _warn_unmeasured(targets: dict) -> None:
    p = targets.get("dut_profile", {})
    miss = [k for k in ("measured_mitigation_rps", "measured_legit_rps")
            if p.get(k) is None]
    if miss:
        print("\n⚠️  CHƯA CHẠY BƯỚC 0: " + ", ".join(f"dut_profile.{k} = null" for k in miss))
        if "measured_legit_rps" in miss:
            print("   → Capacity Retention sẽ lấy MẪU SỐ từ datasheet (500 rps),")
            print("     không phải từ số đo thật ⇒ con số headline kém tin cậy.")
        if "measured_mitigation_rps" in miss:
            print("   → chưa biết DUT thật sự hấp thụ được bao nhiêu rps tấn công.")
        print("   → chạy: scripts/00-measure-ceiling.sh rồi điền vào targets.yaml\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="Orchestrator đánh giá Anti-DDoS (scale-based)")
    ap.add_argument("--scenario", default="scenario-defaults.yaml")
    ap.add_argument("--targets", default="targets.yaml")
    ap.add_argument("--live", action="store_true", help="BẮN THẬT (mặc định dry-run)")
    ap.add_argument("--scale", type=float,
                    help="nhân trục TẤN CÔNG (1 | 10 | 0.5 …). Nhận số thập phân.")
    ap.add_argument("--rated", type=int, metavar="RPS",
                    help="đặt lại mốc 1x của trục tấn công, vd --rated 40000 "
                         "⇒ 1x = 40.000 rps và cả ramp dịch theo")
    ap.add_argument("--max-rps", type=int, metavar="RPS",
                    help="TRẦN tuyệt đối: bỏ mọi bậc rps lớn hơn, vd --max-rps 30000. "
                         "Không đụng tới bậc sockets/pps.")
    ap.add_argument("--ramp", metavar="A,B,C",
                    help="ghi đè bội số ramp tấn công, vd --ramp 0.2,0.4,0.6")
    ap.add_argument("--only", help="chỉ chạy 1 vector theo id")
    ap.add_argument("--priority", help="chỉ chạy vector theo mức ưu tiên (P0/P1/P2/P3)")
    ap.add_argument("--out", default="results")
    ap.add_argument("--report-format", default="md",
                    help="md,csv,html,json hoặc all (mặc định md)")
    args = ap.parse_args()

    scenario = _load(args.scenario)
    if not scenario.get("vectors"):
        # scenario-defaults.yaml cố ý KHÔNG có `vectors:` — nó chỉ là phần dùng chung.
        # Chạy main.py trần sẽ rơi vào đây, và im lặng sinh một báo cáo RỖNG là cách
        # hỏng tệ nhất: nhìn như đã chạy xong. Nên chặn thẳng.
        sys.exit(
            f"{args.scenario}: không có `vectors:` — đây không phải kịch bản chạy được.\n"
            "Chạy một kỹ thuật thay vì gọi main.py trực tiếp:\n"
            "    ./common/run-technique.sh techniques/10-http-get-flood\n"
            "    cd techniques/10-http-get-flood && ./run.sh")
    targets = _load(args.targets)
    prof = targets.setdefault("dut_profile", {})
    if args.rated:
        prof["mitigation_rated_rps"] = args.rated
        prof["scale"] = 1
        print(f">>> --rated: mốc 1x của trục TẤN CÔNG = {args.rated} rps "
              f"(trục hợp lệ giữ nguyên {prof.get('legit_rated_rps')} rps)")
    if args.scale:
        prof["scale"] = args.scale
    if args.ramp:
        try:
            scenario["ramp_attack"] = [float(x) for x in args.ramp.split(",") if x.strip()]
        except ValueError:
            sys.exit(f"--ramp không hợp lệ: {args.ramp!r} (cần dạng 0.2,0.4,0.6)")
        print(f">>> --ramp: {scenario['ramp_attack']}")
    if args.max_rps:
        targets["_max_rps"] = args.max_rps
        print(f">>> --max-rps: bỏ mọi bậc tấn công > {args.max_rps} rps")
    dry_run = not args.live
    _safety_gate(targets, args.live)
    _warn_unmeasured(targets)

    print(">>> DRY-RUN: chỉ in lệnh, KHÔNG gửi traffic. Thêm --live để bắn thật.\n"
          if dry_run else ">>> LIVE: sẽ gửi traffic tấn công. Ctrl-C = kill-switch.\n")

    # Thu muc ket qua phai ton tai TRUOC khi chay: cac adapter ghi artifact tho
    # (vegeta report, CSV slowhttptest, summary k6, chuoi 1 Hz cua origin) vao
    # <out_dir>/raw/<o-do>/ ngay trong luc chay, khong phai sau khi xong.
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = os.path.join(args.out, f"{run_id}-scale{targets['dut_profile']['scale']}")
    os.makedirs(out_dir, exist_ok=True)

    results = run_scenario(scenario, targets, dry_run=dry_run,
                           only=args.only, priority=args.priority,
                           log_root=out_dir)

    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    meta = {
        "generated_at": run_id, "dry_run": dry_run, "dut": targets.get("dut"),
        "rated_effective": mitigation_rated(targets),       # tương thích ngược
        "mitigation_rated_rps": mitigation_rated(targets),
        "legit_rated_rps": legit_rated(targets),
        "scale": targets["dut_profile"]["scale"],
        "workload": targets.get("workload"),
        "pass_bands": scenario.get("pass_bands", {}),
        "categories": scenario.get("categories", []),
        "ramp_attack": scenario.get("ramp_attack", []),
        "legit_cfg": scenario.get("legit", {}),
        "dwell_sec": targets.get("dwell_sec"),
        "repeat": scenario.get("repeat"),
        "lab": targets.get("lab", {}),
        "targets": targets,
    }
    formats = [s.strip().lower() for s in args.report_format.split(",") if s.strip()]
    written = save_reports(results, meta, out_dir, formats)

    print(f"\n>>> Xong. {len(results)} bản ghi.")
    print(f">>> results.json tại: {out_dir}")
    for p in written:
        print(f">>> report: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
