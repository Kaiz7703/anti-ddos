"""Bộ header "giống trình duyệt" dùng CHUNG cho traffic tấn công và traffic hợp lệ.

Vì sao phải dùng chung
----------------------
vegeta mặc định gửi `User-Agent: Go-http-client/1.1` và không gửi Accept,
Accept-Language hay Accept-Encoding. legit (fleet.js) thì xoay 4 UA kiểu trình
duyệt. Để nguyên như vậy thì DUT phân biệt được hai luồng bằng MỘT luật tĩnh:

    if User-Agent startswith "Go-http-client": drop

Luật đó chặn sạch tấn công, không đụng legit, và bài test trả về điểm tuyệt đối
mà KHÔNG chứng minh được bất kỳ năng lực chống DDoS nào. Nó chỉ chứng minh DUT
đọc được một chuỗi.

Dùng chung đúng một bộ UA cho cả hai luồng thì luật đó biến mất: chặn theo UA
bây giờ cũng chặn legit ⇒ DUT trượt băng FPR. Muốn tách hai luồng, DUT buộc
phải dùng đặc trưng hành vi thật (tần suất, phân bố think-time, session, entropy
của chuỗi request) — đúng thứ sản phẩm anti-DDoS cần chứng minh.

⚠️ UAS và LANGS ở đây PHẢI khớp với `common/legit/fleet.js`. Lệch một ký tự là
   mở lại đúng kẽ hở trên. Sửa một bên thì sửa cả bên kia.
"""
from __future__ import annotations

# Khớp từng ký tự với UAS trong common/legit/fleet.js
UAS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:126.0) Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148",
]

# Khớp từng ký tự với LANGS trong common/legit/fleet.js
LANGS = [
    "vi-VN,vi;q=0.9,en;q=0.8",
    "en-US,en;q=0.9",
    "vi,en-US;q=0.7",
]

# Header tĩnh mọi trình duyệt đều gửi. KHÔNG đặt Connection ở đây: vegeta tự
# quản keep-alive qua cờ -keepalive, đặt tay sẽ đá nhau.
# Accept-Encoding an toàn vì origin.go không nén — số byte trên dây không đổi.
_STATIC = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Encoding": "gzip, deflate",
    "Upgrade-Insecure-Requests": "1",
}


def variants(cookie: str | None = None, extra: dict | None = None) -> list[dict]:
    """Trả về len(UAS) bộ header, mỗi bộ một UA + một Accept-Language xoay vòng.

    vegeta duyệt file targets round-robin, nên phát mỗi target thành từng này
    biến thể là có xoay UA — thứ một file targets tĩnh một dòng không làm được.
    """
    out = []
    for i, ua in enumerate(UAS):
        h = dict(_STATIC)
        h["User-Agent"] = ua
        h["Accept-Language"] = LANGS[i % len(LANGS)]
        if cookie:
            h["Cookie"] = cookie
        if extra:
            h.update(extra)
        out.append(h)
    return out


def one(cookie: str | None = None, extra: dict | None = None) -> dict:
    """Một bộ header duy nhất — cho nơi không xoay vòng được (vd pipe shell)."""
    return variants(cookie, extra)[0]
