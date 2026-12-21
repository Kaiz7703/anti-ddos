"""Adapter Scapy — V6 (fragmentation flood) & V7 (reflection/amplification, MÔ PHỎNG LAB).

Scapy chậm (Python) → chỉ dùng để CRAFT gói đặc biệt, không để đạt volume. Gọi qua
subprocess một script sinh gói (giữ nguyên nguyên tắc không link code).

⚠️ V7 reflection chỉ hợp lệ trong lab CÔ LẬP HOÀN TOÀN: gói spoof src=victim gửi tới
reflector nội bộ. TUYỆT ĐỐI không chạy khi có đường ra internet.
"""
from __future__ import annotations
import os
import shlex

from .base import ToolAdapter

_RUNNER = os.path.join(os.path.dirname(__file__), "_scapy_runner.py")


class ScapyAdapter(ToolAdapter):
    name = "scapy"
    license = "GPLv2"

    def preflight(self) -> None:
        if not self._has_binary("python3"):
            raise RuntimeError("python3 không có")
        # scapy import check để ở runner; cần CAP_NET_RAW

    def build_cmd(self, target: str, params: dict) -> str:
        vector = params["vector"]  # 'fragmentation' | 'reflection'
        duration = int(params.get("dwell_sec", 60))
        extra = ""
        if vector == "reflection":
            # reflector + victim bắt buộc khai báo rõ, chặn chạy nhầm
            extra = (
                f" --reflector {shlex.quote(str(params['reflector']))}"
                f" --victim {shlex.quote(str(params['victim']))}"
            )
        # chạy script với -I (isolated) theo guard an toàn môi trường
        # pps: 0 = nhanh nhat co the. Voi DUT nho, vai nghin pps phan manh da du dau,
        # nen scapy (cham vi la Python) van dung duoc o lop test nay.
        pps = int(params.get("pps", params.get("step", 0)) or 0)
        return (
            f"python3 -I {shlex.quote(_RUNNER)} --vector {vector}"
            f" --target {shlex.quote(target)} --duration {duration}"
            f" --pps {pps}{extra}"
        )
