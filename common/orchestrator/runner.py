"""Runner — điều phối ma trận vector × spoof × bậc × repeat.

Khác bộ gốc:
  1. Ramp theo BỘI SỐ của rated_effective (ramp.py), không phải pps tuyệt đối.
  2. Chạy ĐƯỢC NHIỀU ADAPTER SONG SONG (E1 multi-vector) — bộ gốc chỉ 1 adapter/ô.
  3. Có pattern pulse-wave (E2) — bật/tắt tấn công trong lúc legit vẫn chạy.
  4. Đo drop-ratio từ bộ đếm origin (nguồn #6 bộ gốc thiếu).
  5. Guard rig-health: ô đo tự đánh dấu vô hiệu khi generator mới là thủ phạm.
  6. Chấm theo BĂNG TẢI, không một ngưỡng duy nhất.
"""
from __future__ import annotations
import os
import threading
import time
from datetime import datetime, timezone

from .adapters.hping3 import Hping3Adapter
from .adapters.k6 import K6Adapter
from .adapters.scapy_gen import ScapyAdapter
from .adapters.slow_py import SlowPyAdapter
from .adapters.slowhttptest import SlowHttpTestAdapter
from .adapters.vegeta import VegetaAdapter
from .killswitch import KillSwitch
from .metrics.collector import VictimSampler, measure_recovery
from .metrics.origin import OriginCounter, drop_ratio
from .challenge import DEFAULT_PATTERN, harvest
from .metrics.origin_sampler import OriginSampler
from .metrics.prometheus import PrometheusClient
from .metrics.rig_health import assess
from .metrics.sender import sample_tx
from .ramp import (AdaptiveStop, band_of, expand_spoof_matrix, legit_rated,
                   mitigation_rated, resolve_legit_ramp,
                   resolve_l7_ramp, resolve_pps_ramp)

_ADAPTERS = {
    "hping3": Hping3Adapter,
    "vegeta": VegetaAdapter,
    "slowhttptest": SlowHttpTestAdapter,
    "slow_py": SlowPyAdapter,
    "scapy": ScapyAdapter,
    "k6": K6Adapter,
}


# L7 adapter cần URL có scheme; L3/L4 adapter cần IP trần.
_L7_TOOLS = ("vegeta", "slowhttptest", "slow_py", "k6")

# NO_LEGIT=1 → bỏ hẳn traffic hợp lệ (baseline + probe mỗi ô). Dùng cho lượt chạy
# đầu: không cần cài k6, chỉ đo xem tấn công lọt qua DUT bao nhiêu (origin /stats).
# ĐÁNH ĐỔI: không có availability ⇒ không có Capacity Retention, không có pass/fail
# theo pass_bands, fail_mode = "unknown". Chỉ dùng để thông đường, không ra số báo cáo.
_NO_LEGIT = os.environ.get("NO_LEGIT", "").strip() not in ("", "0", "false", "no")

# NO_RESET=1 → KHONG goi /reset cua origin truoc moi o do. Bat buoc khi chay
# NHIEU MAY generator cung luc: moi lan mot may reset la no xoa sach bo dem cua
# cac may khac dang do do.
# An toan vi phep do von da la HIEU SO: a0 chup truoc khi ban, arrived = a1 - a0.
# /reset chi la lop lam sach cho de doc, khong phai co so cua phep tinh.
# LUU Y: voi nhieu may, a1-a0 cua MOI may deu bang TONG cua tat ca cac may,
# khong phai phan rieng cua may do. Muon tach rieng thi phan endpoint (xem
# README) hoac dem theo header o origin.
_NO_RESET = os.environ.get("NO_RESET", "").strip() not in ("", "0", "false", "no")


def target_for(tool: str, targets: dict) -> str:
    """vegeta/slowhttptest/k6 -> 'http://10.99.1.10'; hping3/scapy -> '10.99.1.10'."""
    return targets["dut_url"] if tool in _L7_TOOLS else targets["dut"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_adapter(tool: str, dry_run: bool):
    if tool not in _ADAPTERS:
        raise ValueError(f"tool '{tool}' chưa có adapter")
    return _ADAPTERS[tool](dry_run=dry_run)


def legit_rate_for(targets: dict, scenario: dict) -> int:
    """Tải legit chạy kèm = bội số của `legit_rated_rps` — KHÔNG phải % của trục tấn công.

    Bộ cũ dùng `min(10% × rated, 500)` vì chỉ có MỘT con số rating và legit chỉ là
    probe thụ động. Nay DUT công bố riêng trần legit (500 rps), nên legit phải chạy
    ĐÚNG ở trần đó: đấy chính là cam kết đang được kiểm chứng.

      load_multiple = 1.0  → legit 500 rps  (mặc định: ép đúng mức cam kết)
      load_multiple = 0.5  → legit 250 rps  (nhẹ hơn, nếu N2 thiếu RAM cho k6 VU)
    """
    cfg = scenario.get("legit") or {}
    base = legit_rated(targets)
    mult = float(cfg.get("load_multiple", 1.0))
    cap = int(cfg.get("cap_rps", 0) or 0)
    rate = max(10, int(round(base * mult)))
    return min(rate, cap) if cap else rate


# --------------------------------------------------------------------------- steps
def _cap(steps: list, targets: dict) -> list:
    """Áp --max-rps: bỏ bậc vượt trần. CHỈ cho đơn vị rps — sockets/pps không liên quan.

    Giữ lại ít nhất 1 bậc để vector không biến mất im lặng khi trần đặt quá thấp.
    """
    mx = targets.get("_max_rps")
    if not mx:
        return steps
    mx = int(mx)
    nums = [s for s in steps if isinstance(s, int)]
    kept = [s for s in nums if s <= mx]
    if not kept and nums:
        # Mọi bậc đều vượt trần (vd E2 chỉ có DUY NHẤT một bậc 62.500 rps).
        # KẸP xuống trần, không giữ nguyên: giữ nguyên nghĩa là phớt lờ --max-rps
        # và vector đó vẫn bắn quá trần link.
        kept = [mx]
        print(f"  [--max-rps] mọi bậc đều > {mx} rps → KẸP xuống {mx} rps")
    elif len(kept) < len(nums):
        print(f"  [--max-rps] bỏ {len(nums) - len(kept)} bậc > {mx} rps")
    return kept


def steps_of(vcfg: dict, scenario: dict, targets: dict, rated: int) -> tuple[list, str]:
    # Trục LEGIT (F1): ramp tải hợp lệ khi KHÔNG tấn công → đo trần legit sạch,
    # tức mẫu số của Capacity Retention. Đơn vị riêng để không lẫn với trục tấn công.
    if vcfg.get("ramp_legit"):
        return resolve_legit_ramp(vcfg["ramp_legit"], legit_rated(targets)), "legit_rps"
    if vcfg.get("ramp") == "multiple_of_rated":
        # ramp_multiples riêng của vector ghi đè ramp chung — cần cho các vector
        # bị trần LINK chặn sớm hơn (A2 POST: byte/request lớn hơn GET nhiều lần).
        mult = (vcfg.get("ramp_multiples")
                or scenario.get("ramp_attack")
                or scenario.get("ramp_l7", [1.0]))
        return _cap(resolve_l7_ramp(mult, rated), targets), "rps"
    if vcfg.get("ramp_sockets"):
        return [int(s) for s in vcfg["ramp_sockets"]], "sockets"
    if vcfg.get("ramp_pps"):
        return resolve_pps_ramp(vcfg["ramp_pps"], targets.get("nic_ceiling_pps")), "pps"
    if vcfg.get("rate_multiple"):
        return _cap([max(1, int(float(vcfg["rate_multiple"]) * rated))], targets), "rps"
    if vcfg.get("tools"):
        # E1 multi-vector: mỗi tool có step_multiple riêng. Lấy bội số LỚN NHẤT làm
        # cường độ đại diện của ô, để ô được xếp đúng BĂNG (trước đây unit="none"
        # ⇒ rơi hết vào ge_2x và bị chấm bằng tiêu chí quá dễ).
        mults = [float(t["step_multiple"]) for t in vcfg["tools"] if "step_multiple" in t]
        if mults:
            return _cap([max(1, int(max(mults) * rated))], targets), "rps"
    return [0], "none"


def _challenge_cookie(targets: dict, dry_run: bool) -> str | None:
    """Bóc cookie thử thách trước mỗi ô đo. None = cổng không bật, hoặc bóc hỏng.

    Bóc hỏng GIỮA đợt là DỮ LIỆU, không phải lỗi: nó nói cổng phát hành đã gãy
    dưới tải. Vì vậy ở đây chỉ in cảnh báo rồi chạy tiếp, để ô đo ghi lại hậu quả.
    """
    cfg = targets.get("challenge") or {}
    if not cfg.get("enabled"):
        return None
    if dry_run:
        # DRY-RUN không được phát traffic, kể cả 1 request harvest. Trả chuỗi giả
        # để lệnh in ra có ĐÚNG hình dạng sẽ chạy thật (có dòng Cookie).
        return "D1N=<harvest-khi-chay-that>"

    r = harvest(cfg.get("url") or targets.get("dut_url"),
                laddr=targets.get("attacker_laddr"),
                pattern=cfg.get("cookie_regex") or DEFAULT_PATTERN,
                insecure=bool(targets.get("tls_insecure", True)))
    if r.get("cookie"):
        print(f"  [cookie] {r['cookie']}  (nguồn: {r['source']})")
    else:
        print(f"  [cookie] ⚠️  KHÔNG lấy được — {r.get('error')}")
    return r.get("cookie")


def _attack_params(vcfg: dict, targets: dict, step, dwell: int, spoof: str | None,
                   cookie: str | None = None) -> dict:
    p = dict(vcfg.get("params") or {})
    p.update({
        "step": step,
        "dwell_sec": dwell,
        "endpoints": targets.get("endpoints", {}),
        "timeout_sec": targets.get("vegeta_timeout_sec", 2),
        "max_workers": targets.get("vegeta_max_workers", 30000),
        "laddr": targets.get("attacker_laddr"),
        "tls_insecure": bool(targets.get("tls_insecure", True)),
    })
    if cookie:
        p["cookie"] = cookie
    if spoof is not None:
        p.setdefault("spoof", spoof)
    return p


# --------------------------------------------------------------------------- fail-mode
def classify_fail_mode(availability, arrived, sent, ttr, health_series) -> str:
    """graceful-throttle | fail-open | fail-close | crash | flap | ok"""
    if availability is None:
        return "unknown"
    if availability >= 95:
        return "ok"
    if health_series:
        flips = sum(1 for a, b in zip(health_series, health_series[1:]) if a != b)
        if flips >= 4:
            return "flap"
    if ttr is None and availability < 5:
        return "crash"
    if sent and arrived is not None and arrived > sent * 0.5:
        return "fail-open"          # tấn công tràn qua DUT tới tận origin
    if availability < 5 and (arrived or 0) == 0:
        return "fail-close"         # DUT chặn sạch, kể cả legit
    return "graceful-throttle"


# --------------------------------------------------------------------------- scenario
def run_scenario(scenario: dict, targets: dict, dry_run: bool = True,
                 only: str | None = None, priority: str | None = None,
                 log_root: str | None = None) -> list:
    rated = mitigation_rated(targets)          # trục TẤN CÔNG
    legit_cap = legit_rated(targets)           # trục HỢP LỆ
    legit_rate = legit_rate_for(targets, scenario)

    prom = PrometheusClient(None if dry_run else targets.get("prometheus"))
    origin = OriginCounter(None if dry_run else targets.get("origin_stats_url"),
                           targets.get("origin_reset_url"))
    ks = KillSwitch(hard_cmd=targets.get("hard_killswitch_cmd", ""))
    ks.install_signal_handlers()

    legit_tool = (scenario.get("legit") or {}).get("tool", "k6")
    legit = make_adapter(legit_tool, dry_run)
    if not dry_run and not legit.preflight_soft():
        print(f"  [cảnh báo] {legit_tool} không có → fallback vegeta probe "
              f"(FPR sẽ là proxy yếu, xem k6.py)")
        legit = VegetaAdapter(dry_run=dry_run)

    sc = targets["dut_profile"].get("scale", 1)
    print(f"\n{'='*66}")
    print(f" HAI TRỤC ĐỘC LẬP")
    print(f"   tấn công (mitigation) : {rated} rps   ← ramp bám trục này")
    print(f"                           (datasheet "
          f"{targets['dut_profile'].get('mitigation_rated_rps')} × scale {sc})")
    print(f"   hợp lệ   (throughput) : {legit_cap} rps   ← mẫu số Capacity Retention")
    print(f" legit chạy kèm  : {legit_rate} rps qua {legit.name}")
    print(f" câu hỏi         : ở X × {rated} rps tấn công, còn phục vụ được")
    print(f"                   bao nhiêu trong {legit_cap} rps hợp lệ?")
    print(f" chế độ          : {'DRY-RUN' if dry_run else 'LIVE'}")
    print(f"{'='*66}")

    results = []
    for vcfg in scenario.get("vectors", []):
        if not vcfg.get("enabled", True):
            continue
        if only and vcfg["id"] != only:
            continue
        if priority and vcfg.get("priority") != priority:
            continue
        print(f"\n===== {vcfg['id']} [{vcfg.get('priority','?')}] "
              f"({vcfg.get('tool') or 'multi'}) =====")
        results.extend(_run_vector(vcfg, scenario, targets, rated, legit, legit_rate,
                                   prom, origin, ks, dry_run, log_root))
    return results


def _run_vector(vcfg, scenario, targets, rated, legit, legit_rate,
                prom, origin, ks, dry_run, log_root=None) -> list:
    dwell = int(vcfg.get("dwell_sec", targets.get("dwell_sec", 60)))
    steps, unit = steps_of(vcfg, scenario, targets, rated)
    spoofs = expand_spoof_matrix(vcfg.get("spoof_matrix", [None]))
    repeat = int(vcfg.get("repeat", scenario.get("repeat", 3)))
    astop_cfg = scenario.get("adaptive_stop", {})

    # BASELINE một lần cho mỗi vector (legit khi KHÔNG tấn công)
    if _NO_LEGIT:
        print("  [baseline] BỎ QUA (NO_LEGIT=1)")
        baseline = {"skipped": "NO_LEGIT=1"}
    else:
        print("  [baseline] legit không tấn công…")
        # Baseline PHẢI mang cookie y như các ô đo. Thiếu nó thì mọi request
        # baseline dừng ở cổng thử thách: cổng trả 200 + trang JS ~177 byte,
        # không chạm origin. Hệ quả là p95 baseline thấp giả tạo => p95_inflation
        # của MỌI ô đo bị thổi phồng, và tử số của Capacity Retention lấy từ một
        # phép đo không hợp lệ.
        baseline_cookie = _challenge_cookie(targets, dry_run)
        baseline = legit.run_blocking(
            targets["dut_url"],
            {"rate": legit_rate, "dwell_sec": min(dwell, 15),
             "think_time_sec": (scenario.get("legit") or {}).get("think_time_sec", 1),
             "max_vus": (scenario.get("legit") or {}).get("max_vus", 0),
             "endpoints": targets.get("endpoints", {}),
             "cookie": baseline_cookie,
             "laddr": targets.get("attacker_laddr"),
             "tls_insecure": bool(targets.get("tls_insecure", True))})

    out = []
    for spoof in spoofs:
        astop = AdaptiveStop(astop_cfg.get("enabled", True),
                             astop_cfg.get("stop_after_failed_steps", 2),
                             astop_cfg.get("availability_threshold_pct", 50))
        for step in steps:
            avails = []
            for rep in range(1, repeat + 1):
                rec = _run_cell(vcfg, targets, rated, legit, legit_rate, prom, origin,
                                ks, dry_run, spoof, step, unit, rep, baseline, dwell,
                                scenario, log_root)
                out.append(rec)
                avails.append(rec["attack"]["availability_pct"])
            med = next((a for a in avails if a is not None), None)
            if astop.feed(med):
                print(f"  [adaptive-stop] availability sập "
                      f"{astop_cfg.get('stop_after_failed_steps',2)} bậc liên tiếp "
                      f"→ dừng ramp (tải thêm không cho thêm thông tin)")
                break
    return out


def _run_cell(vcfg, targets, rated, legit, legit_rate, prom, origin, ks, dry_run,
              spoof, step, unit, rep, baseline, dwell, scenario, log_root=None) -> dict:
    label = f"{step}{unit}" if unit != "none" else "n/a"
    print(f"  [ô] {vcfg['id']} spoof={spoof} step={label} rep={rep}")

    # Thu muc artifact RIENG cho o do nay. Chung thu muc thi o sau de len o truoc
    # va khong ai truy nguoc duoc con so trong bao cao ve file goc da sinh ra no.
    cell_dir = None
    if log_root and not dry_run:
        cell_dir = os.path.join(log_root, "raw",
                                f"{vcfg['id']}-{step}{unit}-rep{rep}".replace("/", "_"))
        try:
            os.makedirs(cell_dir, exist_ok=True)
        except OSError:
            cell_dir = None

    # F1 (ramp_legit): bậc CHÍNH LÀ tải legit, không có tấn công kèm theo.
    # Mọi vector khác: legit chạy ở mức cố định = trần legit công bố.
    cell_legit_rate = int(step) if unit == "legit_rps" else legit_rate

    # heartbeat trước khi bắn
    if prom.cfg.get("health_query") and prom.is_healthy() is False:
        ks.trip("backend không healthy TRƯỚC khi bắn (dừng an toàn)")

    if _NO_RESET:
        if origin.enabled:
            print("  [origin] KHÔNG reset (NO_RESET=1) — đo bằng hiệu số a1−a0.")
            print("           Nhiều máy chạy cùng lúc: số này là TỔNG của mọi máy.")
    else:
        origin.reset()
    a0 = origin.arrived() or 0

    # Cookie thử thách: lấy MỚI mỗi ô đo. Vừa để chắc chắn còn hạn, vừa để
    # phát hiện lúc cổng phát hành gãy — đó là một dạng fail-mode riêng.
    cookie = _challenge_cookie(targets, dry_run)

    # ---- dựng (nhiều) adapter tấn công ----
    attacks: list = []
    if vcfg.get("tools"):                       # E1 multi-vector → chạy SONG SONG
        for sub in vcfg["tools"]:
            a = make_adapter(sub["tool"], dry_run)
            sub_step = (int(float(sub["step_multiple"]) * rated)
                        if "step_multiple" in sub else sub.get("step_pps", "flood"))
            attacks.append((a, _attack_params({"params": sub.get("params")}, targets,
                                              sub_step, dwell, spoof, cookie)))
    elif vcfg.get("tool") not in (None, "none"):
        a = make_adapter(vcfg["tool"], dry_run)
        attacks.append((a, _attack_params(vcfg, targets, step, dwell, spoof, cookie)))

    for a, _ in attacks:
        a.set_log_dir(cell_dir)
    legit.set_log_dir(cell_dir)

    if not dry_run:
        for a, _ in attacks:
            a.preflight()

    sampler = None
    if not dry_run and prom.enabled and prom.cfg.get("health_query"):
        sampler = VictimSampler(prom)

    # Chuoi 1 Hz tu origin. Chay ke ca khi KHONG co Prometheus — day la nguon duy
    # nhat cho dien bien theo thoi gian khi lab chay che do khong-Docker.
    osampler = OriginSampler(origin) if (not dry_run and origin.enabled) else None

    tx: dict = {}
    iface = targets.get("attacker_iface")

    def _tx():
        tx.update(sample_tx(iface, window_sec=min(10.0, max(1, dwell - 1))))

    t_start = _now()
    pattern = vcfg.get("pattern")
    pulse_stop = threading.Event()

    def _pulse():                                # E2 pulse wave
        for _ in range(int(pattern.get("cycles", 3))):
            if pulse_stop.is_set():
                return
            for a, p in attacks:
                a.start(target_for(a.name, targets), p)
            # wait() tra True NGAY khi bi dung. time.sleep() truoc day ngu cho het
            # on_sec roi moi nhan ra, nen Ctrl-C giua pha BAT phai cho toi 10s moi
            # tat duoc tai. finally bao dam adapter luon dung du wait co nem loi.
            try:
                stopped = pulse_stop.wait(int(pattern.get("on_sec", 10)))
            finally:
                for a, _ in attacks:
                    a.stop()
            if stopped or pulse_stop.wait(int(pattern.get("off_sec", 10))):
                return

    pulse_thread = None
    # Kill-switch phai nam adapter o CA HAI nhanh. Truoc day chi nhanh else dang
    # ky, nen Ctrl-C giua luc pulse wave dang chay se thoat tien trinh Python ma
    # DE LAI vegeta chay mo coi — dung ky thuat co cuong do cao nhat trong bo.
    # Teardown o cuoi _run_cell da goi ks.unregister() cho moi adapter, chung to
    # viec thieu register o day la sot chu khong phai co y.
    for a, _p in attacks:
        ks.register(a)
    if pattern and attacks:
        pulse_thread = threading.Thread(target=_pulse, daemon=True)
        pulse_thread.start()
    else:
        for a, p in attacks:
            a.start(target_for(a.name, targets), p)

    if sampler:
        sampler.start()
    if osampler:
        osampler.start()
    tx_thread = None
    if not dry_run and iface:
        tx_thread = threading.Thread(target=_tx, daemon=True)
        tx_thread.start()

    # ---- ĐO: legit probe blocking = khung thời gian của ô ----
    # NO_LEGIT=1: chạy tấn công trần, không cần k6. Mất availability/FPR/Capacity
    # Retention; còn lại arrived/sent từ /stats của origin ⇒ vẫn trả lời được
    # "bao nhiêu request tấn công lọt qua DUT". Probe chính là thứ giữ nhịp cho ô
    # đo, nên bỏ nó thì phải tự ngủ đủ dwell, nếu không tấn công vừa bật đã tắt.
    if _NO_LEGIT:
        probe = {"skipped": "NO_LEGIT=1"}
        if not dry_run:
            time.sleep(dwell)
    else:
        probe = legit.run_blocking(
            targets["dut_url"],
            {"rate": cell_legit_rate, "dwell_sec": dwell,
             "think_time_sec": (scenario.get("legit") or {}).get("think_time_sec", 1),
             "max_vus": (scenario.get("legit") or {}).get("max_vus", 0),
             "post_pct": (targets.get("workload") or {}).get("post_pct", 30),
             "endpoints": targets.get("endpoints", {}),
             # Probe cũng phải mang cookie: k6 KHÔNG chạy JS, vegeta không có jar.
             # Thiếu nó thì availability đọc ra 0% bất kể có tấn công hay không.
             "cookie": cookie,
             "laddr": targets.get("attacker_laddr"),
             "tls_insecure": bool(targets.get("tls_insecure", True))})

    if tx_thread:
        tx_thread.join(timeout=12)
    pulse_stop.set()
    for a, _ in attacks:
        a.stop()
        ks.unregister(a)
    if pulse_thread:
        pulse_thread.join(timeout=5)

    # ---- thu hoach log: DUNG sampler truoc khi cho TTR (neu khong se lay mau them 120s) ----
    origin_series = None
    if osampler:
        osampler.stop()
        osampler.join(timeout=3)
        origin_series = osampler.summary()
        if cell_dir:
            try:
                with open(os.path.join(cell_dir, "origin-1hz.csv"),
                          "w", encoding="utf-8", newline="") as f:
                    f.write(osampler.to_csv())
            except OSError:
                pass

    # collect() CHI goi MOT lan: no tong hop roi XOA file .bin cua vegeta,
    # goi lan hai se khong con gi de doc.
    collected = [a.collect() for a, _ in attacks]
    attack_log = [c["attack_report"] for c in collected if c.get("attack_report")]
    _rates = [r.get("rate_achieved") for r in attack_log
              if isinstance(r, dict) and r.get("rate_achieved") is not None]
    _reqs = [r.get("requests") for r in attack_log
             if isinstance(r, dict) and r.get("requests") is not None]
    attack_rate = round(sum(_rates), 1) if _rates else None
    attack_sent = sum(_reqs) if _reqs else None

    ttm = None
    series = []
    if sampler:
        sampler.stop()
        sampler.join(timeout=2)
        ttm = sampler.ttm_sec()
        series = [h for _, h in sampler.series]

    ttr = None if dry_run else measure_recovery(
        prom, timeout_sec=int(targets.get("recovery_timeout_sec", 120)))

    # ---- drop-ratio: CHỈ có nghĩa với vector L7 (origin đếm HTTP request, không đếm gói) ----
    arrived = (origin.arrived() or 0) - a0 if origin.enabled else None
    _l7 = unit in ("rps", "legit_rps")          # origin đếm HTTP request, không đếm gói
    sent_assumed = step * dwell if _l7 else None
    # Uu tien so ĐO ĐƯỢC tu bao cao vegeta; chi suy dien khi khong co log.
    sent = attack_sent if attack_sent is not None else sent_assumed
    dr = drop_ratio(sent, arrived) if _l7 else None

    # attack_rate la rate THUC cua tan cong (tu vegeta report). Truoc day cho nay
    # nhan nham `rate_achieved` cua probe LEGIT (~500) roi so voi step (vd 50.000)
    # => co RIG-SATURATED gan sai len MOI o do rps. None thi assess() bo qua nhanh do.
    health = assess(probe, (step if _l7 else None), attack_rate, arrived)
    fail_mode = classify_fail_mode(probe.get("availability_pct"), arrived, sent, ttr, series)

    return {
        "vector_id": vcfg["id"],
        "challenge_cookie": cookie,
        "category": vcfg.get("category"),
        "group": vcfg.get("group"),
        "priority": vcfg.get("priority"),
        "tool": vcfg.get("tool") or "multi",
        "spoof": spoof,
        "step": step,
        "unit": unit,
        "band": band_of(step, rated, unit),
        "rated_effective": rated,              # = mitigation_rated (trục tấn công)
        "mitigation_rated_rps": rated,
        "legit_rated_rps": legit_rated(targets),
        "legit_rate_offered": cell_legit_rate,
        "repeat": rep,
        "t_start": t_start,
        "baseline": baseline,
        "attack": {
            "availability_pct": probe.get("availability_pct"),
            "legit_p95_ms": probe.get("p95_ms"),
            "legit_requests": probe.get("requests"),
            "legit_rate_achieved": probe.get("rate_achieved"),
            "fpr_pct": probe.get("fpr_pct"),
            "status_breakdown": probe.get("status_breakdown") or probe.get("status_codes"),
            "sent": sent,
            "sent_assumed": sent_assumed,
            "sent_measured": attack_sent,
            "attack_rate_achieved": attack_rate,
            "attack_log": attack_log,
            "arrived": arrived,
            "drop_ratio": dr,
            "sender_tx_pps": tx.get("tx_pps"),
            "sender_tx_mbps": tx.get("tx_mbps"),
            "victim": prom.snapshot_metrics() if not dry_run else {},
            "ttm_sec": ttm,
        },
        "origin_series": origin_series,
        "probe_health_series": series,
        "log_dir": cell_dir,
        "recovery": {"ttr_sec": ttr},
        "fail_mode": fail_mode,
        "rig": health,
        "pass_criteria": vcfg.get("pass_criteria", {}),
        "cmds": [c.get("cmd") for c in collected],
        "dry_run": dry_run,
    }
