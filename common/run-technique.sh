#!/usr/bin/env bash
# ============================================================================
# Chạy MỘT kỹ thuật. Gọi từ run.sh trong folder kỹ thuật, hoặc trực tiếp:
#
#     ./common/run-technique.sh techniques/01-syn-flood
#     RATED=30000 LIVE=1 ./common/run-technique.sh techniques/01-syn-flood
#
# Biến môi trường:
#   RATED=50000     mốc 1x của trục TẤN CÔNG (mặc định lấy từ targets.yaml)
#   MAX_RPS=        trần tuyệt đối, bỏ/kẹp mọi bậc rps lớn hơn
#   RAMP=0.2,0.4    tự đặt bội số ramp (kỹ thuật đơn vị rps)
#   RAMP_PPS=...    tự đặt ramp pps     (kỹ thuật L3/L4 — RATED KHÔNG áp dụng)
#   RAMP_SOCKETS=.. tự đặt ramp socket  (kỹ thuật low-and-slow)
#   DWELL=15        rút ngắn mỗi ô đo (mặc định 60s) — CHỈ cho smoke test
#   REPEAT=1        số lần lặp mỗi bậc (mặc định 3)  — CHỈ cho smoke test
#   NO_RESET=1      KHONG reset bo dem origin — BAT BUOC khi chay nhieu may generator
#                   cung luc. arrived se la TONG cua moi may, khong tach rieng.
#   NO_LEGIT=1      bỏ hẳn traffic hợp lệ (baseline + probe) ⇒ KHÔNG cần cài k6.
#                   Chỉ đo tấn công lọt qua DUT bao nhiêu (origin /stats).
#                   MẤT availability, Capacity Retention và pass/fail.
#                   Dùng để thông đường lượt đầu, KHÔNG dùng ra số báo cáo.
#   LIVE=1          BẮN THẬT (mặc định DRY-RUN)
#   FORMAT=all      md | csv | html | json | all   (mặc định all)
# ============================================================================
set -euo pipefail

TECH_DIR="${1:?Thiếu đường dẫn folder kỹ thuật, vd: techniques/01-syn-flood}"
shift || true
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TECH_DIR="$(cd "$TECH_DIR" && pwd)"
NAME="$(basename "$TECH_DIR")"

[ -f "$TECH_DIR/scenario.yaml" ] || { echo "Không thấy $TECH_DIR/scenario.yaml"; exit 1; }

# Dò python chạy được. Trên Windows `python3` thường là stub của Microsoft Store:
# có trong PATH nhưng không chạy, nên phải thử thật chứ không chỉ `command -v`.
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3 python py; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys' >/dev/null 2>&1; then
      PY="$c"; break
    fi
  done
fi
[ -n "$PY" ] || { echo "Không tìm thấy python chạy được (đặt PYTHON=/duong/dan/python3)"; exit 1; }

MERGED="$(mktemp -t "sc-${NAME}-XXXXXX.yaml")"
trap 'rm -f "$MERGED"' EXIT

"$PY" - "$ROOT/common/scenario-defaults.yaml" "$TECH_DIR/scenario.yaml" "$MERGED" <<'PYEOF'
import sys, os, yaml, io
base = yaml.safe_load(io.open(sys.argv[1], encoding="utf-8")) or {}
tech = yaml.safe_load(io.open(sys.argv[2], encoding="utf-8")) or {}
base.update(tech)                       # khoá của kỹ thuật GHI ĐÈ mặc định
if not base.get("vectors"):
    sys.exit(f"{sys.argv[2]}: thiếu `vectors:`")

# Ramp của các đơn vị KHÔNG phải rps: --rated/--max-rps không áp dụng được
# (50.000 rps không nói gì về số pps hay số socket), nên có đường riêng.
def _nums(env):
    v = os.environ.get(env, "").strip()
    return [int(float(x)) for x in v.split(",") if x.strip()] if v else None

for key, env in (("ramp_pps", "RAMP_PPS"), ("ramp_sockets", "RAMP_SOCKETS")):
    vals = _nums(env)
    if not vals:
        continue
    hit = 0
    for v in base["vectors"]:
        if key in v:
            v[key] = vals
            hit += 1
    print(f">>> {env}: {vals} (áp cho {hit} vector)")

# DWELL/REPEAT: rút ngắn ô đo cho smoke test. KHÔNG dùng cho số đo chính thức —
# dwell ngắn thì TTM/TTR và p95 đều không đủ mẫu để tin.
# repeat doc duoc o cap scenario; dwell_sec thi KHONG (runner.py:246 chi doc
# cap vector roi den targets.yaml) => phai dat len tung vector.
if os.environ.get("REPEAT", "").strip():
    base["repeat"] = int(float(os.environ["REPEAT"]))
    print(f">>> REPEAT: {base['repeat']}")
if os.environ.get("DWELL", "").strip():
    d = int(float(os.environ["DWELL"]))
    for v in base["vectors"]:
        v["dwell_sec"] = d
    print(f">>> DWELL: {d} (áp cho {len(base['vectors'])} vector)")

yaml.safe_dump(base, io.open(sys.argv[3], "w", encoding="utf-8"),
               allow_unicode=True, sort_keys=False)
PYEOF

ARGS=(--scenario "$MERGED" --targets "$ROOT/common/targets.yaml"
      --out "$ROOT/results/$NAME" --report-format "${FORMAT:-all}")
[ -n "${RATED:-}"   ] && ARGS+=(--rated   "$RATED")
[ -n "${MAX_RPS:-}" ] && ARGS+=(--max-rps "$MAX_RPS")
[ -n "${RAMP:-}"    ] && ARGS+=(--ramp    "$RAMP")
[ "${LIVE:-0}" = "1" ] && ARGS+=(--live)

echo "=============================================================="
echo " KỸ THUẬT : $NAME"
echo " mốc 1x   : ${RATED:-(theo targets.yaml)} rps tấn công"
echo " chế độ   : $([ "${LIVE:-0}" = 1 ] && echo 'LIVE ⚠️ BẮN THẬT' || echo 'DRY-RUN')"
echo "=============================================================="

cd "$ROOT/common"
exec "$PY" main.py "${ARGS[@]}" "$@"
