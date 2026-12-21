"""Guard sức khoẻ GENERATOR — vô hiệu hoá ô đo khi chính rig là thủ phạm.

Nguyên tắc attribution: mọi kết luận "DUT gãy ở X" chỉ đáng tin khi chứng minh được
generator vẫn còn dư sức ở X. Bộ gốc không có phần này ⇒ cạn ephemeral port ở attacker
sẽ bị ghi nhầm thành "DUT chặn".

Tín hiệu (rẻ — đều có sẵn trong JSON của vegeta + /proc):
  * errors chứa 'cannot assign requested address' → CẠN PORT Ở ATTACKER
  * rate_achieved < 95% × requested                → generator không giữ nổi rate
  * conntrack gần max ở attacker/origin            → cạn bảng ở HOP SAI
  * availability = 0 nhưng arrived > 0             → fail-open, không phải DUT chặn
"""
from __future__ import annotations

PORT_EXHAUSTION = "cannot assign requested address"


def _read_conntrack() -> tuple[int | None, int | None]:
    try:
        with open("/proc/sys/net/netfilter/nf_conntrack_count") as f:
            cur = int(f.read().strip())
        with open("/proc/sys/net/netfilter/nf_conntrack_max") as f:
            mx = int(f.read().strip())
        return cur, mx
    except (OSError, ValueError):
        return None, None


def assess(probe: dict, attack_requested_rate: int | None = None,
           attack_achieved_rate: float | None = None,
           arrived: int | None = None) -> dict:
    """Trả {'valid': bool, 'flags': [...]}. valid=False ⇒ ô đo KHÔNG dùng để kết luận."""
    flags: list[str] = []

    errs = " ".join(str(e).lower() for e in (probe.get("errors") or []))
    if PORT_EXHAUSTION in errs:
        flags.append("PORT-EXHAUSTION: cạn ephemeral port ở ATTACKER — thêm IP alias, "
                     "KHÔNG phải DUT chặn")

    req = probe.get("requested_rate")
    ach = probe.get("rate_achieved")
    if req and ach is not None and ach < req * 0.95:
        flags.append(f"PROBE-UNDERRUN: probe chỉ đạt {ach}/{req} rps — ô đo vô hiệu")

    if attack_requested_rate and attack_achieved_rate is not None \
            and attack_achieved_rate < attack_requested_rate * 0.95:
        flags.append(f"RIG-SATURATED: attack chỉ đạt {attack_achieved_rate}/"
                     f"{attack_requested_rate} rps — generator hết hơi, không phải DUT chịu được")

    cur, mx = _read_conntrack()
    if cur and mx and cur > mx * 0.9:
        flags.append(f"CONNTRACK-NEAR-MAX: {cur}/{mx} trên máy chạy orchestrator")

    avail = probe.get("availability_pct")
    if avail is not None and avail < 5 and arrived and arrived > 0:
        flags.append("FAIL-OPEN?: legit chết nhưng traffic VẪN tới origin")

    hard = [f for f in flags if f.startswith(("PORT-EXHAUSTION", "PROBE-UNDERRUN",
                                              "RIG-SATURATED"))]
    return {"valid": not hard, "flags": flags}
