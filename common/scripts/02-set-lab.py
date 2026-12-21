#!/usr/bin/env python3
"""Áp thông tin lab thật (common/lab.env) vào mọi file config.

IP nằm rải ở 3 file. Sửa tay thì gần như chắc chắn sót một chỗ, và một địa chỉ sót
sẽ làm blackbox probe nhầm hop — TTM/TTR thành số vô nghĩa mà không có gì báo lỗi.

    python3 scripts/02-set-lab.py            # áp
    python3 scripts/02-set-lab.py --dry-run  # chỉ xem sẽ đổi gì

Chạy lại được nhiều lần: đọc giá trị ĐANG có trong targets.yaml rồi thay bằng giá trị
mới, nên không phụ thuộc vào placeholder gốc.
"""
from __future__ import annotations
import os
import glob
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(ROOT, "lab.env")   # ROOT = common/
# Layout mới: targets.yaml + prometheus.yml dùng chung, còn scenario.yaml nằm
# RIÊNG trong từng folder kỹ thuật — nên phải quét hết, không hardcode một file.
_TECH = os.path.join(os.path.dirname(ROOT), "techniques")
FILES = (["targets.yaml", "origin/prometheus.yml", "scenario-defaults.yaml"]
         + sorted(os.path.relpath(p, ROOT).replace("\\", "/")
                  for p in glob.glob(os.path.join(_TECH, "*", "scenario.yaml"))))


def load_env(path: str) -> dict:
    if not os.path.exists(path):
        sys.exit(f"Không thấy {path} — tạo nó trước (xem README.md ở gốc).")
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.split("#", 1)[0].strip()
            if v:
                out[k.strip()] = v
    return out


def cur(targets: str, pattern: str) -> str | None:
    # re.M BẮT BUỘC: không có nó thì '^dut:' chỉ khớp ở đầu FILE (vốn là comment),
    # khiến `dut:` không được thay trong khi `dut_url:` thì có — lệch âm thầm.
    m = re.search(pattern, targets, flags=re.M)
    return m.group(1) if m else None


def main() -> int:
    dry = "--dry-run" in sys.argv
    env = load_env(ENV)
    tpath = os.path.join(ROOT, "targets.yaml")
    t = open(tpath, encoding="utf-8").read()

    # giá trị ĐANG có -> giá trị MỚI
    pairs: list[tuple[str, str, str]] = []

    def add(label, old, new):
        if old and new and old != new:
            pairs.append((label, old, new))

    add("DUT",            cur(t, r'^dut:\s*"([^"]+)"'),                    env.get("DUT_IP"))
    add("origin",         cur(t, r'^backend_bypass:\s*"([^":]+)'),         env.get("ORIGIN_IP"))
    add("segment client", cur(t, r'segment_client:\s*"([^"]+)"'),          env.get("SEGMENT_CLIENT"))
    add("segment origin", cur(t, r'segment_origin:\s*"([^"]+)"'),          env.get("SEGMENT_ORIGIN"))
    for key, node in (("N1_IP", "n1_generator"), ("N4_IP", "n4_generator2"),
                      ("N5_IP", "n5_packet"), ("N2_IP", "n2_controller")):
        add(node, cur(t, node + r':\s*\{ip: "([^"]+)"'), env.get(key))
    # `subnet:` nằm trong scenario của kỹ thuật (01-syn-flood), không ở defaults.
    _sub = None
    for _f in FILES:
        if _f.endswith("scenario.yaml"):
            _sub = cur(open(os.path.join(ROOT, _f), encoding="utf-8").read(),
                       r'subnet:([0-9./]+)"')
            if _sub:
                break
    add("spoof subnet", _sub, env.get("SPOOF_SUBNET"))

    if not pairs:
        print("Không có gì để đổi — config đã khớp common/lab.env.")
    for label, old, new in pairs:
        print(f"  {label:<16} {old}  ->  {new}")

    changed = []
    for rel in FILES:
        p = os.path.join(ROOT, rel)
        src = open(p, encoding="utf-8").read()
        out = src
        for _, old, new in pairs:
            out = out.replace(old, new)
        if out != src and not dry:
            open(p, "w", encoding="utf-8", newline="\n").write(out)
            changed.append(rel)
        elif out != src:
            changed.append(rel + " (dry-run)")

    # ------------------------------------------------------------------
    # Kỹ thuật 09 (reflection) CỐ Ý không được thay tự động: reflector/victim
    # là rào cản an toàn, phải do người chạy điền bằng tay. Nhưng một IP cũ còn
    # sót lại ở đúng kỹ thuật nguy hiểm nhất là thứ phải nói to, nên cảnh báo.
    _refl = os.path.join(os.path.dirname(ROOT), "techniques",
                         "09-reflection-amplification", "scenario.yaml")
    if os.path.exists(_refl):
        _txt = open(_refl, encoding="utf-8").read()
        _seg = (env.get("SEGMENT_CLIENT") or "").rsplit(".", 2)[0]
        _bad = [lbl for lbl, pat in (("reflector", r'reflector:\s*"([^"]+)"'),
                                     ("victim",    r'victim:\s*"([^"]+)"'))
                if (lambda v: v and _seg and not v.startswith(_seg))(cur(_txt, pat))]
        if _bad:
            print("\n⚠️  09-reflection-amplification: " + ", ".join(_bad) +
                  f" không nằm trong {env.get('SEGMENT_CLIENT')}."
                  "\n    KHÔNG tự sửa — đây là rào cản an toàn. Sửa tay trước khi bật"
                  " enabled: true, nếu không bạn có thể bắn vào máy ngoài ý muốn.")

    # các giá trị đơn lẻ khác trong targets.yaml
    t = open(tpath, encoding="utf-8").read()
    subs = [
        (r'(^dut_url:\s*")[^"]+(")',
         rf'\g<1>{env.get("DUT_SCHEME","http")}://{env.get("DUT_IP")}\g<2>'),
        (r'(^attacker_iface:\s*")[^"]+(")', rf'\g<1>{env.get("ATTACKER_IFACE","eth0")}\g<2>'),
        (r'(link_gbps:\s*)\S+', rf'\g<1>{env.get("LINK_GBPS","1")}'),
        (r'(iface_speed_gbps:\s*)\S+', rf'\g<1>{env.get("LINK_GBPS","1")}'),
        (r'(^backend_bypass:\s*")[^"]+(")',
         rf'\g<1>{env.get("ORIGIN_IP")}:{env.get("ORIGIN_PORT","8080")}\g<2>'),
        (r'(^origin_stats_url:\s*")[^"]+(")',
         rf'\g<1>http://{env.get("ORIGIN_IP")}:{env.get("ORIGIN_PORT","8080")}/stats\g<2>'),
        (r'(^origin_reset_url:\s*")[^"]+(")',
         rf'\g<1>http://{env.get("ORIGIN_IP")}:{env.get("ORIGIN_PORT","8080")}/reset\g<2>'),
    ]
    for pat, rep in subs:
        t = re.sub(pat, rep, t, flags=re.M)

    # cấu hình máy
    for node, pre in (("n1_generator", "N1"), ("n4_generator2", "N4"), ("n5_packet", "N5"),
                      ("n2_controller", "N2"), ("n3_origin", "N3")):
        c, r = env.get(f"{pre}_CPU"), env.get(f"{pre}_RAM_GB")
        if c and r:
            t = re.sub(node + r'(:\s*\{[^}]*?cpu: )\S+?(, ram_gb: )\S+?(\})',
                       rf'{node}\g<1>{c}\g<2>{r}\g<3>', t)

    if not dry:
        open(tpath, "w", encoding="utf-8", newline="\n").write(t)

    print("\nFile đã ghi: " + (", ".join(changed) if changed else "targets.yaml")
          + (" [DRY-RUN, chưa ghi gì]" if dry else ""))
    print("\nXuất biến cho các script shell (dán vào shell của bạn):")
    print(f'  export DUT={env.get("DUT_IP")} '
          f'ORIGIN={env.get("ORIGIN_IP")}:{env.get("ORIGIN_PORT","8080")} '
          f'IFACE={env.get("ATTACKER_IFACE","eth0")}')
    print("\nKiểm tra lại:  grep -n 'dut:\\|dut_url\\|origin_stats' common/targets.yaml")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
