#!/usr/bin/env python3
"""Test logic chấm điểm bằng record giả — chạy được KHÔNG cần lab, không cần tool ngoài.

Vì sao cần: toàn bộ phần chấm (băng tải, fail-mode, drop-ratio, rig-health, adaptive-stop)
quyết định kết luận của báo cáo, nhưng chỉ lộ sai khi đã chạy lab thật — lúc đó quá muộn.

    python3 tests/test_scoring.py        # exit 0 = sạch
"""
from __future__ import annotations
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from orchestrator.metrics.origin import drop_ratio  # noqa: E402
from orchestrator.metrics.rig_health import assess  # noqa: E402
from orchestrator.ramp import AdaptiveStop, band_of, resolve_l7_ramp, resolve_pps_ramp  # noqa: E402
from orchestrator.report.render import evaluate  # noqa: E402
from orchestrator.runner import classify_fail_mode, legit_rate_for  # noqa: E402
from orchestrator.ramp import (legit_rated, mitigation_rated,  # noqa: E402
                               resolve_legit_ramp)

_FAILS: list[str] = []


def ok(case: str, got, exp) -> None:
    good = got == exp
    if not good:
        _FAILS.append(case)
    print(f"  {'PASS' if good else 'FAIL'}  {case}: {got!r} (ky vong {exp!r})")


def rec(avail, band, step, fm="graceful-throttle", ttr=5, p95=120, base=100, valid=True):
    return {"attack": {"availability_pct": avail, "legit_p95_ms": p95, "fpr_pct": None},
            "baseline": {"p95_ms": base}, "band": band, "step": step, "fail_mode": fm,
            "recovery": {"ttr_sec": ttr}, "rig": {"valid": valid}, "pass_criteria": {}}


def main() -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bands = yaml.safe_load(
        open(os.path.join(here, "scenario-defaults.yaml"), encoding="utf-8"))["pass_bands"]

    print("\n[1] band_of - xep bac vao dung bang tai")
    # band xep theo TRUC TAN CONG (mitigation = 50.000)
    ok("12500/50000", band_of(12500, 50000), "le_1x")
    ok("50000/50000 (dung cam ket)", band_of(50000, 50000), "le_1x")
    ok("62500/50000", band_of(62500, 50000), "x1_to_2x")
    ok("100000/50000", band_of(100000, 50000), "ge_2x")
    ok("sockets -> low_slow", band_of(10000, 50000, "sockets"), "low_slow")
    ok("legit_rps -> legit_only", band_of(500, 50000, "legit_rps"), "legit_only")

    print("\n[2] HAI TRUC: ramp tan cong vs ramp legit")
    T = {"dut_profile": {"mitigation_rated_rps": 50000, "legit_rated_rps": 500, "scale": 1}}
    ok("mitigation_rated", mitigation_rated(T), 50000)
    ok("legit_rated", legit_rated(T), 500)
    # scale chi co gian TRUC TAN CONG, khong dung den truc legit
    T10 = {"dut_profile": {"mitigation_rated_rps": 50000, "legit_rated_rps": 500, "scale": 10}}
    ok("scale10 -> mitigation x10", mitigation_rated(T10), 500000)
    ok("scale10 -> legit GIU NGUYEN", legit_rated(T10), 500)

    ok("ramp tan cong", resolve_l7_ramp([0.1, 0.5, 1.0, 1.25], 50000),
       [5000, 25000, 50000, 62500])
    ok("ramp legit (F1)", resolve_legit_ramp([0.5, 1.0, 1.5, 2.0], 500),
       [250, 500, 750, 1000])
    ok("giu token flood", resolve_pps_ramp([1000, "flood"], None), [1000, "flood"])

    # legit chay DUNG o tran cong bo, KHONG phai 10% truc tan cong
    ok("legit = 1.0x legit_rated", legit_rate_for(T, {"legit": {"load_multiple": 1.0}}), 500)
    ok("legit = 0.5x legit_rated", legit_rate_for(T, {"legit": {"load_multiple": 0.5}}), 250)
    ok("legit KHONG theo truc tan cong", legit_rate_for(T10, {"legit": {"load_multiple": 1.0}}), 500)

    print("\n[3] drop_ratio")
    ok("sent30000 arrived300", drop_ratio(30000, 300), 0.99)
    ok("sent=0 -> None", drop_ratio(0, 0), None)
    ok("arrived>sent -> kep 0", drop_ratio(100, 150), 0.0)

    print("\n[4] classify_fail_mode")
    ok("khoe", classify_fail_mode(99, 10, 30000, 2, [True] * 10), "ok")
    ok("fail-open (tran toi origin)", classify_fail_mode(2, 25000, 30000, 5, [False] * 10), "fail-open")
    ok("fail-close (chan ca legit)", classify_fail_mode(0, 0, 30000, 5, [False] * 10), "fail-close")
    ok("crash (khong phuc hoi)", classify_fail_mode(1, 0, 30000, None, [False] * 10), "crash")
    ok("flap", classify_fail_mode(40, 100, 30000, 5, [True, False] * 3), "flap")
    ok("graceful-throttle", classify_fail_mode(60, 5000, 30000, 3, [True] * 10), "graceful-throttle")

    print("\n[5] evaluate - cham theo BANG, khong mot nguong duy nhat")
    ok("le_1x 99.5 -> pass", evaluate(rec(99.5, "le_1x", 500), bands)["passed"], True)
    ok("le_1x 97 -> fail", evaluate(rec(97, "le_1x", 500), bands)["passed"], False)
    ok("le_1x p95 3x -> fail", evaluate(rec(99.9, "le_1x", 500, p95=300), bands)["passed"], False)
    ok("x1_2x 96 -> pass", evaluate(rec(96, "x1_to_2x", 750), bands)["passed"], True)
    # mau chot: qua tai 3x, availability 20% VAN PASS neu fail-mode graceful
    ok("ge_2x 20% graceful -> PASS", evaluate(rec(20, "ge_2x", 1500), bands)["passed"], True)
    ok("ge_2x fail-open -> fail", evaluate(rec(20, "ge_2x", 1500, fm="fail-open"), bands)["passed"], False)
    ok("ge_2x TTR60>30 -> fail", evaluate(rec(20, "ge_2x", 1500, ttr=60), bands)["passed"], False)
    ok("low_slow 10% -> fail", evaluate(rec(10, "low_slow", 10000), bands)["passed"], False)
    ok("rig invalid -> None", evaluate(rec(10, "ge_2x", 1500, valid=False), bands)["passed"], None)
    ok("khong du lieu -> None", evaluate(rec(None, "le_1x", 500), bands)["passed"], None)

    print("\n[6] rig_health - generator co phai thu pham khong")
    ok("can ephemeral port", assess(
        {"errors": ["dial tcp: connect: cannot assign requested address"],
         "requested_rate": 50, "rate_achieved": 50})["valid"], False)
    ok("probe underrun", assess(
        {"errors": [], "requested_rate": 50, "rate_achieved": 30})["valid"], False)
    ok("binh thuong", assess(
        {"errors": [], "requested_rate": 50, "rate_achieved": 50})["valid"], True)

    print("\n[7] AdaptiveStop - dung sau 2 bac gay lien tiep")
    a = AdaptiveStop(True, 2, 50)
    ok("90 -> tiep", a.feed(90), False)
    ok("10 lan1 -> tiep", a.feed(10), False)
    ok("10 lan2 -> DUNG", a.feed(10), True)

    print("\n" + "=" * 52)
    if _FAILS:
        print(f"{len(_FAILS)} FAIL: {_FAILS}")
        return 1
    print("TAT CA PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
