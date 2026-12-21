"""Adapter hping3 — vector L3/L4 (C1 SYN · C2 ACK/RST · D1-D3 UDP/ICMP).

Sửa so với bộ gốc:
  * Giữ token 'flood' để bậc cao nhất dùng `--flood`. Bộ gốc để ramp.py đổi
    'nic_ceiling'→số TRƯỚC khi tới adapter, nên nhánh --flood không bao giờ chạy.
  * Thêm FIN/XMAS/NULL và SYN-ACK (BreakingPoint DDoS Lab liệt kê, bộ gốc thiếu).
  * Ghi rõ 'subnet:' KHÔNG bó được dải: hping3 --rand-source random toàn 0.0.0.0/0.
    Muốn bó đúng prefix phải xử lý ở lớp định tuyến lab → report phải tag lại.
"""
from __future__ import annotations
import shlex

from .base import ToolAdapter, pps_to_interval_us


class Hping3Adapter(ToolAdapter):
    name = "hping3"
    license = "GPLv2-only"

    FLAGS = {
        "syn_flood":     "-S",
        "synack_flood":  "-SA",
        "ack_flood":     "-A",
        "rst_flood":     "-R",
        "fin_flood":     "-F",
        "xmas_flood":    "-F -P -U",
        "null_flood":    "-Y",          # không cờ nào (hping3: -Y = ymas/none)
        "udp_small":     "--udp",
        "udp_large":     "--udp -d 1400",
        "icmp_flood":    "--icmp",
    }
    NO_PORT = ("icmp_flood",)

    def preflight(self) -> None:
        if not self._has_binary("hping3"):
            raise RuntimeError(
                "hping3 chưa cài (apt install hping3). Cần CAP_NET_RAW: chạy root "
                "hoặc setcap cap_net_raw+ep $(which hping3)."
            )

    def build_cmd(self, target: str, params: dict) -> str:
        vector = params["vector"]
        if vector not in self.FLAGS:
            raise ValueError(f"hping3 không hỗ trợ vector '{vector}'")

        spoof = params.get("spoof", "rand")
        step = params.get("step", "flood")

        cmd = f"hping3 {self.FLAGS[vector]}"
        if vector not in self.NO_PORT:
            cmd += f" -p {int(params.get('port', 80))}"

        # cường độ: số = pace theo pps; 'flood' = bắn tối đa
        if str(step) in ("flood", "max", "nic_ceiling"):
            cmd += " --flood"
        else:
            cmd += f" -i u{pps_to_interval_us(int(step))}"

        if spoof == "rand" or str(spoof).startswith("subnet:"):
            cmd += " --rand-source"
        elif spoof not in ("none", None):
            cmd += f" -a {shlex.quote(str(spoof))}"

        return cmd + f" {shlex.quote(target)}"

    @staticmethod
    def spoof_is_real_subnet(spoof: str) -> bool:
        """False cho 'subnet:...' — hping3 không bó được CIDR. Report phải tag 🟡."""
        return not str(spoof).startswith("subnet:")
