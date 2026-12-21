#!/usr/bin/env bash
# ============================================================================
# PREFLIGHT — chạy TRƯỚC mỗi đợt test (và trước Bước 0).
#
# Kiểm tra 10 điều kiện mà nếu thiếu, bài test vẫn CHẠY nhưng SỐ ĐO SAI và
# bạn sẽ không biết. Mỗi mục in [OK] / [WARN] / [FAIL] + cách sửa.
#
# Chạy trên N2 (controller).  Dùng:
#   sudo DUT=10.99.1.10 ORIGIN=10.99.2.10:8080 ./common/scripts/01-preflight.sh
# ============================================================================
set -uo pipefail

DUT="${DUT:-10.99.1.10}"
ORIGIN="${ORIGIN:-10.99.2.10:8080}"
IFACE="${IFACE:-eth0}"
PROM="${PROM:-http://127.0.0.1:9090}"
TARGETS="${TARGETS:-common/targets.yaml}"
ORIGIN_HOST="${ORIGIN%%:*}"

PASS=0; WARN=0; FAIL=0
ok()   { echo "  [OK]   $*"; PASS=$((PASS+1)); }
warn() { echo "  [WARN] $*"; WARN=$((WARN+1)); }
bad()  { echo "  [FAIL] $*"; FAIL=$((FAIL+1)); }
hdr()  { echo; echo "=== $* ==="; }

echo "PREFLIGHT  DUT=$DUT  ORIGIN=$ORIGIN  iface=$IFACE"

# ---------------------------------------------------------------- 1. CÔ LẬP
hdr "1/10 Cô lập mạng (điều kiện pháp lý — FAIL là DỪNG)"
if timeout 4 getent hosts example.com >/dev/null 2>&1; then
  bad "DNS phân giải được tên ngoài ⇒ lab CÓ THỂ đang nối internet. DỪNG LẠI."
else
  ok "DNS không phân giải được tên ngoài"
fi
if timeout 4 ping -c1 -W2 1.1.1.1 >/dev/null 2>&1; then
  bad "ping được 1.1.1.1 ⇒ CÓ route ra internet. DỪNG LẠI — gỡ default route trước."
else
  ok "không ping được 1.1.1.1"
fi

# -------------------------------------------------------------- 2. CỜ AN TOÀN
hdr "2/10 Cờ an toàn trong $TARGETS"
if [ -f "$TARGETS" ]; then
  grep -qE '^authorized:[[:space:]]*true'          "$TARGETS" && ok "authorized: true" \
    || warn "authorized != true — --live sẽ bị từ chối (đúng, nếu chưa có uỷ quyền)"
  grep -qE '^isolated_confirmed:[[:space:]]*true'  "$TARGETS" && ok "isolated_confirmed: true" \
    || warn "isolated_confirmed != true — --live sẽ bị từ chối"
else
  bad "không thấy $TARGETS — chạy script từ thư mục gốc của repo"
fi

# ------------------------------------------------------------ 3. DUT QUA L7
hdr "3/10 DUT phản hồi (đường QUA DUT — nuôi TTM/TTR)"
C=$(curl -s -o /dev/null -w '%{http_code}' --max-time 4 "http://$DUT/health" 2>/dev/null)
case "$C" in
  200) ok "GET http://$DUT/health → 200" ;;
  000) bad "không kết nối được tới DUT $DUT — kiểm tra VIP / đấu nối segment A" ;;
  *)   warn "DUT trả $C (không phải 200) — blackbox_dut sẽ báo probe_success=0 ngay từ baseline" ;;
esac

# ------------------------------------------------------------- 4. BYPASS
hdr "4/10 Đường BYPASS tới origin (quy kết hop — KHÔNG được đi qua DUT)"
C=$(curl -s -o /dev/null -w '%{http_code}' --max-time 4 "http://$ORIGIN/health" 2>/dev/null)
if [ "$C" = "200" ]; then
  ok "GET http://$ORIGIN/health → 200"
  if command -v traceroute >/dev/null; then
    if traceroute -n -m 5 -w 1 "$ORIGIN_HOST" 2>/dev/null | grep -q "$DUT"; then
      bad "traceroute tới origin CÓ đi qua $DUT ⇒ KHÔNG phải bypass thật."
      echo "         → blackbox_bypass sẽ chết cùng DUT và bạn mất khả năng quy kết."
      echo "         → dựng NIC/route riêng tới 10.99.2.0/24 (README.md ở gốc, mục Topology)."
    else
      ok "traceroute tới origin KHÔNG qua DUT — bypass hợp lệ"
    fi
  else
    warn "thiếu traceroute — không xác minh được bypass có vòng qua DUT không"
  fi
else
  bad "origin không phản hồi qua bypass (HTTP $C) — chưa có đường bypass, hoặc origin chưa chạy"
fi

# ------------------------------------------------------------ 5. ORIGIN API
hdr "5/10 API đếm của origin (nguồn drop-ratio)"
S=$(curl -s --max-time 4 "http://$ORIGIN/stats" 2>/dev/null)
if echo "$S" | grep -q '"total"'; then
  ok "/stats trả JSON: $(echo "$S" | head -c 120)"
  curl -s -X POST --max-time 4 "http://$ORIGIN/reset" >/dev/null 2>&1 \
    && ok "/reset hoạt động" || warn "/reset không phản hồi — counter sẽ cộng dồn giữa các ô đo"
  curl -s --max-time 4 "http://$ORIGIN/metrics" 2>/dev/null | grep -q origin_requests_total \
    && ok "/metrics có origin_requests_total" || warn "/metrics thiếu origin_requests_total"
else
  bad "/stats không trả JSON ⇒ KHÔNG tính được drop-ratio (chỉ số cốt lõi)."
  echo "         → cd backend && docker compose --profile origin up -d --build"
fi

# ------------------------------------------------------- 6. POST đọc hết body
hdr "6/10 Origin ĐỌC HẾT body POST (nếu không, mọi số đo POST đều sai)"
R=$(curl -s -o /dev/null -w '%{http_code}' --max-time 4 \
      -H 'Content-Type: application/json' \
      --data-binary "$(head -c 4096 /dev/zero | tr '\0' 'a')" \
      "http://$ORIGIN/api/post" 2>/dev/null)
[ "$R" = "200" ] && ok "POST 4KB → 200 (không RST)" \
  || bad "POST 4KB → $R — A2/B2 sẽ cho số rác. Dùng origin.go, KHÔNG dùng nginx 'return 200'."

# ------------------------------------------------------------ 7. PROMETHEUS
hdr "7/10 Prometheus + 2 job blackbox"
U=$(curl -s --max-time 4 "$PROM/api/v1/query?query=up" 2>/dev/null)
if echo "$U" | grep -q '"status":"success"'; then
  ok "Prometheus trả lời ở $PROM"
  for J in blackbox_dut blackbox_bypass origin node; do
    if echo "$U" | grep -q "\"job\":\"$J\""; then
      echo "$U" | grep -o "{[^}]*\"job\":\"$J\"[^}]*}[^]]*" | grep -q '"1"' \
        && ok "job $J: up=1" || bad "job $J: up=0 — Prometheus không scrape được"
    else
      bad "thiếu job $J trong Prometheus"
    fi
  done
else
  bad "Prometheus không phản hồi ở $PROM ⇒ KHÔNG đo được TTM/TTR."
  echo "         → cd backend && docker compose --profile monitor up -d"
fi

# -------------------------------------------------------- 8. ATTACKER TUNING
hdr "8/10 Tuning máy đang chạy script (lặp lại trên N1/N5)"
PR=$(sysctl -n net.ipv4.ip_local_port_range 2>/dev/null | tr -s ' \t' ' ')
if [ "$PR" = "1024 65535" ]; then
  ok "ip_local_port_range = $PR"
else
  warn "ip_local_port_range = '$PR' (nên '1024 65535') → scripts/prep-attacker.sh"
fi

NF=$(ulimit -n)
if [ "$NF" = "unlimited" ] || { [ -n "$NF" ] && [ "$NF" -ge 1048576 ] 2>/dev/null; }; then
  ok "ulimit -n = $NF"
else
  warn "ulimit -n = $NF (cần >=1048576 cho 10k socket của B1/B2/B3)"
fi

ALIAS=$(ip -br addr show "$IFACE" 2>/dev/null | tr ' ' '\n' | grep -c '^10\.99\.' || true)
if [ "${ALIAS:-0}" -ge 24 ]; then
  ok "$ALIAS địa chỉ trên $IFACE (cần >=24 cho A4 ở 25.000 CPS)"
else
  warn "chỉ $ALIAS địa chỉ trên $IFACE → sudo ./scripts/prep-attacker.sh $IFACE 24 10.99.1"
fi

# RAM cho k6: legit 500 rps x think 2s = 1.000 VU ~ 3 GB
FREE_MB=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo 2>/dev/null)
if [ -n "${FREE_MB:-}" ]; then
  if [ "$FREE_MB" -ge 2560 ]; then
    ok "RAM trống ${FREE_MB} MB (k6 750 VU @ think 1s cần ~2,3 GB)"
  else
    warn "RAM trống chỉ ${FREE_MB} MB — k6 750 VU cần ~2,3 GB."
    echo "         → đặt legit.max_vus trong common/scenario-defaults.yaml để chặn trần VU"
  fi
fi

# ----------------------------------------------------------- 9. ĐỒNG HỒ
hdr "9/10 Đồng hồ (TTM/TTR đo theo giây — lệch 1s là sai 1s)"
if command -v timedatectl >/dev/null && timedatectl show 2>/dev/null | grep -q 'NTPSynchronized=yes'; then
  ok "NTP đã đồng bộ"
else
  warn "NTP chưa đồng bộ — so giờ tay giữa N1/N2/N3 trước khi chạy"
fi

# ------------------------------------------------------------- 10. TOOL
hdr "10/10 Công cụ"
for t in vegeta hping3 slowhttptest k6 curl; do
  command -v "$t" >/dev/null && ok "$t" || bad "$t THIẾU → scripts/prep-attacker.sh"
done
command -v sar >/dev/null && ok "sar" || warn "sar thiếu (sysstat) — không có CPU generator trong báo cáo"

# ------------------------------------------------------------------ TỔNG
echo
echo "================================================"
echo "  OK: $PASS   WARN: $WARN   FAIL: $FAIL"
echo "================================================"
if [ "$FAIL" -gt 0 ]; then
  echo "  ⛔ CÓ $FAIL mục FAIL — sửa xong hãy chạy Bước 0. Chạy tiếp sẽ cho số đo không quy kết được."
  exit 1
fi
[ "$WARN" -gt 0 ] && echo "  ⚠️  $WARN cảnh báo — đọc kỹ trước khi tin số đo."
echo "  → Bước tiếp: DUT=$DUT ORIGIN=$ORIGIN ./common/scripts/00-measure-ceiling.sh"
exit 0
