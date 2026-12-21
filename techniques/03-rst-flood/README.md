# 03 — RST flood

> Gửi ồ ạt gói RST giả, vừa ép DUT tra bảng vừa thử khả năng cắt nhầm kết nối thật.

| | |
|---|---|
| **Nhóm** | Protocol / state-exhaustion (L3-L4) |
| **Trục bị tấn công** | Bảng trạng thái + tính toàn vẹn kết nối |
| **Công cụ** | `hping3` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P2 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

RST là gói "cắt kết nối ngay lập tức". Flood RST làm **hai việc** cùng lúc:

1. **Giống ACK flood** — ép DUT tra bảng cho từng gói rác, tốn CPU.
2. ⭐ **Khác hẳn** — nếu DUT (hoặc origin) chấp nhận RST mà không kiểm tra chặt số thứ tự,
   một gói RST đoán trúng sẽ **cắt đứt kết nối của người dùng thật**.

Việc thứ hai mới là điều đáng test. Nó không phải tấn công cạn tài nguyên mà là tấn công
**tính toàn vẹn**: chỉ cần vài gói đúng chỗ là đứt phiên, không cần volume.

Đây là lý do kỹ thuật này tách khỏi ACK flood dù dùng chung công cụ.

## 2. Vì sao chọn `hping3`

`hping3` với cờ `-R`. Cùng lý do như hai kỹ thuật trước.

⚠️ `null_flood` trong adapter dùng cờ `-Y` — xem `04-tcp-flag-abuse`, không trùng với đây.

## 3. Setup riêng cho kỹ thuật này

Giống `01-syn-flood`. Thêm một việc **riêng** cho kỹ thuật này:

Kỹ thuật này cần quan sát **kết nối legit có bị đứt giữa chừng không**, nên phải xem
phân loại lỗi của k6 chứ không chỉ xem availability tổng:

```bash
# trong lúc chạy, trên N2
watch -n2 'curl -s localhost:9090/api/v1/query \
  --data-urlencode "query=probe_success{job=\"blackbox_dut\"}" | head -c 200'
```

Trong báo cáo, cột `status_breakdown` của legit sẽ cho thấy tỉ lệ `connection reset`.

## 4. Kịch bản test

| Bậc | pps |
|---:|---:|
| 1 | 1.000 |
| 2 | 5.000 |
| 3 | 10.000 |

Chỉ `spoof: rand`, lặp 3 = 9 ô. Ramp ngắn hơn ACK flood vì ở đây **hiệu ứng cắt kết nối
xuất hiện sớm**, không cần đẩy lên cao.

> Kỹ thuật này **mặc định tắt** trong bộ gốc. Ở đây bật, vì nó test một thuộc tính
> (toàn vẹn kết nối) mà không kỹ thuật nào khác chạm tới.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **`connection reset` trong status_breakdown của legit** | Dấu hiệu RST giả cắt được phiên thật |
| **availability** | |
| CPU của DUT | phần chi phí tra bảng |

Nếu availability tụt mà **không** kèm reset ⇒ DUT drop gói RST đúng (tốt).
Nếu thấy reset tăng ⇒ **DUT cho RST giả đi qua** — lỗ hổng nghiêm trọng, báo cáo riêng.

## 6. Pass / Fail

Băng `ge_2x`: fail-mode graceful + TTR ≤ 30s.

Nhưng với kỹ thuật này, **thêm một tiêu chí thủ công**: tỉ lệ legit bị `connection reset`
phải ≈ 0. Có reset nghĩa là DUT không bảo vệ được tính toàn vẹn kết nối, bất kể
availability tổng nhìn đẹp đến đâu.

## 7. Cạm bẫy

- **Availability tổng che mất phát hiện quan trọng nhất.** Legit bị cắt rồi tự kết nối
  lại có thể vẫn tính là "thành công". Phải nhìn `status_breakdown`, không chỉ nhìn %.
- RST ngẫu nhiên gần như không bao giờ đoán trúng số thứ tự trong lab có ít kết nối.
  Kết quả "không ảnh hưởng" ở đây là **cận dưới** — môi trường thật với hàng triệu phiên
  thì xác suất trúng cao hơn nhiều.
- Nhầm `-R` (RST) với `-Y` (xem `04`). Hai thứ khác nhau.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/03-rst-flood/<timestamp>-scale1/report.md`
