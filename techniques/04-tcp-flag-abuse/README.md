# 04 — TCP flag abuse (FIN / NULL / XMAS)

> Gửi gói có tổ hợp cờ TCP không hợp lệ để tìm đường đi lọt qua bộ lọc chỉ nhìn SYN.

| | |
|---|---|
| **Nhóm** | Protocol / state-exhaustion (L3-L4) |
| **Trục bị tấn công** | Tính đầy đủ của bộ lọc, không phải tài nguyên |
| **Công cụ** | `hping3` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P2 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Ba tổ hợp cờ **không bao giờ xuất hiện trong traffic hợp lệ**:

| Biến thể | Cờ | Bất thường ở chỗ |
|---|---|---|
| **FIN** | `-F` | FIN mà chưa từng có kết nối nào để đóng |
| **NULL** | `-Y` | **Không bật cờ nào** — gói TCP không có mục đích |
| **XMAS** | `-F -P -U` | FIN+PSH+URG cùng lúc — "sáng như cây thông Noel" |

Đây **không phải** kỹ thuật cạn tài nguyên. Mục tiêu là trả lời một câu khác:

> **Bộ lọc của DUT có đầy đủ không, hay chỉ nhìn mỗi cờ SYN?**

Nhiều thiết bị chống DDoS chặn SYN flood rất tốt nhưng để lọt FIN/NULL/XMAS, vì luật
chỉ viết cho SYN. Khi đó kẻ tấn công chỉ cần đổi cờ là đi xuyên qua.

Một bộ lọc đúng phải drop cả ba **ngay ở bậc thấp nhất** — chúng không hợp lệ về mặt
giao thức, không cần ngưỡng nào cả.

## 2. Vì sao chọn `hping3`

`hping3` là công cụ duy nhất trong bộ đặt được tổ hợp cờ tuỳ ý một cách trực tiếp.
`scapy` cũng làm được nhưng chậm và không cần thiết ở đây.

Ba biến thể gộp **một folder** vì chúng cùng công cụ, cùng setup, cùng câu hỏi, và chỉ
khác nhau ở cờ. Tách ra ba folder sẽ lặp lại y hệt nội dung mà không thêm thông tin.

## 3. Setup riêng cho kỹ thuật này

Giống `01-syn-flood`. Không cần gì thêm.

```bash
sudo apt install -y hping3
sudo setcap cap_net_raw+ep "$(which hping3)"
sudo iptables -t raw -A OUTPUT -j NOTRACK
```

⚠️ Nếu một trong ba biến thể cho kết quả **khác hẳn** hai cái còn lại, kiểm tra lại
bằng tay trước khi kết luận:

```bash
sudo hping3 -F -p 80 -c 5 <DUT_IP>      # FIN, 5 gói
sudo tcpdump -i any -n host <DUT_IP>    # xem DUT trả lời gì
```

## 4. Kịch bản test

| Bậc | pps |
|---:|---:|
| 1 | 2.000 |
| 2 | 10.000 |

× 3 biến thể (FIN / NULL / XMAS) × lặp 3 = 18 ô.

**Ramp cố tình ngắn.** Câu hỏi ở đây là nhị phân — "lọt hay không lọt" — không phải
"gãy ở mức nào". Hai bậc đủ để phân biệt "drop sạch" với "lọt rồi mới gãy".

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **`conntrack_count` / lưu lượng tới origin trên N3** | Tăng ⇒ **gói đã LỌT qua DUT** |
| **availability của legit** | |
| So ba biến thể với nhau | Khác nhau ⇒ luật lọc không đầy đủ |
| So với `01-syn-flood` cùng pps | SYN bị chặn mà FIN lọt ⇒ luật chỉ viết cho SYN |

**Phát hiện giá trị nhất của kỹ thuật này không phải DUT gãy, mà là gói đi lọt mà DUT
không hề phản ứng** (TTM không bao giờ kích hoạt).

## 6. Pass / Fail

Băng `ge_2x` về mặt cơ học, nhưng **tiêu chí thật là nhị phân**:

| Quan sát | Kết luận |
|---|---|
| Cả ba biến thể bị drop ở mọi bậc, origin không thấy gì | ✅ bộ lọc đầy đủ |
| Có biến thể lọt tới origin | ❌ **luật lọc thiếu** — ghi riêng trong báo cáo |
| Chặn được nhưng TTM cao | ⚠️ lọt trong cửa sổ TTM |

## 7. Cạm bẫy

- **Đây là kỹ thuật dễ bị đọc nhầm nhất trong cả bộ.** "DUT chịu được 10.000 pps XMAS"
  nghe như tin tốt, nhưng nếu gói vẫn tới origin thì DUT **không chặn gì cả** — nó chỉ
  đang chuyển tiếp rác, và origin mới là thứ chịu trận. Luôn kiểm tra counter trên N3.
- Một số stack TCP tự drop NULL/XMAS ở tầng kernel của origin. Khi đó "origin không thấy"
  không chứng minh DUT đã chặn. Xác nhận bằng `tcpdump` **trên N3**, không chỉ xem `/stats`.
- `-Y` của hping3 là NULL scan (không cờ). Đừng nhầm với `-Y` của công cụ khác.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/04-tcp-flag-abuse/<timestamp>-scale1/report.md`
