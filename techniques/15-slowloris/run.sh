#!/usr/bin/env bash
# Chạy kỹ thuật này. Xem README.md cùng thư mục.
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/common/run-technique.sh" \
     "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" "$@"
