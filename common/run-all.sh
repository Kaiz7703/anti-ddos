#!/usr/bin/env bash
# ============================================================================
# Chạy NHIỀU kỹ thuật liên tiếp.
#
#     ./common/run-all.sh                       # tất cả, DRY-RUN
#     LIVE=1 ./common/run-all.sh                # tất cả, bắn thật
#     RATED=30000 LIVE=1 ./common/run-all.sh    # mốc 30k cho các kỹ thuật đơn vị rps
#     ./common/run-all.sh 00 10 15              # chỉ các kỹ thuật có tiền tố này
#
# Mọi biến của run-technique.sh (RATED, MAX_RPS, RAMP, RAMP_PPS, RAMP_SOCKETS,
# LIVE, FORMAT) đều truyền thẳng xuống.
#
# ⚠️ Thứ tự KHÔNG tuỳ tiện: 00-legit-baseline phải chạy TRƯỚC mọi kỹ thuật khác
#    vì nó tạo MẪU SỐ của Capacity Retention. Script tự đưa nó lên đầu.
# ============================================================================
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mapfile -t ALL < <(find techniques -mindepth 1 -maxdepth 1 -type d | sort)
SEL=()
if [ $# -gt 0 ]; then
  for pat in "$@"; do
    for d in "${ALL[@]}"; do
      case "$(basename "$d")" in "$pat"*) SEL+=("$d");; esac
    done
  done
else
  SEL=("${ALL[@]}")
fi
[ ${#SEL[@]} -gt 0 ] || { echo "Không khớp kỹ thuật nào."; exit 1; }

# 00-legit-baseline luôn chạy đầu: nó là mẫu số của Capacity Retention.
ORDERED=(); for d in "${SEL[@]}"; do
  case "$(basename "$d")" in 00-*) ORDERED=("$d" "${ORDERED[@]:-}");; *) ORDERED+=("$d");; esac
done
ORDERED=($(printf '%s\n' "${ORDERED[@]}" | awk 'NF'))

echo "Sẽ chạy ${#ORDERED[@]} kỹ thuật, chế độ $([ "${LIVE:-0}" = 1 ] && echo LIVE || echo DRY-RUN):"
printf '  - %s\n' "${ORDERED[@]#techniques/}"
if [ "${LIVE:-0}" = "1" ]; then
  echo
  read -r -p "BẮN THẬT. Gõ 'yes' để tiếp tục: " ok
  [ "$ok" = "yes" ] || { echo "Huỷ."; exit 1; }
fi

OK=0; BAD=()
for d in "${ORDERED[@]}"; do
  n="$(basename "$d")"
  echo; echo "################ $n ################"
  if bash "$ROOT/common/run-technique.sh" "$d"; then
    OK=$((OK+1))
  else
    BAD+=("$n")
    echo "!!! $n THẤT BẠI — tiếp tục kỹ thuật sau"
  fi
done

echo; echo "=============================================================="
echo " Xong: $OK thành công, ${#BAD[@]} thất bại"
[ ${#BAD[@]} -gt 0 ] && printf '   thất bại: %s\n' "${BAD[@]}"
echo " Kết quả: $ROOT/results/<ky-thuat>/<timestamp>/report.md"
echo "=============================================================="
[ ${#BAD[@]} -eq 0 ]
