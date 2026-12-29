"""Adapter slowhttptest — B1 Slowloris · B2 Slow POST (RUDY) · B3 Slow Read.

VÌ SAO LÀ P0: ba vector này tấn công trục **concurrent connection**, hoàn toàn độc lập
với rating rps. Một DUT throttle ở 500 rps KHÔNG được bảo vệ chút nào trước chúng.
Chi phí sinh tải gần bằng 0: 10k socket ≈ 100 MB RAM, <1 core — rẻ nhất trong cả bộ test,
mà khả năng hạ DUT cao nhất.
"""
from __future__ import annotations
import csv
import io
import os
import shlex

from .base import ToolAdapter


class SlowHttpTestAdapter(ToolAdapter):
    name = "slowhttptest"
    license = "Apache-2.0"
    _stat_prefix: str | None = None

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

        # slowhttptest KHONG co tuy chon chen header tuy y (-H/-B/-X la co CHON CHE DO).
        # Im lang bo cookie o day = 16/17 do nham trang challenge. Phai keu to.
        if params.get("cookie") and vector in ("slow_post", "slow_read"):
            print(f"  [cảnh báo] slowhttptest KHÔNG gửi được Cookie thử thách ⇒ "
                  f"'{vector}' sẽ bị cổng chặn. Đổi `tool: slow_py` trong scenario.yaml.")

        # -g + -o: slowhttptest tu ghi <prefix>.csv va <prefix>.html, moi giay mot dong:
        #   Seconds, Closed, Pending, Connected, Service Available
        # Day la NGUON LOG DUY NHAT cua nhom low-and-slow — don vi do la SOCKET GIU
        # DUOC, khong phai status code, nen bao cao vegeta/k6 khong thay the duoc.
        # 'Connected' con tra loi cau hoi con bo ngo: slowhttptest co that su mo noi
        # 10.000 socket khong, hay bi chan o FD_SETSIZE=1024 cua select().
        self._stat_prefix = self._log_path(f"attack-slowhttp-{vector}")
        return (
            f"slowhttptest {self.MODES[vector]} "
            f"-c {conns} "          # số kết nối đồng thời
            # PHAI nho hon header-timeout cua DUT, neu khong moi ket noi chet
            # TRUOC khi kip gui giot dau tien va ky thuat thanh churn ket noi
            # thuan tuy. Do tuoi tho bang --conns 1 roi dat interval_sec duoi no.
            # Cung ten tham so voi slow_py de hai adapter dung chung scenario.
            f"-i {int(params.get('interval_sec', 10))} "   # giãn cách nhỏ giọt (giây)
            f"-r {min(conns, 500)} " # tốc độ mở kết nối (conn/s)
            f"-t {method} "
            f"-u {shlex.quote(url)} "
            f"-x 24 "               # độ dài tối đa mỗi lần gửi thêm
            f"-p 3 "                # timeout coi là 'service unavailable'
            f"-g -o {shlex.quote(self._stat_prefix)} "   # xuat CSV + HTML
            f"-l {dwell}"
        )

    # --------------------------------------------------------------- LOG
    def collect(self) -> dict:
        out = super().collect()
        rep = self._attack_report()
        if rep is not None:
            out["attack_report"] = rep
        return out

    def _attack_report(self) -> dict | None:
        """Doc <prefix>.csv do slowhttptest sinh ra.

        Parse PHONG THU: dinh dang file doi theo phien ban (co ban boc dau nhay kep,
        co ban them vai dong metadata o dau), nen khong dem cot theo vi tri ma do
        dong tieu de chua 'Seconds' roi anh xa theo TEN cot.
        """
        if self.dry_run or not self._stat_prefix:
            return None
        path = self._stat_prefix + ".csv"
        if not os.path.exists(path):
            return {"error": f"khong thay {os.path.basename(path)} — slowhttptest co ho tro -g khong?"}

        try:
            with io.open(path, encoding="utf-8", errors="replace") as f:
                rows = list(csv.reader(f))
        except OSError:
            return {"error": "doc CSV slowhttptest that bai"}

        hdr_i = next((i for i, r in enumerate(rows)
                      if r and r[0].strip().strip('"').lower() == "seconds"), None)
        if hdr_i is None:
            return {"error": "CSV slowhttptest khong co dong tieu de 'Seconds'"}

        hdr = [c.strip().strip('"').lower() for c in rows[hdr_i]]
        series = []
        for r in rows[hdr_i + 1:]:
            if not r or len(r) != len(hdr):
                continue
            rec = {}
            for k, v in zip(hdr, r):
                v = v.strip().strip('"')
                try:
                    rec[k] = int(float(v))
                except ValueError:
                    rec[k] = None
            if rec.get("seconds") is not None:
                series.append(rec)

        if not series:
            return {"error": "CSV slowhttptest rong"}

        def col(name):
            return [r[name] for r in series if r.get(name) is not None]

        conn, pend, closed = col("connected"), col("pending"), col("closed")
        avail = col("service available")
        return {
            "samples": len(series),
            # ⭐ so socket THUC SU giu duoc — so sanh voi `step` de biet rig co dat khong
            "connected_max": max(conn) if conn else None,
            "connected_mean": round(sum(conn) / len(conn), 1) if conn else None,
            "pending_max": max(pend) if pend else None,
            "closed_final": closed[-1] if closed else None,
            # ty le giay ma slowhttptest thay dich vu CON SONG (goc nhin attacker)
            "service_available_pct": (round(sum(1 for v in avail if v) / len(avail) * 100, 1)
                                      if avail else None),
            "connected_series": conn,
            "csv": os.path.basename(path),
        }
