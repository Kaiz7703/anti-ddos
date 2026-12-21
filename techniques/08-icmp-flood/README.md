# 08 — ICMP flood (ping flood)

> Bắn ồ ạt gói ICMP echo — vector cổ điển nhất, và là phép thử cấu hình cơ bản của DUT.

| | |
|---|---|
| **Nhóm** | Volumetric (L3-L4) |
| **Trục bị tấn công** | pps + đường xử lý ICMP của kernel |
| **Công cụ** | `hping3` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P3 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Gói ICMP echo request ("ping") được **kernel xử lý trực tiếp**, không qua tầng ứng
dụng. Flood ICMP ép thiết bị dành CPU cho đường xử lý đó, và nếu nó **trả lời** thì tốn
gấp đôi: vừa nhận vừa sinh ICMP echo reply.

Đây là vector **lâu đời nhất và dễ chống nhất** — mọi thiết bị mạng hiện đại đều có
rate-limit ICMP sẵn, thường bật mặc định. Nên đặt ở **P3**.

Vậy vì sao vẫn test? Vì nó là **phép thử cấu hình cơ bản**, không phải phép thử năng lực:

> Nếu DUT không chặn nổi cả ICMP flood, mọi kết quả tốt ở các kỹ thuật phức tạp hơn đều
> đáng nghi ngờ — rất có thể bộ lọc chưa được bật đúng.

Nó cũng là kỹ thuật rẻ nhất để chạy. Coi như một **bài kiểm tra tỉnh táo** cho cả lab:
nếu nó cho kết quả lạ, hãy nghi ngờ lab trước khi nghi ngờ DUT.

## 2. Vì sao chọn `hping3`

`hping3 --icmp`. Không chọn `ping -f` vì nó không pace được theo pps và không spoof
được nguồn.

Lưu ý: ICMP **không có cổng**, nên adapter tự bỏ tham số `-p` (`NO_PORT` trong `hping3.py`).
Đừng khai `port` trong scenario — nó sẽ bị bỏ qua.

## 3. Setup riêng cho kỹ thuật này

Giống các kỹ thuật hping3 khác:

```bash
sudo apt install -y hping3
sudo setcap cap_net_raw+ep "$(which hping3)"
sudo iptables -t raw -A OUTPUT -j NOTRACK
```

Kiểm tra DUT có trả lời ICMP không — quyết định cách đọc kết quả:

```bash
ping -c 3 <DUT_IP>
```

| Kết quả | Nghĩa |
|---|---|
| Trả lời | DUT xử lý ICMP → flood tốn CPU gấp đôi |
| Không trả lời | ICMP đã bị chặn/rate-limit sẵn → kỳ vọng "không hề hấn" |

## 4. Kịch bản test

| Bậc | pps | Băng thông |
|---:|---:|---:|
| 1 | 5.000 | 3 Mbps |
| 2 | 20.000 | 12 Mbps |

Lặp 3 = 6 ô. **Ramp ngắn nhất trong cả bộ** — đúng với vai trò kiểm tra tỉnh táo, không
phải tìm điểm gãy. Tổng thời gian chạy ~6 phút.

## 5. Chỉ số cần nhìn

| Chỉ số | Kỳ vọng |
|---|---|
| **availability của legit** | ≈ 100% ở cả hai bậc |
| **TTM** | rất thấp hoặc "đã chặn sẵn" |
| CPU của DUT | gần như không đổi |

**Kết quả bình thường ở đây là "không có gì xảy ra".** Nếu thấy bất kỳ suy giảm nào,
đó là tín hiệu đáng điều tra về cấu hình DUT.

## 6. Pass / Fail

Băng `ge_2x` về mặt cơ học, nhưng kỳ vọng thực tế **chặt hơn nhiều**:

| Quan sát | Kết luận |
|---|---|
| Không suy giảm gì | ✅ bình thường |
| Legit bị ảnh hưởng ở 20.000 pps | ⚠️ **ICMP rate-limit chưa bật** — kiểm tra cấu hình DUT trước khi chạy tiếp các kỹ thuật khác |

## 7. Cạm bẫy

- **Pass ở đây gần như vô giá trị về mặt năng lực chống DDoS.** Đừng đưa nó vào báo cáo
  như một điểm mạnh. Giá trị của nó là *phát hiện cấu hình sai*, không phải chứng minh năng lực.
- Ngược lại, **fail ở đây rất đáng giá**: dừng lại, kiểm tra DUT, đừng chạy tiếp.
- Một số môi trường chặn ICMP ở switch/router chứ không ở DUT. Khi đó bạn đang đo
  hạ tầng lab, không đo DUT. Xác nhận bằng `tcpdump` trên N3 xem gói có tới không.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/08-icmp-flood/<timestamp>-scale1/report.md`
