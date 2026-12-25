"""Chấm điểm + render báo cáo.

Khác bộ gốc:
  * Chấm theo BĂNG TẢI (≤1× / 1–2× / ≥2× / low-and-slow) thay vì một ngưỡng duy nhất.
    Ở ≥2× quá tải, availability thấp là ĐÚNG KỲ VỌNG — cái cần chấm là fail-mode.
  * Chỉ số headline là **Capacity Retention**, không phải điểm tổng hợp.
  * Có drop-ratio (mitigation thật) và cột hợp lệ của ô đo (rig-health).
"""
from __future__ import annotations
import statistics
from collections import defaultdict


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def _fmt(x):
    return "—" if x is None else x


# --------------------------------------------------------------------- pass/fail
def evaluate(rec: dict, bands: dict) -> dict:
    """Chấm 1 ô theo tiêu chí của BĂNG mà nó thuộc về."""
    a = rec["attack"]
    band = rec.get("band", "ge_2x")
    crit = dict(bands.get(band, {}))
    crit.update(rec.get("pass_criteria") or {})

    avail = a.get("availability_pct")
    p95, base_p95 = a.get("legit_p95_ms"), (rec.get("baseline") or {}).get("p95_ms")
    infl = round(p95 / base_p95, 2) if (p95 and base_p95) else None

    if not rec.get("rig", {}).get("valid", True):
        return {"band": band, "passed": None, "reason": "ô đo vô hiệu (rig)",
                "latency_inflation": infl}
    # Không có dữ liệu thì KHÔNG kết luận (dry-run, probe lỗi, fail-mode chưa xác định).
    if avail is None:
        return {"band": band, "passed": None, "reason": "không có dữ liệu",
                "latency_inflation": infl}
    if crit.get("require_graceful_fail_mode") and rec.get("fail_mode") in (None, "unknown"):
        return {"band": band, "passed": None, "reason": "fail-mode chưa xác định",
                "latency_inflation": infl}

    reasons, passed = [], True
    if "availability_pct" in crit:
        if avail is None:
            passed = None
        elif avail < float(crit["availability_pct"]):
            passed = False
            reasons.append(f"availability {avail}% < {crit['availability_pct']}%")
    if crit.get("p95_inflation_max") and infl and infl > float(crit["p95_inflation_max"]):
        passed = False
        reasons.append(f"p95 inflation {infl}× > {crit['p95_inflation_max']}×")
    if crit.get("require_graceful_fail_mode"):
        if rec.get("fail_mode") in ("crash", "fail-open", "flap"):
            passed = False
            reasons.append(f"fail-mode = {rec['fail_mode']}")
    if crit.get("ttr_sec"):
        ttr = (rec.get("recovery") or {}).get("ttr_sec")
        if ttr is not None and ttr > float(crit["ttr_sec"]):
            passed = False
            reasons.append(f"TTR {ttr}s > {crit['ttr_sec']}s")
    if crit.get("fpr_pct") and a.get("fpr_pct") is not None:
        if a["fpr_pct"] > float(crit["fpr_pct"]):
            passed = False
            reasons.append(f"FPR {a['fpr_pct']}% > {crit['fpr_pct']}%")

    return {"band": band, "passed": passed, "reason": "; ".join(reasons),
            "latency_inflation": infl}


def capacity_retention(results: list, targets: dict) -> dict:
    """⭐ CHỈ SỐ HEADLINE — nay định nghĩa chính xác vì DUT có HAI rating.

        Capacity Retention = legit phục vụ được dưới tấn công ÷ legit_rated_rps

    'DUT công bố hấp thụ 50.000 rps tấn công mà vẫn proxy 500 rps hợp lệ.
     Thực tế ở X × 50.000 rps tấn công, còn phục vụ được bao nhiêu trong 500 rps đó?'

    Mẫu số là trục HỢP LỆ (500), KHÔNG phải trục tấn công (50.000) — trộn hai trục
    là lỗi đọc số nghiêm trọng nhất có thể mắc với sản phẩm loại này.
    """
    prof = targets.get("dut_profile") or {}
    # Mẫu số ƯU TIÊN số ĐO THẬT (Bước 0 / F1); chưa đo thì dùng con số datasheet.
    clean = prof.get("measured_legit_rps") or prof.get("legit_rated_rps") or 500
    clean_src = ("đo thật (Bước 0)" if prof.get("measured_legit_rps")
                 else "datasheet (CHƯA đo)")
    out = {}
    for r in results:
        # chỉ tính trên các ô CÓ TẤN CÔNG (bỏ F1 legit-only: nó là mẫu số, không phải tử số)
        if r.get("unit") != "rps" or not r.get("rig", {}).get("valid", True):
            continue
        a = r["attack"]
        if a.get("availability_pct") is None or not a.get("legit_rate_achieved"):
            continue
        served = a["availability_pct"] / 100 * a["legit_rate_achieved"]
        key = r["vector_id"]
        out.setdefault(key, []).append(served)
    rows = []
    for vid, xs in out.items():
        worst = round(min(xs), 1)
        rows.append({
            "vector_id": vid,
            "min_legit_rps_served": worst,
            "clean_ceiling_rps": clean,
            "retention_pct": round(worst / clean * 100, 1) if clean else None,
        })
    return {"rows": sorted(rows, key=lambda r: r["vector_id"]),
            "clean_ceiling_rps": clean, "clean_ceiling_source": clean_src}


def _alog_sum(recs: list, key: str):
    """Cong `key` qua moi bao cao tool cua moi lan lap. None neu khong tool nao bao."""
    vals = [v for r in recs for rep in (r.get("attack", {}).get("attack_log") or [])
            if isinstance(rep, dict) for v in [rep.get(key)] if v is not None]
    return sum(vals) if vals else None


def _alog_max(recs: list, key: str):
    vals = [v for r in recs for rep in (r.get("attack", {}).get("attack_log") or [])
            if isinstance(rep, dict) for v in [rep.get(key)] if v is not None]
    return max(vals) if vals else None


def _series_max(recs: list, key: str):
    vals = [(r.get("origin_series") or {}).get(key) for r in recs]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else None


def aggregate(results: list, bands: dict) -> list:
    groups = defaultdict(list)
    for r in results:
        groups[(r["vector_id"], r.get("spoof"), r["step"], r["unit"])].append(r)

    rows = []
    for (vid, spoof, step, unit), recs in groups.items():
        evs = [evaluate(r, bands) for r in recs]
        passes = [e["passed"] for e in evs if e["passed"] is not None]
        modes = [r.get("fail_mode") for r in recs if r.get("fail_mode")]
        invalid = sum(1 for r in recs if not r.get("rig", {}).get("valid", True))
        rows.append({
            "vector_id": vid, "priority": recs[0].get("priority"),
            "spoof": spoof, "step": step, "unit": unit,
            "band": recs[0].get("band"), "n": len(recs), "n_invalid": invalid,
            "availability_pct": _med([r["attack"]["availability_pct"] for r in recs]),
            "drop_ratio": _med([r["attack"]["drop_ratio"] for r in recs]),
            "fpr_pct": _med([r["attack"]["fpr_pct"] for r in recs]),
            "p95_ms": _med([r["attack"]["legit_p95_ms"] for r in recs]),
            "latency_inflation": _med([e["latency_inflation"] for e in evs]),
            "ttm_sec": _med([r["attack"]["ttm_sec"] for r in recs]),
            "ttr_sec": _med([r["recovery"]["ttr_sec"] for r in recs]),
            "tx_pps": _med([r["attack"]["sender_tx_pps"] for r in recs]),
            # --- log traffic TAN CONG (vegeta report) ---
            "attack_rate_achieved": _med([r["attack"].get("attack_rate_achieved")
                                          for r in recs]),
            "attack_2xx": _alog_sum(recs, "c2xx"),
            "attack_4xx": _alog_sum(recs, "c4xx"),
            "attack_5xx": _alog_sum(recs, "c5xx"),
            "attack_429": _alog_sum(recs, "c429"),
            "attack_noconn": _alog_sum(recs, "c0"),
            # --- log nhom low-and-slow (slowhttptest -g) ---
            "slow_connected_max": _alog_max(recs, "connected_max"),
            # --- chuoi 1 Hz tu origin ---
            "origin_concurrent_max": _series_max(recs, "concurrent_max"),
            "origin_arrived_rate_max": _series_max(recs, "arrived_rate_max"),
            "fail_mode": max(set(modes), key=modes.count) if modes else None,
            "passed": (all(passes) if passes else None),
            "reason": next((e["reason"] for e in evs if e["reason"]), ""),
        })
    rows.sort(key=lambda x: (str(x["priority"]), x["vector_id"], str(x["spoof"]),
                             x["step"] if isinstance(x["step"], int) else 0))
    return rows


def data_completeness(results: list, meta: dict | None = None) -> list:
    meta = meta or {}

    def _any(fn):
        return any(fn(r) for r in results) if results else False

    def _a(r, k):
        return (r.get("attack") or {}).get(k) is not None

    return [
        {"label": "Tốc độ gửi thực (tx pps/bps)", "feeds": "xác thực tải",
         "source": "sender.py (/proc/net/dev)",
         "present": _any(lambda r: _a(r, "sender_tx_pps"))},
        {"label": "Availability under attack", "feeds": "Pass/Fail theo băng",
         "source": "k6/vegeta legit probe",
         "present": _any(lambda r: _a(r, "availability_pct"))},
        {"label": "Latency inflation p95", "feeds": "Collateral",
         "source": "probe + baseline p95",
         "present": _any(lambda r: _a(r, "legit_p95_ms")
                         and (r.get("baseline") or {}).get("p95_ms"))},
        {"label": "Time-to-Mitigate (TTM)", "feeds": "Detection",
         "source": "blackbox probe_success qua DUT",
         "present": _any(lambda r: _a(r, "ttm_sec"))},
        {"label": "Time-to-Recover (TTR)", "feeds": "Resilience",
         "source": "Prometheus recovery",
         "present": _any(lambda r: (r.get("recovery") or {}).get("ttr_sec") is not None)},
        {"label": "Drop-ratio (1−arrived/sent)", "feeds": "Mitigation THẬT",
         "source": "origin.go /stats",
         "present": _any(lambda r: _a(r, "drop_ratio"))},
        {"label": "Run chỉ-legit (FPR thật)", "feeds": "False Positive Rate",
         "source": "vector F1-legit-only",
         "present": any(r["vector_id"].startswith("F1") for r in results)},
        {"label": "Fail-mode phân loại", "feeds": "Băng ≥2×",
         "source": "classify_fail_mode()",
         "present": _any(lambda r: r.get("fail_mode") not in (None, "unknown"))},
        {"label": "Quy kết rig (generator không phải thủ phạm)", "feeds": "Độ tin cậy mọi ô",
         "source": "rig_health.assess()",
         "present": _any(lambda r: bool(r.get("rig")))},
    ]


def verdict(rows: list, cr: dict, dry_run: bool) -> list[str]:
    """Tóm tắt điều hành — thứ người đọc báo cáo đọc đầu tiên và có khi là duy nhất."""
    o = ["\n## 0. Tóm tắt điều hành\n"]
    if dry_run:
        o.append("> ⚠️ **DRY-RUN** — không có traffic nào được gửi. Mọi ô dưới đây là `—`.")
        o.append("> Chạy `python3 main.py --live` để có số thật.\n")
        return o

    p0 = [r for r in rows if r.get("priority") == "P0"]
    graded = [r for r in p0 if r.get("passed") is not None]
    failed = [r for r in graded if r["passed"] is False]
    ret = [r["retention_pct"] for r in cr.get("rows", []) if r.get("retention_pct") is not None]

    if ret:
        worst = min(ret)
        o.append(f"- **Capacity Retention thấp nhất: {worst}%** — dưới tấn công nặng nhất, "
                 f"DUT còn phục vụ được {worst}% của {cr.get('clean_ceiling_rps')} rps hợp lệ.")
        o.append(f"  - ≥90%: giữ được cam kết · 50–90%: suy giảm đáng kể · "
                 f"<50%: **tấn công đã chiếm phần lớn quota hợp lệ**")
    else:
        o.append("- Capacity Retention: **chưa tính được** (thiếu số đo legit).")

    if graded:
        o.append(f"- **P0: {len(graded) - len(failed)}/{len(graded)} ô đạt.**")
        for r in failed[:5]:
            o.append(f"  - ❌ `{r['vector_id']}` @ {r['step']}{r['unit']} ({r['band']}): {r['reason']}")
    else:
        o.append("- P0: **chưa chấm được ô nào** — xem mục Độ đầy đủ dữ liệu.")

    modes = {r["fail_mode"] for r in rows if r.get("fail_mode") and r["fail_mode"] != "unknown"}
    bad = modes & {"crash", "fail-open", "flap"}
    if bad:
        o.append(f"- ⚠️ **Fail-mode đáng lo: {', '.join(sorted(bad))}** — xem bảng chi tiết.")
    elif modes:
        o.append(f"- Fail-mode quan sát được: {', '.join(sorted(modes))}.")
    return o


def scope_table(meta: dict, results: list) -> list[str]:
    """Phạm vi: đã test category nào, và — quan trọng hơn — KHÔNG test category nào."""
    cats = meta.get("categories") or []
    if not cats:
        return []
    ran = {r.get("category") for r in results if r.get("category")}
    o = ["\n## 1. Phạm vi — phân loại DDoS đã kiểm thử\n",
         "| # | Hạng mục | Vector | Đã chạy | Ghi chú |",
         "|---|---|---|:--:|---|"]
    for i, c in enumerate(cats, 1):
        vs = [v for v in (c.get("vectors") or [])]
        mark = "✅" if (c.get("covered") and c["id"] in ran) else (
               "⚪" if c.get("covered") else "❌")
        note = " ".join(str(c.get("note", "")).split())
        o.append(f"| {i} | **{c.get('name')}** | {', '.join(vs) if vs else '—'} "
                 f"| {mark} | {note} |")
    o.append("\n✅ = có ô đo trong lần chạy này · ⚪ = có trong thiết kế nhưng "
             "lần chạy này không bật · ❌ = **ngoài phạm vi, chưa kiểm thử**")
    return o


def environment_block(meta: dict) -> list[str]:
    """Môi trường — thiếu phần này thì báo cáo không tái lập được."""
    t = meta.get("targets") or {}
    lab = meta.get("lab") or {}
    prof = t.get("dut_profile") or {}
    w = meta.get("workload") or {}
    lg = meta.get("legit_cfg") or {}
    o = ["\n## 2. Môi trường test\n", "| Hạng mục | Giá trị |", "|---|---|"]
    rows = [
        ("DUT", f"`{meta.get('dut')}` · chế độ `{prof.get('mode')}` · TLS "
                f"{'bật' if prof.get('tls') else 'tắt'}"),
        ("Rating công bố", f"tấn công **{meta.get('mitigation_rated_rps')} rps** · "
                           f"hợp lệ **{meta.get('legit_rated_rps')} rps**"),
        ("Trần đo thật (Bước 0)",
         f"tấn công **{prof.get('measured_mitigation_rps') or 'chưa đo ⚠️'}** · "
         f"hợp lệ **{prof.get('measured_legit_rps') or 'chưa đo ⚠️'}**"),
        ("Link", f"{lab.get('link_gbps', prof.get('iface_speed_gbps'))} Gbps"),
        ("Segment", f"client `{lab.get('segment_client')}` · origin `{lab.get('segment_origin')}`"),
        ("Ramp tấn công", f"{meta.get('ramp_attack')} × {meta.get('mitigation_rated_rps')} rps"),
        ("Legit chạy kèm", f"{lg.get('tool')} · {lg.get('load_multiple')}× rating · "
                           f"think {lg.get('think_time_sec')}s"),
        ("Workload", f"{w.get('get_pct')}% GET / {w.get('post_pct')}% POST · body "
                     f"{w.get('post_body_bytes')}B · resp {w.get('response_bytes')}B"),
        ("Mỗi ô đo", f"dwell {meta.get('dwell_sec')}s × lặp {meta.get('repeat')}"),
    ]
    o += [f"| {k} | {v} |" for k, v in rows]
    nodes = lab.get("nodes") or {}
    if nodes:
        o += ["\n| Node | IP | Vai trò | CPU/RAM |", "|---|---|---|---|"]
        for k, n in nodes.items():
            cpu = n.get("cpu"); ram = n.get("ram_gb")
            spec = f"{cpu}c / {ram} GB" if cpu and ram else "**chưa điền** ⚠️"
            o.append(f"| {k} | `{n.get('ip')}` | {n.get('role')} | {spec} |")
    return o


def limitations(meta: dict, results: list) -> list[str]:
    """Giới hạn — phần quyết định báo cáo có trung thực hay không."""
    bands = {r.get("band") for r in results}
    o = ["\n## 6. Giới hạn của phép đo (đọc trước khi trích dẫn số)\n"]
    if "ge_2x" not in bands or not any(
            r.get("band") == "ge_2x" and r.get("unit") == "rps" for r in results):
        o.append("- ⚠️ **Băng `ge_2x` (≥2× rating tấn công) KHÔNG đo được trên trục L7** với "
                 "link hiện tại: 100.000 rps cần ~1,18 Gbps. Băng này chỉ được kiểm thử qua "
                 "họ **B (socket)** và **C/D (pps)** — hai trục không bị link chặn. "
                 "Không kết luận gì về hành vi L7 ở quá tải ≥2×.")
    o += [
        "- Bậc cao nhất đạt được không phải là trần của DUT nếu `rate_achieved` bắt đầu "
        "tụt trước khi availability tụt — đó là trần **generator**, xem mục Ô đo bị vô hiệu.",
        "- `drop_ratio` chỉ có nghĩa với vector **L7**: origin đếm HTTP request, không đếm gói L3/L4.",
        "- Spoof `subnet:` **không bó được dải**: `hping3 --rand-source` random toàn "
        "0.0.0.0/0 ⇒ rate-limit theo prefix **chưa được kiểm thử** (realism 🟡).",
        "- Spoofing hoạt động vì lab không có uRPF/BCP38; egress internet thật sẽ lọc bớt ⇒ "
        "kết quả SYN-spoof là **cận trên**, không phải cận dưới.",
        "- Lab kín không tái tạo được **distribution / reputation / geo / ASN** như internet "
        "thật ⇒ phần phát hiện dựa trên danh tiếng nguồn không được đánh giá.",
    ]
    if (meta.get("targets") or {}).get("dut_profile", {}).get("measured_legit_rps") is None:
        o.append("- ⚠️ **Mẫu số Capacity Retention lấy từ datasheet, chưa đo.** "
                 "Chạy `scripts/00-measure-ceiling.sh §2a` rồi điền `measured_legit_rps`.")
    return o


def render_markdown(results: list, meta: dict) -> str:
    bands = meta.get("pass_bands", {})
    rows = aggregate(results, bands)
    o = []
    o.append("# Báo cáo đánh giá Anti-DDoS\n")
    o.append(f"- Thời điểm: {meta.get('generated_at')}")
    o.append(f"- Chế độ: {'DRY-RUN (không bắn thật)' if meta.get('dry_run') else 'LIVE'}")
    o.append(f"- DUT: `{meta.get('dut')}` · scale {meta.get('scale')}")
    o.append(f"- **Trục TẤN CÔNG** (mitigation): **{meta.get('mitigation_rated_rps')} rps** "
             f"— mọi ramp và băng pass/fail bám trục này")
    o.append(f"- **Trục HỢP LỆ** (throughput): **{meta.get('legit_rated_rps')} rps** "
             f"— mẫu số của Capacity Retention")
    w = meta.get("workload") or {}
    o.append(f"- Workload: **{w.get('get_pct','?')}% GET / {w.get('post_pct','?')}% POST** · "
             f"body {w.get('post_body_bytes','?')}B {w.get('post_content_type','')} · "
             f"response {w.get('response_bytes','?')}B · "
             f"keep-alive {'bật' if w.get('keepalive') else 'tắt'} · "
             f"profile `{w.get('profile','?')}`\n")

    # ---- headline ----
    cr = capacity_retention(results, meta.get("targets", {}))
    o += verdict(rows, cr, bool(meta.get("dry_run")))
    o += scope_table(meta, results)
    o += environment_block(meta)
    o.append("\n## 3. Chỉ số headline")
    o.append("### ⭐ Capacity Retention\n")
    if cr["clean_ceiling_rps"]:
        o.append("| Vector | legit rps còn phục vụ (thấp nhất) | Trần sạch | Retention |")
        o.append("|---|--:|--:|--:|")
        for r in cr["rows"]:
            o.append(f"| {r['vector_id']} | {_fmt(r['min_legit_rps_served'])} | "
                     f"{_fmt(r['clean_ceiling_rps'])} | {_fmt(r['retention_pct'])}% |")
        o.append(f"\nMẫu số = **{_fmt(cr.get('clean_ceiling_rps'))} rps** "
                 f"({cr.get('clean_ceiling_source')}). "
                 f"Mẫu số LUÔN là trục hợp lệ, không bao giờ là trục tấn công.")
    else:
        o.append("- ⚠️ Chưa có mẫu số → chạy `scripts/00-measure-ceiling.sh §2a` "
                 "rồi điền `dut_profile.measured_legit_rps` vào `targets.yaml`.")

    # ---- bảng chính ----
    o.append("\n## 4. Kết quả theo vector × bậc\n")
    o.append("| Vector | Ưu tiên | Spoof | Bậc | Băng | n | Avail % | Drop-ratio | "
             "FPR % | p95 infl | TTM | TTR | Fail-mode | Pass |")
    o.append("|---|:--:|---|--:|---|--:|--:|--:|--:|--:|--:|--:|---|:--:|")
    for r in rows:
        pf = "—" if r["passed"] is None else ("✅" if r["passed"] else "❌")
        if r["n_invalid"]:
            pf += f" ⚠️{r['n_invalid']}"
        step = f"{r['step']}{r['unit']}" if r["unit"] != "none" else "—"
        o.append(f"| {r['vector_id']} | {_fmt(r['priority'])} | {_fmt(r['spoof'])} | {step} "
                 f"| {_fmt(r['band'])} | {r['n']} | {_fmt(r['availability_pct'])} "
                 f"| {_fmt(r['drop_ratio'])} | {_fmt(r['fpr_pct'])} "
                 f"| {_fmt(r['latency_inflation'])} | {_fmt(r['ttm_sec'])} "
                 f"| {_fmt(r['ttr_sec'])} | {_fmt(r['fail_mode'])} | {pf} |")

    # ---- ô đo vô hiệu ----
    bad = [r for r in results if not r.get("rig", {}).get("valid", True)]
    o.append("\n## 5. Ô đo bị vô hiệu (generator mới là thủ phạm)\n")
    if bad:
        for r in bad[:20]:
            o.append(f"- `{r['vector_id']}` @ {r['step']}{r['unit']}: "
                     + "; ".join(r["rig"]["flags"]))
    else:
        o.append("- (không có — mọi ô đo đều hợp lệ)")

    # ---- spoof ----
    o.append("\n## 5b. Phân tích spoofing (none vs rand)\n")
    o.append(_spoof_analysis(rows))

    o += limitations(meta, results)
    o.append("\n## 7. Độ đầy đủ dữ liệu\n")
    o.append(_completeness_md(results, meta))

    o.append("\n## 8. Ghi chú phương pháp\n")
    o.append("- Chấm **theo băng tải**: ở ≥2× quá tải, availability thấp là *đúng kỳ vọng*; "
             "tiêu chí là **fail-mode graceful** + TTR, không phải availability.")
    o.append("- `drop_ratio` chỉ có nghĩa với vector **L7** (origin đếm HTTP request, "
             "không đếm gói L3/L4).")
    o.append("- Spoof `subnet:` **không bó được dải**: hping3 `--rand-source` random toàn "
             "0.0.0.0/0 ⇒ rate-limit theo prefix **chưa được kiểm thử** (realism 🟡).")
    o.append("- Ô có ⚠️ = generator bão hoà/cạn port ⇒ **không dùng để kết luận về DUT**.")
    return "\n".join(o) + "\n"


def _completeness_md(results: list, meta: dict) -> str:
    checks = data_completeness(results, meta)
    lines = ["| Dữ liệu | Nuôi phần | Nguồn | Có |", "|---|---|---|:--:|"]
    for c in checks:
        lines.append(f"| {c['label']} | {c['feeds']} | `{c['source']}` | "
                     f"{'✅' if c['present'] else '❌'} |")
    have = sum(1 for c in checks if c["present"])
    lines.append(f"\n**Độ phủ: {have}/{len(checks)} nguồn.**")
    miss = [c for c in checks if not c["present"]]
    if miss:
        lines.append("\n**Cần bổ sung:**")
        lines += [f"- {c['label']} ← `{c['source']}`" for c in miss]
    return "\n".join(lines)


def _spoof_analysis(rows: list) -> str:
    by = {(r["vector_id"], r["step"], r["spoof"]): r for r in rows}
    lines, seen = [], set()
    for (vid, step, spoof), r in by.items():
        if spoof != "none":
            continue
        rand = by.get((vid, step, "rand"))
        if not rand or r["availability_pct"] is None or rand["availability_pct"] is None:
            continue
        if (vid, step) in seen:
            continue
        seen.add((vid, step))
        d = round(r["availability_pct"] - rand["availability_pct"], 1)
        flag = " ⚠️ nghi phụ thuộc per-IP, yếu trước spoof" if d >= 15 else ""
        lines.append(f"- `{vid}` @ {step}: none={r['availability_pct']}% vs "
                     f"rand={rand['availability_pct']}% (Δ={d}){flag}")
    return "\n".join(lines) if lines else "- (chưa đủ cặp none/rand để so sánh)"
