# 02 — ACK flood

> Gửi ồ ạt gói ACK không thuộc kết nối nào, ép DUT tra bảng trạng thái cho từng gói rác.

| | |
|---|---|
| **Nhóm** | Protocol / state-exhaustion (L3-L4) |
| **Trục bị tấn công** | CPU tra cứu bảng trạng thái (conntrack) |
| **Công cụ** | `hping3` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P2 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Khác SYN flood ở chỗ **không tạo trạng thái mới** — nó ép DUT *tra cứu* trạng thái.

Mỗi gói ACK tới, firewall có trạng thái buộc phải hỏi: "gói này thuộc kết nối nào?"
Tra bảng, không thấy, rồi mới drop. **Chi phí nằm ở lần tra cứu đó**, và nó xảy ra với
100% số gói.

Vì sao đáng test riêng dù SYN flood đã có:
- SYN flood no **bảng** (hết chỗ) → SYN cookie hoá giải được.
- ACK flood no **CPU** (tra cứu) → SYN cookie **không giúp gì**.

Nhiều DUT chống SYN flood rất tốt nhưng gục trước ACK flood, vì hai cơ chế phòng thủ
hoàn toàn khác nhau. Cũng là vector hay được dùng để **vượt qua thiết bị chỉ lọc SYN**.

## 2. Vì sao chọn `hping3`

`hping3` với cờ `-A`. Cùng lý do như SYN flood: đặt cờ TCP tuỳ ý + pace pps + spoof.

Chỉ chạy `spoof: rand` (không chạy `none`): với ACK flood, IP nguồn thật không cho thêm
thông tin gì — gói vốn đã không thuộc kết nối nào, nên DUT không thể đối chiếu nguồn.
Giảm từ 3 xuống 1 chế độ nguồn cắt 2/3 thời gian chạy mà không mất dữ liệu.

## 3. Setup riêng cho kỹ thuật này

Giống `01-syn-flood` — nếu đã làm thì không cần làm lại:

```bash
sudo apt install -y hping3
sudo setcap cap_net_raw+ep "$(which hping3)"
sudo iptables -t raw -A OUTPUT -j NOTRACK
```

Thêm một việc **chỉ kỹ thuật này cần**: theo dõi conntrack của DUT (nếu truy cập được)
hoặc của origin trong lúc chạy:

```bash
watch -n1 'cat /proc/sys/net/netfilter/nf_conntrack_count'
```

## 4. Kịch bản test

| Bậc | pps |
|---:|---:|
| 1 | 1.000 |
| 2 | 5.000 |
| 3 | 10.000 |
| 4 | 20.000 |

Chỉ `spoof: rand`, lặp 3 = 12 ô. Băng thông không đáng kể: 20.000 pps × 64 B = **10 Mbps**.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| **CPU của DUT** | Chỉ số *chính* ở kỹ thuật này — chi phí nằm ở CPU tra cứu |
| **availability của legit** | Người thật còn vào được không |
| **TTM / TTR** | |
| `conntrack_count` | Nếu **không** tăng mà CPU vẫn cao ⇒ đúng là chi phí tra cứu |

So sánh trực tiếp với `01-syn-flood` ở **cùng mức pps**: DUT nào chịu SYN tốt mà gục
trước ACK thì lỗ hổng nằm ở đường xử lý gói, không phải ở bảng backlog.

## 6. Pass / Fail

Băng `ge_2x`: fail-mode graceful + TTR ≤ 30s. Không đòi availability.

## 7. Cạm bẫy

- **Đừng so pps giữa kỹ thuật này và SYN flood rồi kết luận "cái nào mạnh hơn"** —
  chúng no hai tài nguyên khác nhau. So *hành vi của DUT*, đừng so con số pps.
- DUT là proxy L7 (không có trạng thái L4) thì ACK flood gần như vô hại — kết quả "DUT
  chịu được" ở đây **không phải điểm cộng**, nó chỉ nghĩa là kiến trúc không liên quan.
- Không có metric CPU của DUT thì kỹ thuật này mất một nửa giá trị. Nếu truy cập được
  DUT, chạy `sar -u 1` trên đó trong lúc test.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/02-ack-flood/<timestamp>-scale1/report.md`
