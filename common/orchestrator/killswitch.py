"""Kill-switch 2 lớp (scenario §3.6):
  (1) dừng mọi adapter đang chạy (mềm);
  (2) chạy hard_killswitch_cmd — vd ngắt cổng switch/vNIC attacker (lớp cứng).

Cài handler SIGINT/SIGTERM để Ctrl-C cũng kích hoạt dừng sạch.
"""
from __future__ import annotations
import signal
import subprocess


class KillSwitch:
    def __init__(self, hard_cmd: str = ""):
        self._adapters: list = []
        self._hard_cmd = hard_cmd
        self._tripped = False

    def register(self, adapter) -> None:
        if adapter not in self._adapters:
            self._adapters.append(adapter)

    def unregister(self, adapter) -> None:
        if adapter in self._adapters:
            self._adapters.remove(adapter)

    def install_signal_handlers(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: self.trip("tín hiệu dừng (Ctrl-C)"))

    def trip(self, reason: str) -> None:
        if self._tripped:
            return
        self._tripped = True
        print(f"\n[KILL-SWITCH] {reason} → dừng mọi tiến trình tấn công")
        for a in list(self._adapters):
            try:
                a.stop()
            except Exception as e:  # noqa: BLE001
                print(f"  cảnh báo: stop {getattr(a,'name','?')} lỗi: {e}")
        if self._hard_cmd:
            print(f"  [LỚP CỨNG] chạy: {self._hard_cmd}")
            try:
                subprocess.run(self._hard_cmd, shell=True, timeout=10, check=False)
            except Exception as e:  # noqa: BLE001
                print(f"  cảnh báo: hard killswitch lỗi: {e}")
        raise SystemExit(f"KILL-SWITCH: {reason}")
