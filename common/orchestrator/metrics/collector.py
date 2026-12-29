"""Gom metric 2 phía + đo TTM/TTR bằng cách lấy mẫu sức khoẻ nạn nhân theo thời gian.

- TTM (Time-to-Mitigate): từ lúc tấn công bắt đầu đến khi dịch vụ phục hồi 'healthy'
  TRONG KHI tấn công vẫn diễn ra. 0 = không bị gián đoạn; None = không phục hồi.
- TTR (Time-to-Recover): sau khi tấn công DỪNG, bao lâu để healthy trở lại.
"""
from __future__ import annotations
import threading
import time

from .prometheus import PrometheusClient


class VictimSampler(threading.Thread):
    """Lấy mẫu is_healthy() mỗi 1s trong suốt dwell để tính TTM."""

    def __init__(self, prom: PrometheusClient, poll_sec: float = 1.0):
        super().__init__(daemon=True)
        self.prom = prom
        self.poll_sec = poll_sec
        # KHONG dat ten la _stop: Thread._stop() la phuong thuc noi bo cua
        # threading, join() goi no qua _wait_for_tstate_lock(). Gan de len bang
        # mot Event lam join() nem TypeError: 'Event' object is not callable.
        self._stop_evt = threading.Event()
        self.series: list[tuple[float, bool | None]] = []  # (elapsed, healthy)
        self._t0 = 0.0

    def run(self):
        self._t0 = time.time()
        while not self._stop_evt.is_set():
            self.series.append((time.time() - self._t0, self.prom.is_healthy()))
            self._stop_evt.wait(self.poll_sec)

    def stop(self):
        self._stop_evt.set()

    def ttm_sec(self) -> float | None:
        """Thời điểm đầu tiên healthy sau khi từng unhealthy. 0 nếu không hề gián đoạn."""
        degraded = False
        for t, healthy in self.series:
            if healthy is False:
                degraded = True
            elif healthy is True and degraded:
                return round(t, 1)
        return 0.0 if not degraded else None


def measure_recovery(prom: PrometheusClient, timeout_sec: int = 120,
                     poll_sec: float = 1.0) -> float | None:
    """TTR: poll tới khi healthy sau khi tấn công dừng. None nếu quá timeout."""
    if not prom.enabled or prom.cfg.get("health_query") is None:
        return None
    t0 = time.time()
    while time.time() - t0 < timeout_sec:
        if prom.is_healthy():
            return round(time.time() - t0, 1)
        time.sleep(poll_sec)
    return None
