#!/usr/bin/env bash
# In ra cookie thử thách, dùng ĐÚNG hàm harvest mà orchestrator dùng.
#
#     C=$(./common/scripts/get-cookie.sh) && echo "$C"
#
# Vì sao không dùng `curl ... | grep`: harvest() đọc cả header Set-Cookie lẫn
# thân response, bám `cookie_regex` trong targets.yaml, và tự gắn -laddr + bỏ
# qua cert tự ký. Một pipeline grep viết tay hụt bất kỳ chi tiết nào trong số
# đó là trả về chuỗi rỗng mà không báo lỗi — rồi mọi phép đo sau đó sai lặng lẽ.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3 python py; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys' >/dev/null 2>&1; then
      PY="$c"; break
    fi
  done
fi
[ -n "$PY" ] || { echo "khong tim thay python" >&2; exit 1; }

exec "$PY" - "$ROOT" <<'PYEOF'
import io, os, sys
root = sys.argv[1]
sys.path.insert(0, os.path.join(root, "common"))
import yaml
from orchestrator.challenge import DEFAULT_PATTERN, harvest

t = yaml.safe_load(io.open(os.path.join(root, "common", "targets.yaml"),
                           encoding="utf-8"))
ch = t.get("challenge") or {}
if not ch.get("enabled"):
    sys.exit("challenge.enabled = false trong targets.yaml")

r = harvest(ch.get("url") or t["dut_url"],
            laddr=t.get("attacker_laddr"),
            pattern=ch.get("cookie_regex") or DEFAULT_PATTERN,
            insecure=bool(t.get("tls_insecure", True)))
if not r.get("cookie"):
    print(f"KHONG lay duoc cookie: {r.get('error')} (status={r.get('status')})",
          file=sys.stderr)
    sys.exit(1)
print(r["cookie"])                      # stdout CHI co cookie, de $( ) bat
print(f"nguon: {r['source']}", file=sys.stderr)
PYEOF
