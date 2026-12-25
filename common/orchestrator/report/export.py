"""Lưu báo cáo nhiều định dạng — dùng chung aggregate()/data_completeness() nên số liệu khớp.

    md   → report.md      csv  → report.csv
    html → report.html    json → summary.json
"""
from __future__ import annotations
import csv
import html
import io
import json
import os

from .render import aggregate, capacity_retention, data_completeness, render_markdown

_COLS = ["vector_id", "priority", "spoof", "step", "unit", "band", "n", "n_invalid",
         "availability_pct", "drop_ratio", "fpr_pct", "p95_ms", "latency_inflation",
         "ttm_sec", "ttr_sec", "tx_pps",
         # traffic TAN CONG — truoc day khong co gi, vi -output=/dev/null
         "attack_rate_achieved", "attack_2xx", "attack_4xx", "attack_5xx",
         "attack_429", "attack_noconn",
         # low-and-slow: so socket giu duoc; va chuoi 1 Hz tu origin
         "slow_connected_max", "origin_concurrent_max", "origin_arrived_rate_max",
         "fail_mode", "passed", "reason"]


def to_csv(results: list, meta: dict) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=_COLS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in aggregate(results, meta.get("pass_bands", {})):
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in _COLS})
    return buf.getvalue()


def to_json_summary(results: list, meta: dict) -> str:
    return json.dumps({
        "meta": {k: v for k, v in meta.items() if k != "targets"},
        "capacity_retention": capacity_retention(results, meta.get("targets", {})),
        "completeness": data_completeness(results, meta),
        "rows": aggregate(results, meta.get("pass_bands", {})),
    }, ensure_ascii=False, indent=2)


def to_html(results: list, meta: dict) -> str:
    rows = aggregate(results, meta.get("pass_bands", {}))
    checks = data_completeness(results, meta)
    cr = capacity_retention(results, meta.get("targets", {}))

    def e(x):
        return html.escape("—" if x is None else str(x))

    b = ["<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'>",
         "<meta name='viewport' content='width=device-width,initial-scale=1'>",
         f"<title>Báo cáo Anti-DDoS {e(meta.get('generated_at'))}</title><style>",
         "body{font:14px/1.55 system-ui,Segoe UI,Arial;margin:2rem;color:#17171f;background:#fafafc}",
         "h1{font-size:1.45rem}h2{font-size:1.08rem;margin-top:1.7rem;border-bottom:1px solid #e3e3ef;padding-bottom:.3rem}",
         "table{border-collapse:collapse;width:100%;margin:.5rem 0;font-size:12.5px}",
         "th,td{border:1px solid #e0e0ea;padding:5px 8px;text-align:right}",
         "th{background:#eef0f8;text-align:center}td:first-child,td:nth-child(3){text-align:left}",
         ".ok{color:#1a7f37;font-weight:600}.no{color:#b42318;font-weight:600}",
         ".warn{color:#b54708}.note{color:#555;font-size:12px}",
         "</style></head><body>",
         "<h1>Báo cáo đánh giá Anti-DDoS</h1>",
         f"<p>{e(meta.get('generated_at'))} · <b>{'DRY-RUN' if meta.get('dry_run') else 'LIVE'}</b>"
         f" · DUT <code>{e(meta.get('dut'))}</code> · scale {e(meta.get('scale'))}</p>",
         f"<p>Trục <b>TẤN CÔNG</b> (mitigation): <b>{e(meta.get('mitigation_rated_rps'))} rps</b>"
         f" — ramp &amp; băng pass/fail bám trục này<br>"
         f"Trục <b>HỢP LỆ</b> (throughput): <b>{e(meta.get('legit_rated_rps'))} rps</b>"
         f" — mẫu số của Capacity Retention</p>"]

    b.append("<h2>⭐ Capacity Retention</h2>")
    if cr["clean_ceiling_rps"]:
        b.append("<table><tr><th>Vector</th><th>legit rps còn phục vụ</th>"
                 "<th>Trần sạch</th><th>Retention</th></tr>")
        for r in cr["rows"]:
            b.append(f"<tr><td>{e(r['vector_id'])}</td><td>{e(r['min_legit_rps_served'])}</td>"
                     f"<td>{e(r['clean_ceiling_rps'])}</td><td>{e(r['retention_pct'])}%</td></tr>")
        b.append("</table>")
        b.append(f"<p class='note'>Mẫu số = {e(cr.get('clean_ceiling_rps'))} rps "
                 f"({e(cr.get('clean_ceiling_source'))})</p>")
    else:
        b.append("<p class='warn'>⚠️ Chưa có mẫu số — chạy "
                 "<code>scripts/00-measure-ceiling.sh §2a</code> rồi điền "
                 "<code>dut_profile.measured_legit_rps</code>.</p>")

    b.append("<h2>Kết quả theo vector × bậc</h2><table><tr>"
             "<th>Vector</th><th>P</th><th>Spoof</th><th>Bậc</th><th>Băng</th><th>n</th>"
             "<th>Avail %</th><th>Drop</th><th>FPR %</th><th>p95 infl</th>"
             "<th>TTM</th><th>TTR</th><th>Fail-mode</th><th>Pass</th></tr>")
    for r in rows:
        pf = ("<span class='ok'>✅</span>" if r["passed"]
              else "<span class='no'>❌</span>" if r["passed"] is not None else "—")
        if r["n_invalid"]:
            pf += f" <span class='warn'>⚠️{r['n_invalid']}</span>"
        step = f"{r['step']}{r['unit']}" if r["unit"] != "none" else "—"
        b.append(f"<tr><td>{e(r['vector_id'])}</td><td>{e(r['priority'])}</td>"
                 f"<td>{e(r['spoof'])}</td><td>{e(step)}</td><td>{e(r['band'])}</td>"
                 f"<td>{e(r['n'])}</td><td>{e(r['availability_pct'])}</td>"
                 f"<td>{e(r['drop_ratio'])}</td><td>{e(r['fpr_pct'])}</td>"
                 f"<td>{e(r['latency_inflation'])}</td><td>{e(r['ttm_sec'])}</td>"
                 f"<td>{e(r['ttr_sec'])}</td><td>{e(r['fail_mode'])}</td><td>{pf}</td></tr>")
    b.append("</table>")

    have = sum(1 for c in checks if c["present"])
    b.append(f"<h2>Độ đầy đủ dữ liệu ({have}/{len(checks)})</h2><table>"
             "<tr><th>Dữ liệu</th><th>Nuôi phần</th><th>Nguồn</th><th>Có</th></tr>")
    for c in checks:
        st = "<span class='ok'>✅</span>" if c["present"] else "<span class='no'>❌</span>"
        b.append(f"<tr><td>{e(c['label'])}</td><td>{e(c['feeds'])}</td>"
                 f"<td><code>{e(c['source'])}</code></td><td>{st}</td></tr>")
    b.append("</table>")
    b.append("<h2>Ghi chú</h2><p class='note'>Chấm theo băng tải: ở ≥2× quá tải, "
             "availability thấp là đúng kỳ vọng — tiêu chí là fail-mode graceful + TTR. "
             "drop_ratio chỉ có nghĩa với vector L7. Ô ⚠️ = generator bão hoà, không dùng "
             "để kết luận về DUT.</p></body></html>")
    return "\n".join(b)


_WRITERS = {"md": ("report.md", render_markdown), "csv": ("report.csv", to_csv),
            "html": ("report.html", to_html), "json": ("summary.json", to_json_summary)}


def save_reports(results: list, meta: dict, out_dir: str, formats: list) -> list:
    if "all" in formats:
        formats = list(_WRITERS)
    written = []
    for fmt in formats:
        spec = _WRITERS.get(fmt)
        if not spec:
            print(f"  [BỎ QUA] định dạng không hỗ trợ: {fmt}")
            continue
        fname, fn = spec
        path = os.path.join(out_dir, fname)
        with open(path, "w", encoding="utf-8") as f:
            f.write(fn(results, meta))
        written.append(path)
    return written
