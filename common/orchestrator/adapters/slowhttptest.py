"""Adapter slowhttptest — B1 Slowloris · B2 Slow POST (RUDY) · B3 Slow Read.

VÌ SAO LÀ P0: ba vector này tấn công trục **concurrent connection**, hoàn toàn độc lập
với rating rps. Một DUT throttle ở 500 rps KHÔNG được bảo vệ chút nào trước chúng.
Chi phí sinh tải gần bằng 0: 10k socket ≈ 100 MB RAM, <1 core — rẻ nhất trong cả bộ test,
mà khả năng hạ DUT cao nhất.
"""
from __future__ import annotations
import shlex

from .base import ToolAdapter


class SlowHttpTestAdapter(ToolAdapter):
    name = "slowhttptest"
    license = "Apache-2.0"

    MODES = {
        "slowloris": "-H",   # nhỏ giọt header, không bao giờ kết thúc request
        "slow_post": "-B",   # RUDY: Content-Length lớn, gửi body từng byte
        "slow_read": "-X",   # đọc response cực chậm, ép server giữ buffer
    }

    def preflight(self) -> None:
        if not self._has_binary("slowhttptest"):
            raise RuntimeError(
                "slowhttptest chưa cài (apt install slowhttptest). "
                "Cần ulimit -n ≥ 65535 cho ≥10k socket."
            )

    def build_cmd(self, target: str, params: dict) -> str:
        vector = params.get("vector", "slowloris")
        if vector not in self.MODES:
            raise ValueError(f"slowhttptest không hỗ trợ '{vector}'")

        conns = int(params["step"])                     # step = SỐ SOCKET, không phải pps
        dwell = int(params.get("dwell_sec", 60))
        path = params.get("path", "/health")
        if vector == "slow_post":
            path = params.get("post_path", "/api/post")
        method = "POST" if vector == "slow_post" else "GET"

        url = f"{target.rstrip('/')}{path}"
        return (
            f"slowhttptest {self.MODES[vector]} "
            f"-c {conns} "          # số kết nối đồng thời
            f"-i 10 "               # giãn cách gửi dữ liệu tiếp (giây)
            f"-r {min(conns, 500)} " # tốc độ mở kết nối (conn/s)
            f"-t {method} "
            f"-u {shlex.quote(url)} "
            f"-x 24 "               # độ dài tối đa mỗi lần gửi thêm
            f"-p 3 "                # timeout coi là 'service unavailable'
            f"-l {dwell}"
        )
