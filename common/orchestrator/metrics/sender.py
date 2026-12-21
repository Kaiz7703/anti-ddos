"""Đo pps/bps THẬT phía gửi (attacker) — vì flood không tự report rate.

Đọc /proc/net/dev (zero dependency, Linux) và tính delta trên một cửa sổ thời gian.
Dùng cho scenario §7: con số tx pps/bps attacker đạt được = min(CPU, trần NIC).
"""
from __future__ import annotations
import time


def _read_iface(iface: str) -> tuple[int, int]:
    """Trả (tx_packets, tx_bytes) hiện tại của iface từ /proc/net/dev."""
    with open("/proc/net/dev") as f:
        for line in f:
            if ":" not in line:
                continue
            name, rest = line.split(":", 1)
            if name.strip() != iface:
                continue
            cols = rest.split()
            # cột: rx(0..7) tx: bytes=8, packets=9
            tx_bytes = int(cols[8])
            tx_packets = int(cols[9])
            return tx_packets, tx_bytes
    raise ValueError(f"không thấy iface '{iface}' trong /proc/net/dev")


def sample_tx(iface: str, window_sec: float = 5.0) -> dict:
    """Đo tx pps/bps trung bình trên cửa sổ window_sec."""
    try:
        p0, b0 = _read_iface(iface)
    except (FileNotFoundError, ValueError) as e:
        return {"error": str(e), "iface": iface}
    time.sleep(window_sec)
    p1, b1 = _read_iface(iface)
    dt = max(1e-6, window_sec)
    return {
        "iface": iface,
        "tx_pps": round((p1 - p0) / dt),
        "tx_mbps": round((b1 - b0) * 8 / dt / 1e6, 2),
        "window_sec": window_sec,
    }
