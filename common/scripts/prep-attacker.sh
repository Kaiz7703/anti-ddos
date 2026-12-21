#!/usr/bin/env bash
# Chuẩn bị node ATTACKER (N1/N4/N5).
# Thiếu bước này, bạn sẽ đo nhầm trần của chính máy mình thành trần của DUT.
#
# Dùng:  sudo ./prep-attacker.sh <iface> <so_ip_alias> <base_cidr>
#   vd:  sudo ./prep-attacker.sh eth0 24 10.99.1      (24 alias MOI generator)
set -euo pipefail

IFACE="${1:-eth0}"
N_ALIAS="${2:-24}"         # 24 MOI generator (N1 va N4) = 48 tong.
                           # A4 dinh 25.000 CPS / 1.075 = 23. Xem techniques/13-cps-flood/README.md.
BASE="${3:-10.99.1}"
START_HOST=20

echo "=== [1/5] sysctl ==="
sysctl -w net.ipv4.ip_local_port_range="1024 65535"   # 28k -> 64k port
sysctl -w net.ipv4.tcp_tw_reuse=1
sysctl -w net.ipv4.tcp_fin_timeout=15
sysctl -w net.core.somaxconn=65535
sysctl -w net.ipv4.tcp_max_syn_backlog=65535
sysctl -w net.core.rmem_max=16777216
sysctl -w net.core.wmem_max=16777216
sysctl -w fs.file-max=2000000

echo "=== [2/5] ulimit ==="
ulimit -n 1048576 || echo "  ! đặt trong /etc/security/limits.conf nếu lỗi"
grep -q "nofile 1048576" /etc/security/limits.conf 2>/dev/null || \
  echo "* - nofile 1048576" >> /etc/security/limits.conf

echo "=== [3/5] tắt conntrack trên attacker ==="
# conntrack đầy ở attacker => ATTACKER tự drop, bạn tưởng DUT chặn.
if lsmod | grep -q nf_conntrack; then
  iptables -t raw -C OUTPUT -j NOTRACK 2>/dev/null || iptables -t raw -A OUTPUT -j NOTRACK
  echo "  đã NOTRACK (hoặc: modprobe -r nf_conntrack)"
else
  echo "  nf_conntrack chưa load — tốt"
fi

echo "=== [4/5] cấp $N_ALIAS IP alias trên $IFACE ==="
# Trần CPS mỗi IP ~ 64.511 port / 60s TIME_WAIT ~ 1.075 CPS
for i in $(seq 0 $((N_ALIAS - 1))); do
  IP="${BASE}.$((START_HOST + i))"
  ip addr add "${IP}/24" dev "$IFACE" 2>/dev/null && echo "  + $IP" || echo "  = $IP (đã có)"
done
echo "  => trần CPS lý thuyết: ~$((N_ALIAS * 1075)) CPS"

echo "=== [5/5] multi-queue + kiểm tra tool ==="
ethtool -L "$IFACE" combined "$(nproc)" 2>/dev/null || echo "  (NIC không hỗ trợ -L, bỏ qua)"
for t in vegeta hping3 slowhttptest k6 sar; do
  command -v "$t" >/dev/null && echo "  ✓ $t" || echo "  ✗ $t THIẾU"
done
echo
echo "XONG. Kiểm tra lại: ip -br addr show $IFACE ; sysctl net.ipv4.ip_local_port_range"
