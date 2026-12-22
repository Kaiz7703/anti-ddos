#!/usr/bin/env bash
# Chuẩn bị node ORIGIN (N3).
# Origin PHẢI sống lâu hơn DUT — nếu không, bạn không phân biệt được
# "DUT fail-open" với "origin chết".
set -euo pipefail

echo "=== [1/4] sysctl co ban ==="
sysctl -w net.core.somaxconn=65535
sysctl -w net.core.netdev_max_backlog=250000
sysctl -w net.ipv4.tcp_max_syn_backlog=65535
sysctl -w net.ipv4.ip_local_port_range="1024 65535"
sysctl -w fs.file-max=2000000

echo "=== [2/4] bo nho socket + thu hoi socket chet ==="
# tcp_mem: TRAN TOAN CUC cho tong bo nho socket TCP, don vi la PAGE 4KB.
#   May 4GB mac dinh ~ "56250 56250 112500" page = 225MB pressure / 450MB high.
#   17-slow-read ton ~70KB/ket noi => 10.000 socket = ~700MB > high.
#   Khi cham high kernel tu choi cap bo nho socket va in:
#     "TCP: out of memory -- consider tuning tcp_mem"
#   Trieu chung GIONG HET "origin khong chiu noi" — ban se quy ket nham cho DUT.
#   196608 page = 768MB (low) / 1GB (pressure) / 1.5GB (high).
sysctl -w net.ipv4.tcp_mem="196608 262144 393216"

# wmem max mac dinh toi 6MB/socket. Voi slow-read (client khong doc), send buffer
# phinh toi da => 10.000 socket co the doi 60GB. Chan tran o 256KB.
sysctl -w net.ipv4.tcp_wmem="4096 16384 262144"

# Origin CO Y khong dat WriteTimeout/ReadTimeout (de DUT la noi chan slowloris).
# => khong co gi tu thu hoi ket noi treo; backstop duy nhat la TCP keepalive,
#    mac dinh 7200s = 2 TIENG. Ctrl-C giua chung => vai nghin socket chet nam lai
#    2 tieng, dau doc MOI o do sau do. Ha xuong 5 phut.
sysctl -w net.ipv4.tcp_keepalive_time=300
sysctl -w net.ipv4.tcp_keepalive_intvl=30
sysctl -w net.ipv4.tcp_keepalive_probes=4

echo "=== [3/4] conntrack ==="
# 15k CPS x 60s TIME_WAIT = 900k entry. Mặc định 262k -> đầy trong vài giây.
if lsmod | grep -q nf_conntrack; then
  sysctl -w net.netfilter.nf_conntrack_max=2000000     # ~300 B/entry => ~600 MB
  sysctl -w net.netfilter.nf_conntrack_buckets=500000 2>/dev/null || true
  # TIME_WAIT mac dinh 120s. 13-cps-flood o bac 25.000 CPS:
  #   25.000 x 120 = 3.000.000 entry > 2.000.000 => "table full, dropping packet"
  #   => ket noi moi bi drop, nhin y het origin sap. Ha xuong 30s => 750k entry.
  sysctl -w net.netfilter.nf_conntrack_tcp_timeout_time_wait=30
  echo "  nf_conntrack_max=2000000 (RAM ~600MB), time_wait=30s"
  echo "  theo dõi khi chạy: watch -n1 'cat /proc/sys/net/netfilter/nf_conntrack_count'"
else
  echo "  nf_conntrack chưa load — không cần chỉnh"
fi

echo "=== [4/4] ulimit ==="
ulimit -n 1048576 || true
grep -q "nofile 1048576" /etc/security/limits.conf 2>/dev/null || \
  echo "* - nofile 1048576" >> /etc/security/limits.conf

echo
echo "XONG."
echo "  Tren N3 (origin, sau DUT):   cd common/origin && docker compose --profile origin  up -d --build"
echo "  Tren N2 (monitor, truoc DUT): cd common/origin && docker compose --profile monitor up -d"
echo "  ^ KHONG gop lam mot: blackbox phai probe TU PHIA TRUOC DUT, neu khong TTM/TTR sai."
echo "Kiem tra: curl -s localhost:8080/stats | head"
