"""Boc cookie thu thach cua DUT roi tiem lai cho vegeta/k6.

DUT trong lab dat cookie bang JAVASCRIPT trong THAN response:

    <script>document.cookie="D1N=<32 hex>; expires=Fri, 31 Dec 2099 ...; path=/";
            window.location.reload(true);</script>

KHONG co header Set-Cookie. Hai he qua, ca hai deu im lang:
  * `curl -c jar.txt`  -> jar RONG: khong co header nao de bat
  * `k6` CUNG hong     -> co cookie jar nhung KHONG thuc thi JS trong response
                          (k6 khong phai trinh duyet)
=> phai boc bang regex roi tiem THU CONG vao ca hai cong cu.

Cookie het han nam 2099 nen mot lan lay la du ca dot test, nhung mac dinh
van lay lai moi o do: gia 1 request, doi lai biet duoc cong phat hanh con
song khong — neu harvest that bai GIUA dot, do la du lieu, khong phai loi.

Zero dependency: chi http.client + ssl + re.
"""
from __future__ import annotations

import http.client
import re
import ssl
import urllib.parse

# Bat dang `TEN=<hex>`. Du rong cho cac san pham khac, du chat de khong
# nham voi chuoi hex bat ky trong HTML (toi thieu 16 ky tu).
DEFAULT_PATTERN = r"[A-Za-z0-9_-]+=[a-fA-F0-9]{16,64}"

_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def harvest(url: str, laddr: str | None = None, pattern: str = DEFAULT_PATTERN,
            insecure: bool = True, timeout: float = 10.0) -> dict:
    """Lay cookie thu thach. Tra dict chan doan, KHONG nem exception.

    {"cookie": "D1N=...", "source": "body"|"set-cookie", "status": 200}
    {"cookie": None, "error": "...", "status": 200}   -> cong khong bat, hoac doi JS that
    """
    u = urllib.parse.urlsplit(url)
    if not u.hostname:
        return {"cookie": None, "error": f"url khong hop le: {url!r}"}

    src = (laddr, 0) if laddr else None
    try:
        if u.scheme == "https":
            ctx = (ssl._create_unverified_context() if insecure
                   else ssl.create_default_context())
            conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout,
                                               context=ctx, source_address=src)
        else:
            conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout,
                                              source_address=src)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        conn.request("GET", path, headers={"User-Agent": _UA, "Accept": "*/*"})
        r = conn.getresponse()
        status = r.status
        raw = r.read(65536)
        set_cookies = r.getheader("Set-Cookie")
        conn.close()
    except OSError as e:
        return {"cookie": None, "error": f"khong noi duoc toi {url}: {e}"}

    # 1) Truong hop chuan: header Set-Cookie.
    if set_cookies:
        m = re.search(pattern, set_cookies)
        if m:
            return {"cookie": m.group(0), "source": "set-cookie", "status": status}

    # 2) Truong hop cua DUT nay: cookie nam trong than, do JS dat.
    body = raw.decode("utf-8", "replace")
    m = re.search(pattern, body)
    if m:
        return {"cookie": m.group(0), "source": "body", "status": status}

    # Khong tim thay: cong khong bat (request da qua thang), hoac challenge
    # doi JS that su -> cho nay bo tay, phai lay bang trinh duyet.
    return {"cookie": None, "status": status,
            "error": "khong thay cookie trong Set-Cookie lan than response "
                     f"(status={status}, {len(raw)} byte)"}


def verify(url: str, cookie: str, laddr: str | None = None,
           insecure: bool = True, timeout: float = 10.0) -> dict:
    """Ban lai CUNG url kem cookie. Con thay challenge => cookie khong dung duoc."""
    u = urllib.parse.urlsplit(url)
    src = (laddr, 0) if laddr else None
    try:
        if u.scheme == "https":
            ctx = (ssl._create_unverified_context() if insecure
                   else ssl.create_default_context())
            conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout,
                                               context=ctx, source_address=src)
        else:
            conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout,
                                              source_address=src)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        conn.request("GET", path, headers={"User-Agent": _UA, "Accept": "*/*",
                                           "Cookie": cookie})
        r = conn.getresponse()
        status, raw = r.status, r.read(65536)
        conn.close()
    except OSError as e:
        return {"ok": False, "error": str(e)}

    body = raw.decode("utf-8", "replace")
    still_challenged = "document.cookie" in body
    return {"ok": (status == 200 and not still_challenged),
            "status": status, "still_challenged": still_challenged,
            "body_head": body[:120]}
