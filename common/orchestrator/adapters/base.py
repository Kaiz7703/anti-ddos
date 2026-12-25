"""Interface chung cho mọi tool adapter.

Nguyên tắc (giữ nguyên từ bộ gốc): orchestrator điều phối SUBPROCESS, KHÔNG link code
tool → tránh xung đột license (hping3 GPLv2-only, k6 AGPLv3, slowhttptest Apache-2.0).
Gọi tool như tiến trình con = *mere aggregation*, không nhiễm license.

Khác bộ gốc:
  * hỗ trợ `shell=True` cho lệnh có pipeline (vd generator cache-busting đẩy vào vegeta -lazy);
  * `stop()` giết CẢ PROCESS GROUP — SIGTERM gửi cho shell KHÔNG giết tiến trình con,
    nên bộ gốc sẽ để sót hping3/vegeta chạy tiếp sau khi "stop".
"""
from __future__ import annotations
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
from abc import ABC, abstractmethod


class ToolAdapter(ABC):
    name: str = "base"
    license: str = "unknown"
    shell: bool = False          # True nếu build_cmd trả về pipeline shell

    def __init__(self, dry_run: bool = True):
        self.dry_run = dry_run
        self._proc: subprocess.Popen | None = None
        self._last_cmd: str | None = None
        self.log_dir: str | None = None

    # ---- log ----
    def set_log_dir(self, path: str | None) -> None:
        """Thư mục artifact của Ô ĐO hiện tại. runner gọi trước mỗi start().

        Mỗi ô một thư mục riêng, nếu không artifact của ô sau đè ô trước và
        không ai truy ngược được ô nào ra số nào.
        """
        self.log_dir = path

    def _log_path(self, name: str) -> str:
        base = self.log_dir or tempfile.gettempdir()
        try:
            os.makedirs(base, exist_ok=True)
        except OSError:
            base = tempfile.gettempdir()
        return os.path.join(base, name)

    # ---- vòng đời ----
    @abstractmethod
    def preflight(self) -> None:
        """Kiểm tra binary/quyền. Ném RuntimeError để dừng."""

    @abstractmethod
    def build_cmd(self, target: str, params: dict) -> str:
        """Dựng dòng lệnh đầy đủ. Tách riêng để dry-run in được."""

    def start(self, target: str, params: dict) -> None:
        cmd = self.build_cmd(target, params)
        self._last_cmd = cmd
        if self.dry_run:
            print(f"  [DRY-RUN] {self.name}: {cmd}")
            return
        kw: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "posix":
            kw["start_new_session"] = True      # tạo process group riêng để giết sạch
        if self.shell:
            self._proc = subprocess.Popen(cmd, shell=True, **kw)
        else:
            self._proc = subprocess.Popen(shlex.split(cmd), **kw)

    def stop(self) -> None:
        if self.dry_run or self._proc is None:
            return
        if self._proc.poll() is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(self._proc.pid), signal.SIGTERM)
            else:
                self._proc.terminate()
        except (ProcessLookupError, PermissionError):
            return
        try:
            self._proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                if os.name == "posix":
                    os.killpg(os.getpgid(self._proc.pid), signal.SIGKILL)
                else:
                    self._proc.kill()
            except (ProcessLookupError, PermissionError):
                pass

    def collect(self) -> dict:
        return {
            "tool": self.name,
            "cmd": self._last_cmd,
            "exit_code": None if self._proc is None else self._proc.poll(),
        }

    # ---- tiện ích ----
    @staticmethod
    def _has_binary(binary: str) -> bool:
        return shutil.which(binary) is not None

    def preflight_soft(self) -> bool:
        try:
            self.preflight()
            return True
        except RuntimeError:
            return False


def pps_to_interval_us(pps: int) -> int:
    """pps mục tiêu → interval micro giây cho hping3 -i uX."""
    return max(1, int(1_000_000 / max(1, pps)))
