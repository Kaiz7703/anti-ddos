"""Adapter Vegeta — HAI VAI, tách bạch (khác bộ gốc, nơi vegeta chỉ là probe).

  * VAI ATTACK  (A1 GET · A2 POST · A3 cache-bust · A4 CPS): vegeta giữ **rate chính xác**
    → đúng thứ cần để dò ngưỡng quanh mốc rated. Chạy nền qua start()/stop().
  * VAI PROBE   (legit): chạy BLOCKING đúng dwell → chính nó định khung thời gian đo.

Vì sao vegeta làm attacker thay vì k6/wrk: wrk không điều khiển rate chính xác, k6 nặng
RAM theo VU. Dò điểm gãy cần rate chuẩn, không cần "giống người" → vegeta là đúng tool.
k6 lo vai legit (xem k6.py).

⚠️ -max-workers và -timeout là BẮT BUỘC: vegeta bắn đúng rate bất kể server có trả lời
hay không. Khi DUT suy giảm, in-flight = rate × latency nổ ra và GENERATOR OOM TRƯỚC DUT.
"""
from __future__ import annotations
import hashlib
import json
import os
import shlex
import subprocess
import tempfile

from .. import browser
from .base import ToolAdapter

_TMP = tempfile.gettempdir()


def _p(name: str) -> str:
    return os.path.join(_TMP, name)


def make_body(nbytes: int) -> str:
    """Sinh file body JSON đúng nbytes — nhiều param để ép WAF parse từng trường."""
    path = _p(f"ddos_body_{nbytes}.json")
    if not os.path.exists(path) or os.path.getsize(path) != nbytes:
        head, tail = '{"data":"', '"}'
        fill = max(0, nbytes - len(head) - len(tail))
        with open(path, "w", encoding="ascii") as f:
            f.write(head + ("A" * fill) + tail)
    return path


def make_targets(mode: str, base_url: str, endpoints: dict,
                 get_pct: int = 70, post_pct: int = 30, body_bytes: int = 4096,
                 headers: dict | None = None,
                 header_sets: list[dict] | None = None) -> str:
    """Sinh file targets. 'mix' lặp tuần tự theo tỉ lệ (vegeta duyệt round-robin).

    `headers`: mỗi cặp thành một dòng `Tên: giá trị` ngay sau dòng request. Đây là
    cách DUY NHẤT tiêm Cookie thử thách vào vegeta — nó không có cookie jar.
    Tên file mang hash của header: cookie đổi mỗi ô đo thì file phải đổi theo, nếu
    không ô sau lặng lẽ dùng lại cookie cũ của ô trước.

    `header_sets`: NHIỀU bộ header. Mỗi target logic được phát thành từng ấy dòng,
    mỗi dòng một bộ. vegeta duyệt file round-robin nên đây là cách xoay User-Agent
    — một file một dòng thì cả 50.000 rps mang đúng một UA, và đó là dấu vân tay
    tĩnh để DUT chặn sạch bằng một luật, xem common/orchestrator/browser.py.
    Tỉ lệ get_pct/post_pct giữ nguyên vì mọi target đều nhân cùng một hệ số.
    """
    ep = {k: endpoints.get(k, f"/{k}") for k in ("health", "static", "post", "cache", "slow")}
    sets = header_sets or [headers or {}]
    hdrs = ["".join(f"{k}: {v}\n" for k, v in sorted(h.items())) for h in sets]
    tag = hashlib.md5("\x00".join(hdrs).encode()).hexdigest()[:8] if any(hdrs) else "plain"
    path = _p(f"ddos_tgt_{mode}_{tag}.txt")
    lines: list[str] = []
    body = make_body(body_bytes)

    # @body PHẢI là dòng cuối của một target ⇒ header chèn TRƯỚC nó.
    def get(p):
        for hdr in hdrs:
            lines.append(f"GET {base_url}{p}\n{hdr}")

    def post(p):
        for hdr in hdrs:
            lines.append(f"POST {base_url}{p}\nContent-Type: application/json\n{hdr}@{body}\n")

    if mode == "legit":
        get(ep["health"])
    elif mode == "get":
        get(ep["static"])
    elif mode == "post":
        post(ep["post"])
    elif mode == "mix":
        for _ in range(max(1, get_pct // 10)):
            get(ep["static"])
        for _ in range(max(1, post_pct // 10)):
            post(ep["post"])
    else:
        raise ValueError(f"mode targets không hợp lệ: {mode}")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


class VegetaAdapter(ToolAdapter):
    name = "vegeta"
    license = "MIT"
    _result_bin: str | None = None

    def preflight(self) -> None:
        if not self._has_binary("vegeta"):
            raise RuntimeError("vegeta chưa cài (https://github.com/tsenart/vegeta)")

    @staticmethod
    def _net_flags(target: str, params: dict) -> str:
        """-insecure: DUT dùng cert tự ký ⇒ thiếu cờ này là chết 100% ở bước verify.
        -laddr: chọn IP nguồn. Cần policy-routing + rp_filter=2, nếu không gói đi
        ra interface khác với IP nguồn đã đặt và gói trả về bị kernel vứt."""
        out = ""
        if target.startswith("https") and params.get("tls_insecure", True):
            out += " -insecure"
        if params.get("laddr"):
            out += f" -laddr={params['laddr']}"
        return out

    # ---------------------------------------------------------------- ATTACK
    def build_cmd(self, target: str, params: dict) -> str:
        rate = int(params["step"])
        dwell = int(params.get("dwell_sec", 60))
        mode = params.get("mode", "post")
        ka = "" if params.get("keepalive", True) else " -keepalive=false"
        tmo = int(params.get("timeout_sec", 2))
        mw = int(params.get("max_workers", 30000))

        # Ket qua tan cong ghi ra FILE, khong vut vao /dev/null:
        #   /dev/null => khong co status code, khong co rate that, khong co latency
        #   cua chinh traffic tan cong. Do la goc re cua bug RIG-SATURATED
        #   (runner.py phai muon tam rate cua probe legit de dien vao cho nay).
        # Dung luong: 50.000 rps x 60s = 3 trieu ban ghi ~ 150-180 MB/o. collect()
        # tong hop xong se XOA file .bin, chi giu ban JSON vai KB.
        self._result_bin = self._log_path("attack-vegeta.bin")

        # Header giống trình duyệt, XOAY UA, dùng CHUNG bộ với fleet.js. Tắt bằng
        # `browser_headers: false` trong scenario khi muốn đo riêng dấu vân tay
        # vegeta trần. Xem common/orchestrator/browser.py để biết vì sao mặc
        # định là bật.
        extra = dict(params.get("headers") or {})
        cookie = params.get("cookie") or None
        if params.get("browser_headers", True):
            sets = browser.variants(cookie, extra)
        else:
            h = dict(extra)
            if cookie:
                h["Cookie"] = cookie
            sets = [h]
        net = self._net_flags(target, params)

        if mode == "cache":
            self.shell = True
            ep = params.get("endpoints", {}).get("cache", "/cache")
            # Pipe shell phát một dòng mỗi vòng nên KHÔNG xoay vòng được như file
            # targets: lấy bộ đầu tiên. Cache-busting vốn đã biến thiên ở query.
            hline = "".join(f"{k}: {v}\\n" for k, v in sorted(sets[0].items()))
            gen = (f"while :; do printf 'GET {target}{ep}?rnd=%s%s\\n{hline}\\n' "
                   f"$RANDOM $RANDOM; done")
            return (f"{gen} | vegeta attack -lazy -rate={rate} -duration={dwell}s"
                    f"{ka} -timeout={tmo}s -max-workers={mw}{net} "
                    f"-output={shlex.quote(self._result_bin)}")

        self.shell = False
        tgt = make_targets(mode, target, params.get("endpoints", {}),
                           params.get("get_pct", 70), params.get("post_pct", 30),
                           params.get("body_bytes", 4096), header_sets=sets)
        return (f"vegeta attack -targets={shlex.quote(tgt)} -rate={rate} "
                f"-duration={dwell}s{ka} -timeout={tmo}s -max-workers={mw}{net} "
                f"-output={shlex.quote(self._result_bin)}")

    # ------------------------------------------------------- LOG vai ATTACK
    def collect(self) -> dict:
        out = super().collect()
        rep = self._attack_report()
        if rep is not None:
            out["attack_report"] = rep
        return out

    def _attack_report(self) -> dict | None:
        """Tong hop file ket qua -> dict, ghi attack-vegeta.json, roi XOA file .bin.

        Tra None khi dry-run hoac khong co file (vd vegeta chet ngay luc khoi dong).
        """
        path = getattr(self, "_result_bin", None)
        if self.dry_run or not path or not os.path.exists(path):
            return None
        try:
            size = os.path.getsize(path)
            r = subprocess.run(["vegeta", "report", "-type=json", path],
                               capture_output=True, text=True, check=False)
            d = json.loads(r.stdout)
        except (OSError, json.JSONDecodeError, ValueError):
            return {"error": "parse vegeta attack report fail"}
        finally:
            try:
                os.remove(path)          # 180 MB/o — khong giu lai
            except OSError:
                pass

        lat = d.get("latencies", {})
        codes = {str(k): v for k, v in (d.get("status_codes") or {}).items()}

        def _cls(prefix):
            return sum(v for k, v in codes.items() if k.startswith(prefix))

        rep = {
            "requests": d.get("requests"),
            "rate_achieved": round(d.get("rate", 0), 1),
            "throughput": round(d.get("throughput", 0), 1),
            "duration_sec": round(d.get("duration", 0) / 1e9, 2),
            "success_pct": round(d.get("success", 0) * 100, 2),
            "status_codes": codes,
            "c2xx": _cls("2"), "c3xx": _cls("3"),
            "c4xx": _cls("4"), "c5xx": _cls("5"),
            "c429": codes.get("429", 0), "c403": codes.get("403", 0),
            "c503": codes.get("503", 0), "c0": codes.get("0", 0),   # 0 = khong ket noi duoc
            "latency_ms": {k: round(lat.get(k, 0) / 1e6, 1)
                           for k in ("mean", "50th", "95th", "99th", "max")},
            "bytes_in": (d.get("bytes_in") or {}).get("total"),
            "bytes_out": (d.get("bytes_out") or {}).get("total"),
            "errors": (d.get("errors") or [])[:10],
            "raw_bytes": size,
        }
        try:
            with open(self._log_path("attack-vegeta.json"), "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
        return rep

    # ----------------------------------------------------------------- PROBE
    def run_blocking(self, target: str, params: dict) -> dict:
        """Probe legit chạy đủ dwell rồi parse report. Trả metric + tín hiệu rig-health."""
        rate = int(params.get("rate", 50))
        dwell = int(params.get("dwell_sec", 60))
        tmo = int(params.get("timeout_sec", 3))
        # Probe này ĐANG ĐÓNG VAI legit, nên bắt buộc mang header trình duyệt:
        # nếu nó gửi UA Go-http-client thì DUT chặn nó bằng luật UA và FPR đọc ra
        # 100% oan cho DUT. Luôn bật, không theo cờ browser_headers của tấn công.
        sets = browser.variants(params.get("cookie") or None,
                                dict(params.get("headers") or {}))
        tgt = make_targets("legit", target, params.get("endpoints", {}),
                           header_sets=sets)
        out = _p(f"ddos_probe_{os.getpid()}.bin")
        cmd = (f"vegeta attack -targets={shlex.quote(tgt)} -rate={rate} "
               f"-duration={dwell}s -keepalive -timeout={tmo}s "
               f"-max-workers=20000{self._net_flags(target, params)} "
               f"-output={shlex.quote(out)}")
        self._last_cmd = cmd
        if self.dry_run:
            print(f"  [DRY-RUN] legit-probe: {cmd}")
            return {"dry_run": True, "requested_rate": rate}

        subprocess.run(shlex.split(cmd), check=False)
        rep = subprocess.run(["vegeta", "report", "-type=json", out],
                             capture_output=True, text=True, check=False)
        try:
            d = json.loads(rep.stdout)
        except (json.JSONDecodeError, ValueError):
            return {"error": "parse vegeta report fail", "requested_rate": rate}

        lat = d.get("latencies", {})
        return {
            "availability_pct": round(d.get("success", 0) * 100, 2),
            "p95_ms": round(lat.get("p95", 0) / 1e6, 1),
            "mean_ms": round(lat.get("mean", 0) / 1e6, 1),
            "requests": d.get("requests", 0),
            "requested_rate": rate,
            "rate_achieved": round(d.get("rate", 0), 1),
            "status_codes": d.get("status_codes", {}),
            "errors": d.get("errors", []),
        }
