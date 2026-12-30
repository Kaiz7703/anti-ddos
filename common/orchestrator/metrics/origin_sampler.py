"""Lấy mẫu /stats của origin 1 lần/giây trong suốt ô đo.

VÌ SAO CẦN: không dựng monitor stack (Prometheus + blackbox) thì toàn bộ diễn biến
THEO THỜI GIAN ở origin biến mất — chỉ còn hai ảnh chụp đầu và cuối ô. Hai ảnh chụp
không phân biệt được "DUT chặn đều suốt 60s" với "DUT chặn sạch 50s rồi vỡ 10s cuối",
dù hai thứ đó là hai kết luận hoàn toàn khác nhau về sản phẩm.

⭐ Với 15/16/17 thì `concurrent` CHÍNH LÀ đại lượng đo (đơn vị ramp là socket, không
   phải rps). Không có chuỗi này thì ba kỹ thuật low-and-slow không có số liệu gốc nào.

Chi phí: 1 request/giây tới /stats — 0,002% so với 50.000 rps. Không đáng kể.
"""
from __future__ import annotations
import io
import threading
import time

from .origin import OriginCounter

# Thứ tự cột trong CSV xuất ra.
FIELDS = ("total", "get", "post", "health", "static", "cache", "api_post",
          "slow", "body_bytes", "resp_bytes", "concurrent", "peak_concurrent")


def _delta_rate(samples: list, key: str) -> list:
    """Counter tích luỹ → tốc độ mỗi giây. Bỏ qua mẫu lùi (origin bị /reset giữa chừng)."""
    out = []
    for a, b in zip(samples, samples[1:]):
        va, vb, dt = a.get(key), b.get(key), (b["t"] - a["t"])
        if va is None or vb is None or dt <= 0 or vb < va:
            continue
        out.append(round((vb - va) / dt, 1))
    return out


class OriginSampler(threading.Thread):
    """Poll /stats mỗi `poll_sec` giây. Dừng bằng stop(); dữ liệu nằm ở .samples."""

    def __init__(self, origin: OriginCounter, poll_sec: float = 1.0):
        super().__init__(daemon=True)
        self.origin = origin
        self.poll_sec = poll_sec
        self.samples: list[dict] = []
        # KHONG dat ten la _stop: Thread._stop() la phuong thuc noi bo cua
        # threading, join() goi no qua _wait_for_tstate_lock(). Gan de len bang
        # mot Event lam join() nem TypeError: 'Event' object is not callable.
        self._stop_evt = threading.Event()

    def run(self) -> None:
        t0 = time.time()
        while not self._stop_evt.is_set():
            # Do luon THOI GIAN lay mau. /stats la handler re nhat cua origin, nen
            # probe_ms tang len co nghia la chinh origin dang nghen (goroutine doi
            # lich, GC, hoac NIC bao hoa) — KHONG phai do endpoint nang.
            # Day la cach phan biet "DUT cham" voi "origin cham" ma khong can
            # dung them cong cu nao: do qua DUT thi probe_ms van di thang toi
            # origin, bo qua DUT hoan toan.
            t_req = time.perf_counter()
            snap = self.origin.snapshot()
            probe_ms = round((time.perf_counter() - t_req) * 1000, 2)
            if snap:
                row = {"t": round(time.time() - t0, 2), "probe_ms": probe_ms}
                row.update({k: snap.get(k) for k in FIELDS})
                self.samples.append(row)
            self._stop_evt.wait(self.poll_sec)

    def stop(self) -> None:
        self._stop_evt.set()

    # ------------------------------------------------------------------ xuất
    def to_csv(self) -> str:
        buf = io.StringIO()
        buf.write("t,probe_ms," + ",".join(FIELDS) + "\n")
        for s in self.samples:
            buf.write(f"{s['t']},{s.get('probe_ms', '')}," +
                      ",".join("" if s.get(k) is None else str(s[k]) for k in FIELDS) + "\n")
        return buf.getvalue()

    def summary(self) -> dict:
        """Số dẫn xuất đưa vào results.json. Chuỗi gốc nằm ở origin-1hz.csv."""
        if not self.samples:
            return {"samples": 0}

        def _max(key):
            vals = [s[key] for s in self.samples if s.get(key) is not None]
            return max(vals) if vals else None

        rates = _delta_rate(self.samples, "total")
        conc = [s["concurrent"] for s in self.samples if s.get("concurrent") is not None]
        pms = [s["probe_ms"] for s in self.samples if s.get("probe_ms") is not None]
        return {
            "samples": len(self.samples),
            "poll_sec": self.poll_sec,
            # trục rps — có nghĩa với 10/11/12/13/19
            "arrived_rate_max": max(rates) if rates else None,
            "arrived_rate_mean": round(sum(rates) / len(rates), 1) if rates else None,
            "arrived_rate_series": rates,
            # ⭐ trục socket — ĐẠI LƯỢNG ĐO của 15/16/17
            "concurrent_max": max(conc) if conc else None,
            "concurrent_mean": round(sum(conc) / len(conc), 1) if conc else None,
            "concurrent_series": conc,
            "peak_concurrent": _max("peak_concurrent"),
            # ⭐ do tre CUA CHINH ORIGIN, do thang khong qua DUT
            "probe_ms_mean": (round(sum(pms) / len(pms), 2) if pms else None),
            "probe_ms_max": (max(pms) if pms else None),
            "probe_ms_series": pms,
            # giây đầu tiên origin nhận được request — 0 nghĩa là rò ngay lập tức
            "first_arrival_sec": next(
                (s["t"] for s in self.samples if (s.get("total") or 0) > 0), None),
        }
