"""Adapter cho common/attack/slow_http.py — low-and-slow CO tiem Cookie.

Dung khi DUT bat cong thu thach: slowhttptest khong co tuy chon chen header tuy y
nen khong gui duoc Cookie. Ke thua SlowHttpTestAdapter de dung lai nguyen bo parse
CSV (dinh dang xuat ra co y lam trung).

Chon cong cu nao:
  15-slowloris   -> slowhttptest VAN DUNG DUOC (header khong bao gio hoan chinh
                    nen request chua toi tang kiem cookie)
  16-slow-post   -> slow_py (header hoan chinh truoc khi nho giot body)
  17-slow-read   -> slow_py BAT BUOC (khong cookie thi chi doc cham trang
                    challenge ~177 byte thay vi /static 64 KB)
"""
from __future__ import annotations

import os
import shlex
import sys

from .slowhttptest import SlowHttpTestAdapter

_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "attack", "slow_http.py")


class SlowPyAdapter(SlowHttpTestAdapter):
    name = "slow_py"
    license = "same-repo"

    def preflight(self) -> None:
        if not os.path.exists(_SCRIPT):
            raise RuntimeError(f"khong thay {_SCRIPT}")

    def build_cmd(self, target: str, params: dict) -> str:
        vector = params.get("vector", "slowloris")
        if vector not in self.MODES:
            raise ValueError(f"slow_py không hỗ trợ '{vector}'")

        conns = int(params["step"])                 # step = SỐ SOCKET
        dwell = int(params.get("dwell_sec", 60))
        path = params.get("path", "/health")
        if vector == "slow_post":
            path = params.get("post_path", "/api/post")
        url = f"{target.rstrip('/')}{path}"

        # Giữ nguyên tên file để parser CSV và cột slow_connected_max dùng lại được.
        self._stat_prefix = self._log_path(f"attack-slowhttp-{vector}")

        # -r cua slowhttptest kep o 500 lam TTM bi thoi phong (10.000/500 = 20s moi
        # mo het). O day mo trong ~10s bat ke so socket.
        rate = max(50, conns // 10)

        cmd = (f"{shlex.quote(sys.executable)} {shlex.quote(_SCRIPT)} "
               f"--url {shlex.quote(url)} --mode {vector} "
               f"--conns {conns} --rate {rate} --duration {dwell} "
               f"--interval {params.get('interval_sec', 10)} "
               f"--out {shlex.quote(self._stat_prefix)}")
        if params.get("cookie"):
            cmd += f" --cookie {shlex.quote(params['cookie'])}"
        if params.get("laddr"):
            cmd += f" --laddr {params['laddr']}"
        if url.startswith("https") and params.get("tls_insecure", True):
            cmd += " --insecure"
        return cmd
