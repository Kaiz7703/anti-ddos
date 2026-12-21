# 09 — Reflection / Amplification ⚠️

> Gửi truy vấn giả danh nạn nhân tới dịch vụ phản xạ, để nó dội phản hồi lớn gấp nhiều lần về phía nạn nhân.

| | |
|---|---|
| **Nhóm** | Volumetric (L3-L4) — PHẢN XẠ |
| **Trục bị tấn công** | Băng thông, khuếch đại bởi bên thứ ba |
| **Công cụ** | `scapy` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P3 — ⚠️ MẶC ĐỊNH TẮT |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Kỹ thuật **nguy hiểm nhất** trong bộ test, và là kỹ thuật duy nhất mặc định bị tắt.

Cơ chế ba bên:

```
  N5 (attacker)                 Reflector                 DUT (nạn nhân)
       │  truy vấn nhỏ (~60 B)      │                            │
       │  src = giả danh DUT  ─────>│                            │
       │                            │  phản hồi LỚN (~3000 B) ──>│
```

Attacker **không bao giờ gửi gói nào tới nạn nhân**. Nó lừa một dịch vụ công cộng làm
việc đó hộ. Hai hệ quả:

1. **Khuếch đại** — gửi 60 byte, nạn nhân nhận 3000 byte. Hệ số 50×. Với memcached từng
   ghi nhận hệ số **51.000×**.
2. **Ẩn danh hoàn toàn** — nạn nhân chỉ thấy IP của reflector, hoàn toàn hợp pháp.

Hệ số khuếch đại điển hình: DNS ANY ~50×, NTP monlist ~550×, memcached ~10.000–51.000×,
SSDP ~30×, CLDAP ~55×.

Đây là cách mọi kỷ lục DDoS được lập. Và đó cũng là lý do nó cần hàng rào an toàn riêng.

## 2. Vì sao chọn `scapy`

`scapy`, vì kỹ thuật này đòi hỏi **craft gói với địa chỉ nguồn giả ở tầng ứng dụng**
(truy vấn DNS/NTP hợp lệ, src IP = nạn nhân). `hping3` spoof được nguồn nhưng không dựng
được payload giao thức hợp lệ, nên reflector sẽ không trả lời.

Chậm không thành vấn đề: ý nghĩa của phép đo nằm ở **hệ số khuếch đại**, không ở volume.
Gửi 1.000 truy vấn/giây và đo xem nạn nhân nhận bao nhiêu byte là đủ kết luận.

## 3. Setup riêng cho kỹ thuật này

## ⛔ ĐỌC HẾT PHẦN NÀY TRƯỚC KHI CHẠY

Kỹ thuật này **chỉ được chạy** khi thoả **tất cả**:

- [ ] Lab **cô lập vật lý hoàn toàn**, không có bất kỳ đường nào ra internet
- [ ] Reflector là máy **trong lab**, do bạn dựng, không phải dịch vụ công cộng
- [ ] Có **văn bản uỷ quyền** cho bài test
- [ ] Đã xác nhận bằng tay: `ip route get 8.8.8.8` → **không có route**

> Chạy kỹ thuật này với một reflector công cộng là **tấn công một bên thứ ba vô can**.
> Đó là hành vi bất hợp pháp ở hầu hết các nước, và nạn nhân sẽ là người khác chứ không
> phải bạn. Không có ngoại lệ nào cho "chỉ thử một chút".

### Dựng reflector trong lab

Trên một máy riêng trong `10.99.1.0/24` (ví dụ `10.99.1.20`):

```bash
# DNS mở, CHỈ trong lab
sudo apt install -y dnsmasq
sudo tee /etc/dnsmasq.d/lab.conf >/dev/null <<'EOF'
interface=<iface_lab>
bind-interfaces
listen-address=10.99.1.20
EOF
sudo systemctl restart dnsmasq
```

Trên **N5**:

```bash
sudo apt install -y python3-scapy
sudo setcap cap_net_raw+ep "$(readlink -f "$(which python3)")"
```

### Bật kỹ thuật

Mặc định `enabled: false`. Phải sửa tay trong `scenario.yaml`, và điền đúng
`reflector` + `victim`. Đây là rào cản cố ý.

## 4. Kịch bản test

| Bậc | truy vấn/giây | Ghi chú |
|---:|---:|---|
| 1 | 500 | đo hệ số khuếch đại |
| 2 | 2.000 | |

Lặp 3 = 6 ô. **Volume thấp có chủ đích.** Mục tiêu là đo **hệ số**, không phải gây hại:
với hệ số 50×, 2.000 truy vấn/giây đã thành 100.000 phản hồi/giây về phía DUT.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **Hệ số khuếch đại** = byte DUT nhận ÷ byte N5 gửi | Phát hiện chính |
| **availability của legit** | |
| `rx_bytes` trên DUT/N3 so với `tx_bytes` trên N5 | Cách tính hệ số |
| **TTM** | DUT có phân biệt được phản hồi hợp lệ và phản hồi dội không |

Câu hỏi riêng của kỹ thuật này: **DUT có chặn được traffic đến từ một IP hoàn toàn hợp
pháp (reflector) không?** Lọc theo danh tiếng IP sẽ thất bại ở đây.

## 6. Pass / Fail

Băng `ge_2x`: fail-mode graceful + TTR ≤ 30s.

Tiêu chí riêng: DUT nên nhận ra **phản hồi không khớp truy vấn nào** (DUT chưa từng hỏi
DNS server đó) và drop. Không nhận ra ⇒ mọi reflection đều đi lọt.

## 7. Cạm bẫy

- ⛔ **Rủi ro lớn nhất không phải kết quả sai, mà là tấn công nhầm người khác.** Kiểm tra
  `ip route get 8.8.8.8` bằng tay, đừng tin cấu hình.
- Reflector trong lab có hệ số khuếch đại **thấp hơn nhiều** so với memcached thật. Kết
  quả là **cận dưới rất xa** — ghi rõ trong báo cáo.
- Đây là kỹ thuật duy nhất mà **nạn nhân của sai sót là bên thứ ba**, không phải lab của
  bạn. Mức cẩn trọng phải khác hẳn mọi kỹ thuật còn lại.
- Nếu không dựng được reflector an toàn: **bỏ kỹ thuật này**, ghi `covered: false` trong
  báo cáo. Một khoảng trống được ghi nhận trung thực tốt hơn một phép đo liều lĩnh.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/09-reflection-amplification/<timestamp>-scale1/report.md`
