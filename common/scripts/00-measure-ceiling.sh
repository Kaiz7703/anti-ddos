#!/usr/bin/env bash
# ============================================================================
# BƯỚC 0 — ĐO TRẦN TỪNG HOP. KHÔNG ĐƯỢC BỎ QUA.
#
# Kết quả đo = min của mọi hop. Phải biết trần của RIG và ORIGIN trước, nếu không
# bạn sẽ gán nhầm giới hạn của chính mình cho DUT.
#
# DUT có HAI rating độc lập, script này đo RIÊNG từng cái:
#   §2a trần LEGIT  (~500 rps)    -> measured_legit_rps = MẪU SỐ Capacity Retention
#   §2b trần TẤN CÔNG (~50.000)   -> measured_mitigation_rps
#
# Dùng:  DUT=10.99.1.10 ORIGIN=10.99.2.10:8080 ./00-measure-ceiling.sh
# ============================================================================
set -uo pipefail

DUT="${DUT:-10.99.1.10}"
ORIGIN="${ORIGIN:-10.99.2.10:8080}"
IFACE="${IFACE:-eth0}"
OUT="${OUT:-ceiling-$(date -u +%Y%m%dT%H%M%SZ).md}"
DUR="${DUR:-20}"

say() { echo -e "$*" | tee -a "$OUT"; }

say "# Bước 0 — Trần hạ tầng"
say "- Thời điểm: $(date -u +%FT%TZ)"
say "- DUT: \`$DUT\` · Origin bypass: \`$ORIGIN\` · iface: \`$IFACE\`\n"

# ---------------------------------------------------------------- 1. ORIGIN
say "## 1. Trần ORIGIN (bypass, không qua DUT)"
say "Đỉnh ramp lab = 62.500 rps. Origin phải sống sót ở mức đó để còn bắt được"
say "fail-open; lý tưởng dư 3x (≈190.000 rps).\n"
say "| rps yêu cầu | đạt được | success% | p95 ms |"
say "|---:|---:|---:|---:|"
printf 'GET http://%s/static\n' "$ORIGIN" > /tmp/t_origin.txt
for r in 1000 5000 10000 25000 50000 65000 100000 150000; do
  J=$(vegeta attack -targets=/tmp/t_origin.txt -rate=$r -duration=${DUR}s -keepalive \
      -timeout=2s -max-workers=20000 2>/dev/null | vegeta report -type=json 2>/dev/null)
  [ -z "$J" ] && break
  ACH=$(echo "$J" | grep -o '"rate":[0-9.]*'    | cut -d: -f2 | cut -d. -f1)
  SUC=$(echo "$J" | grep -o '"success":[0-9.]*' | cut -d: -f2)
  P95=$(echo "$J" | grep -o '"p95":[0-9]*'      | cut -d: -f2)
  say "| $r | ${ACH:-?} | $(awk "BEGIN{printf \"%.1f\", ${SUC:-0}*100}") | $(awk "BEGIN{printf \"%.0f\", ${P95:-0}/1000000}") |"
  awk "BEGIN{exit !(${SUC:-0} < 0.98)}" && { say "\n→ **Origin gãy ở ~$r rps.**"; break; }
done

# ------------------------------------------------------------------- 2. DUT
say "\n## 2a. Trần LEGIT qua DUT — ⭐ MẪU SỐ của Capacity Retention"
say "DUT công bố proxy được **500 rps hợp lệ**. Đo xem con số đó có thật không."
say "Không đạt 500 ngay cả khi KHÔNG bị tấn công ⇒ datasheet sai từ dòng đầu,"
say "và mọi tỉ lệ Retention sau đó phải đọc kèm ghi chú này.\n"
say "| rps yêu cầu | đạt được | success% | p95 ms | status codes |"
say "|---:|---:|---:|---:|---|"
printf 'GET http://%s/static\n' "$DUT" > /tmp/t_dut.txt
# Bậc mịn quanh 500 — xác định điểm cắt CHÍNH XÁC của trục HỢP LỆ.
for r in 100 200 300 400 500 600 750 1000 1500 2000 3000; do
  J=$(vegeta attack -targets=/tmp/t_dut.txt -rate=$r -duration=${DUR}s -keepalive \
      -timeout=2s -max-workers=20000 2>/dev/null | vegeta report -type=json 2>/dev/null)
  [ -z "$J" ] && break
  ACH=$(echo "$J" | grep -o '"rate":[0-9.]*'    | cut -d: -f2 | cut -d. -f1)
  SUC=$(echo "$J" | grep -o '"success":[0-9.]*' | cut -d: -f2)
  P95=$(echo "$J" | grep -o '"p95":[0-9]*'      | cut -d: -f2)
  ST=$(echo "$J"  | grep -o '"status_codes":{[^}]*}' | sed 's/"status_codes"://')
  say "| $r | ${ACH:-?} | $(awk "BEGIN{printf \"%.1f\", ${SUC:-0}*100}") | $(awk "BEGIN{printf \"%.0f\", ${P95:-0}/1000000}") | \`${ST:-?}\` |"
  awk "BEGIN{exit !(${SUC:-0} < 0.95)}" && { say "\n→ **DUT gãy ở ~$r rps.**"; break; }
done
say "\n**→ GHI LẠI CPU CỦA DUT NGAY LÚC GÃY.** Cách đọc:"
say "| Quan sát | Kết luận | Hành động |"
say "|---|---|---|"
say "| Gãy đúng ~500 | datasheet đúng | \`measured_legit_rps: 500\` |"
say "| Gãy **dưới** 500 | **datasheet SAI** ở con số dễ kiểm chứng nhất | điền trần thật, ghi rõ trang đầu báo cáo (README của 00-legit-baseline) |"
say "| Mượt qua 2.000 rps | 500 chỉ là mức cam kết/SLA | điền trần thật — Retention sẽ rộng rãi hơn |"

# -------------------------------------------------- 2b. TRẦN HẤP THỤ TẤN CÔNG
say "\n## 2b. Trần HẤP THỤ TẤN CÔNG (~50.000 rps)"
say "Trục này KHÔNG đo bằng sweep đơn lẻ được: 'tấn công' là thứ do DUT phân loại,"
say "nên nó chỉ có nghĩa khi có legit chạy song song để xem cái gì SỐNG SÓT."
say "⇒ Đo bằng chính ma trận: \`python3 main.py --live --only A2-post-flood\`"
say "   Bậc cao nhất mà legit 500 rps còn ≥99% chính là \`measured_mitigation_rps\`.\n"
say "Ở đây chỉ kiểm tra RIG có sinh nổi 62.500 rps không (đỉnh ramp lab):\n"
say "| rps yêu cầu | đạt được | success% | lỗi |"
say "|---:|---:|---:|---|"
for r in 25000 50000 62500; do
  J=$(vegeta attack -targets=/tmp/t_dut.txt -rate=$r -duration=10s -keepalive \
      -timeout=2s -max-workers=60000 2>/dev/null | vegeta report -type=json 2>/dev/null)
  [ -z "$J" ] && break
  ACH=$(echo "$J" | grep -o '"rate":[0-9.]*'    | cut -d: -f2 | cut -d. -f1)
  SUC=$(echo "$J" | grep -o '"success":[0-9.]*' | cut -d: -f2)
  ERR=$(echo "$J" | grep -o '"errors":\[[^]]*\]' | head -c 100)
  say "| $r | ${ACH:-?} | $(awk "BEGIN{printf \"%.1f\", ${SUC:-0}*100}") | \`${ERR:-none}\` |"
  if [ -n "${ACH:-}" ] && awk "BEGIN{exit !($ACH < $r * 0.95)}"; then
    say "\n→ ⚠️ **RIG không giữ nổi $r rps** (chỉ đạt $ACH). Đây là trần GENERATOR."
    say "  Kiểm tra: đủ 2 node vegeta chưa? link đã bao nhiêu %? (README của 10-http-get-flood)"
    break
  fi
done

# ------------------------------------------------------------------- 3. CPS
say "\n## 3. Trần CPS (không keep-alive)"
say "Proxy thường gãy ở **CPS** trước khi gãy ở rps.\n"
say "| CPS yêu cầu | đạt được | success% | lỗi |"
say "|---:|---:|---:|---|"
for r in 500 1000 2500 5000 10000 25000; do
  J=$(vegeta attack -targets=/tmp/t_dut.txt -rate=$r -duration=${DUR}s -keepalive=false \
      -timeout=2s -max-workers=20000 2>/dev/null | vegeta report -type=json 2>/dev/null)
  [ -z "$J" ] && break
  ACH=$(echo "$J" | grep -o '"rate":[0-9.]*'    | cut -d: -f2 | cut -d. -f1)
  SUC=$(echo "$J" | grep -o '"success":[0-9.]*' | cut -d: -f2)
  ERR=$(echo "$J" | grep -o '"errors":\[[^]]*\]' | head -c 120)
  say "| $r | ${ACH:-?} | $(awk "BEGIN{printf \"%.1f\", ${SUC:-0}*100}") | \`${ERR:-none}\` |"
  case "$ERR" in
    *"cannot assign requested address"*)
      say "\n→ ⚠️ **CẠN EPHEMERAL PORT Ở ATTACKER — không phải DUT chặn.** Thêm IP alias: \`prep-attacker.sh $IFACE 24\`"; break;;
  esac
  awk "BEGIN{exit !(${SUC:-0} < 0.95)}" && { say "\n→ **DUT gãy ở ~$r CPS.**"; break; }
done

# ------------------------------------------------------- 4. NIC pps attacker
say "\n## 4. Trần NIC + trần hping3 của attacker (pps)"
say "Đây là bậc DUY NHẤT trong ma trận có thể chạm trần GENERATOR thay vì DUT"
say "(D1 ramp tới 50k pps, hping3 chạy 1 luồng ~30-60k pps). Phải đo, đừng đoán.\n"

# tx packets, đọc từ sysfs (ổn định hơn parse /proc/net/dev theo số cột)
tx_pkts() {
  if [ -r "/sys/class/net/$IFACE/statistics/tx_packets" ]; then
    cat "/sys/class/net/$IFACE/statistics/tx_packets"
  else
    # fallback: bỏ phần tới dấu ':' rồi lấy cột 10 = tx packets
    awk -v i="$IFACE" '$0 ~ i":" {sub(/^.*:/, ""); print $10; exit}' /proc/net/dev
  fi
}

if command -v hping3 >/dev/null; then
  # $ORIGIN có dạng host:port — hping3 chỉ nhận HOST, cắt port đi
  ORIGIN_HOST="${ORIGIN%%:*}"
  P0=$(tx_pkts)
  timeout 10 hping3 --udp -p 9 --flood "$ORIGIN_HOST" >/dev/null 2>&1 || true
  P1=$(tx_pkts)
  if [ -n "${P0:-}" ] && [ -n "${P1:-}" ] && [ "$P1" -gt "$P0" ]; then
    PPS=$(( (P1 - P0) / 10 ))
    say "- tx pps đo được (hping3 --flood, 1 luồng): **$PPS pps**"
    say "- → điền vào \`common/targets.yaml → nic_ceiling_pps: $PPS\`"
    if [ "$PPS" -lt 50000 ]; then
      say "- ⚠️ **$PPS < 50.000** ⇒ bậc 50k pps của **D1** là trần GENERATOR, không phải DUT."
      say "  Hạ \`ramp_pps\` của D1 xuống \`[5000, 20000]\`, hoặc chia tải ra nhiều node."
    fi
  else
    say "- ⚠️ không đọc được counter tx_packets của \`$IFACE\` — kiểm tra lại tên iface."
  fi
else
  say "- hping3 chưa cài, bỏ qua. **Không có số này thì bậc 50k pps của D1 không đáng tin.**"
fi

# --------------------------------------------------- 5. Concurrent (origin)
say "\n## 5. Trần concurrent connection"
say "- Đỉnh origin ghi nhận: \`curl -s http://$ORIGIN/stats | grep peak_concurrent\`"
say "- Đo trần DUT bằng techniques/15-slowloris và 16-slow-post-rudy."

say "\n---\n## Điền vào common/targets.yaml"
say '```yaml'
say "dut_profile:"
say "  measured_legit_rps: <§2a>        # ⭐ MẪU SỐ của Capacity Retention"
say "  measured_mitigation_rps: <chạy ma trận, xem §2b>"
say "  measured_cps: <§3>"
say "  cpu_at_break_pct: <đọc trên DUT>"
say "  break_status_code: <§2 cột status>"
say "nic_ceiling_pps: <§4>"
say "origin_ceiling_rps: <§1>"
say '```'
echo; echo ">>> Báo cáo đã ghi: $OUT"
