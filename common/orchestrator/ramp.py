"""Giải bậc cường độ — ramp theo BỘI SỐ của rating, trên HAI TRỤC ĐỘC LẬP.

DUT có hai con số rating khác nhau, đo hai thứ khác nhau:

    mitigation_rated_rps = 50.000   # traffic TẤN CÔNG hấp thụ/drop được
    legit_rated_rps      =    500   # traffic HỢP LỆ proxy được về origin

Tỉ lệ 100:1 là hợp lý: drop một gói rẻ, forward + inspect một request thì đắt.
Hai trục này KHÔNG được trộn:

  * Ramp tấn công (A*, C*, D*, E*)  → bội số của `mitigation_rated_rps`
  * Tải legit chạy kèm             → bội số của `legit_rated_rps`
  * Băng pass/fail                 → xếp theo trục TẤN CÔNG
  * Capacity Retention             → legit phục vụ được ÷ `legit_rated_rps`

Câu hỏi trung tâm của cả bài test:
    "Ở X × 50.000 rps tấn công, DUT còn phục vụ được bao nhiêu trong 500 rps hợp lệ?"

Ramp tương đối (thay vì pps tuyệt đối như bộ gốc) giữ ma trận luôn bám quanh năng lực
thật của DUT; đổi `scale` là cả bài test tự dịch theo.
"""
from __future__ import annotations


def mitigation_rated(targets: dict) -> int:
    """Trần hấp thụ TẤN CÔNG — trục ramp của mọi vector tấn công."""
    p = targets.get("dut_profile", {})
    # scale nhận float (vd 0.8) — int() sẽ làm tròn 0.8 thành 0 và triệt tiêu cả ramp.
    return max(1, int(round(int(p.get("mitigation_rated_rps", 50000))
                            * float(p.get("scale", 1)))))


def legit_rated(targets: dict) -> int:
    """Trần throughput HỢP LỆ — mẫu số của Capacity Retention.

    KHÔNG nhân `scale`: scale chỉ co giãn trục tấn công. Trần legit là một cam kết
    riêng của sản phẩm, không co giãn theo quy mô tấn công.
    """
    p = targets.get("dut_profile", {})
    return int(p.get("legit_rated_rps", 500))


def rated_effective(targets: dict) -> int:
    """Tương thích ngược — trả về trục TẤN CÔNG (trục mà ramp/band dùng)."""
    return mitigation_rated(targets)


def resolve_l7_ramp(multiples: list, rated: int) -> list[int]:
    """[0.25, 0.5, 1] × 50.000 → [12500, 25000, 50000]"""
    return [max(1, int(round(float(m) * rated))) for m in (multiples or [1.0])]


def resolve_legit_ramp(multiples: list, legit_rated_rps: int) -> list[int]:
    """[0.5, 1.0, 1.5] × 500 → [250, 500, 750] — dùng cho F1 (legit-only)."""
    return [max(1, int(round(float(m) * legit_rated_rps))) for m in (multiples or [1.0])]


def resolve_pps_ramp(ramp: list, nic_ceiling_pps: int | None) -> list:
    """Số giữ nguyên; 'flood'/'max'/'nic_ceiling' giữ TOKEN để adapter dùng --flood.

    Bộ gốc đổi token → số ngay tại đây, khiến nhánh `--flood` của hping3 không bao giờ
    chạy. Ở đây token được giữ nguyên và chuyển thẳng xuống adapter.
    """
    out: list = []
    for step in ramp or []:
        s = str(step)
        if s in ("flood", "max"):
            out.append("flood")
        elif s == "nic_ceiling":
            if nic_ceiling_pps:
                out.append(int(nic_ceiling_pps))
            else:
                print("  [cảnh báo] bỏ bậc 'nic_ceiling': chưa đo nic_ceiling_pps "
                      "(targets.yaml). Chạy scripts/00-measure-ceiling.sh §4.")
        else:
            out.append(int(step))
    return out


def band_of(step: int, rated: int, unit: str = "rps") -> str:
    """Xếp bậc vào băng tải để chấm đúng tiêu chí (common/scenario-defaults.yaml → pass_bands).

    `rated` ở đây LUÔN là `mitigation_rated` — băng tải nói về cường độ TẤN CÔNG,
    không phải về tải legit.
    """
    if unit == "sockets":
        return "low_slow"
    if unit == "legit_rps":
        return "legit_only"        # F1: không có tấn công — đây là chuẩn FPR + trần legit sạch
    if unit != "rps" or not rated:
        return "ge_2x"
    r = step / rated
    if r <= 1.0:
        return "le_1x"
    if r < 2.0:
        return "x1_to_2x"
    return "ge_2x"


def expand_spoof_matrix(spoof_matrix: list) -> list[str]:
    return [str(s) for s in (spoof_matrix or ["rand"])]


class AdaptiveStop:
    """Dừng ramp sau N bậc gãy liên tiếp — vượt điểm gãy rồi thì tải thêm vô ích."""

    def __init__(self, enabled: bool = True, after: int = 2, threshold_pct: float = 50.0):
        self.enabled = enabled
        self.after = int(after)
        self.threshold = threshold_pct
        self._streak = 0

    def feed(self, availability_pct: float | None) -> bool:
        """Trả True nếu nên DỪNG ramp."""
        if not self.enabled or availability_pct is None:
            return False
        self._streak = self._streak + 1 if availability_pct < self.threshold else 0
        return self._streak >= self.after

    def reset(self) -> None:
        self._streak = 0
