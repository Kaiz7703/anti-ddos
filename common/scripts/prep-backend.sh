#!/usr/bin/env bash
# Chuẩn bị node ORIGIN (N3).
# Origin PHẢI sống lâu hơn DUT — nếu không, bạn không phân biệt được
# "DUT fail-open" với "origin chết".
set -euo pipefail

echo "=== [1/3] sysctl ==="
sysctl -w net.core.somaxconn=65535
sysctl -w net.core.netdev_max_backlog=250000
sysctl -w net.ipv4.tcp_max_syn_backlog=65535
sysctl -w net.ipv4.ip_local_port_range="1024 65535"
sysctl -w fs.file-max=2000000

echo "=== [2/3] conntrack ==="
# 15k CPS x 60s TIME_WAIT = 900k entry. Mặc định 262k -> đầy trong vài giây.
if lsmod | grep -q nf_conntrack; then
  sysctl -w net.netfilter.nf_conntrack_max=2000000     # ~300 B/entry => ~600 MB
  sysctl -w net.netfilter.nf_conntrack_buckets=500000 2>/dev/null || true
  echo "  nf_conntrack_max=2000000 (RAM ~600MB)"
  echo "  theo dõi khi chạy: watch -n1 'cat /proc/sys/net/netfilter/nf_conntrack_count'"
else
  echo "  nf_conntrack chưa load — không cần chỉnh"
fi

echo "=== [3/3] ulimit ==="
ulimit -n 1048576 || true
grep -q "nofile 1048576" /etc/security/limits.conf 2>/dev/null || \
  echo "* - nofile 1048576" >> /etc/security/limits.conf

echo
echo "XONG."
echo "  Tren N3 (origin, sau DUT):   cd common/origin && docker compose --profile origin  up -d --build"
echo "  Tren N2 (monitor, truoc DUT): cd common/origin && docker compose --profile monitor up -d"
echo "  ^ KHONG gop lam mot: blackbox phai probe TU PHIA TRUOC DUT, neu khong TTM/TTR sai."
echo "Kiem tra: curl -s localhost:8080/stats | head"
