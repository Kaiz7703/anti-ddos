# 01 — SYN flood

> Gửi ồ ạt gói SYN không bao giờ hoàn tất bắt tay, làm đầy bảng kết nối nửa mở của DUT.

| | |
|---|---|
| **Nhóm** | Protocol / state-exhaustion (L3-L4) |
| **Trục bị tấn công** | Bảng SYN backlog + conntrack |
| **Công cụ** | `hping3` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P1 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Mỗi gói SYM mở một kết nối **nửa mở**: DUT cấp một ô trong bảng backlog, gửi SYN-ACK,
rồi chờ ACK không bao giờ tới. Ô đó bị giữ cho tới khi hết thời gian chờ (thường 30–60s).

Bất đối xứng rất lớn: attacker tốn **64 byte và không giữ trạng thái gì**; DUT tốn một ô
bảng giữ trong hàng chục giây. 10.000 pps trong 60s = **600.000 ô** nếu DUT không có
SYN cookie.

Ba chế độ nguồn được chạy lần lượt — chính sự khác biệt giữa chúng mới là thông tin:

| spoof | Nguồn | Trả lời câu hỏi |
|---|---|---|
| `none` | IP thật của N5 | DUT có rate-limit theo từng IP không? |
| `rand` | ngẫu nhiên toàn dải | DUT xử lý nguồn phân tán thế nào? |
| `subnet:` | *(xem Cạm bẫy)* | DUT có gom theo prefix không? |

## 2. Vì sao chọn `hping3`

`hping3` vì nó là công cụ duy nhất trong bộ vừa **đặt được cờ TCP tuỳ ý**, vừa
**pace theo pps chính xác** (`-i uX`), vừa **spoof nguồn** (`--rand-source`) — ba thứ
kỹ thuật này cần cùng lúc.

Không chọn `hping3 --flood` làm mặc định: nó bắn tối đa không kiểm soát, nên bạn không
biết DUT gãy ở mức nào. Ramp có pace mới cho ra **điểm gãy**.

Không chọn `scapy`: chậm vì là Python, chỉ hợp để craft gói đặc biệt (xem `05-ip-fragmentation`).

## 3. Setup riêng cho kỹ thuật này

Trên **N5**:

```bash
sudo apt install -y hping3
sudo setcap cap_net_raw+ep "$(which hping3)"    # hoặc chạy bằng root

# conntrack của chính attacker đầy = ATTACKER tự drop, bạn tưởng DUT chặn
sudo iptables -t raw -A OUTPUT -j NOTRACK
```

Đo trần hping3 của máy bạn **trước** — nó chạy một luồng, một syscall mỗi gói:

```bash
../../common/scripts/00-measure-ceiling.sh      # xem §4
```

Thường trần ~30–60k pps. Bậc nào vượt trần đó là đo **generator**, không phải đo DUT.

## 4. Kịch bản test

| Bậc | pps | Gói trong 60s |
|---:|---:|---:|
| 1 | 1.000 | 60.000 |
| 2 | 2.000 | 120.000 |
| 3 | 5.000 | 300.000 |
| 4 | 10.000 | 600.000 |
| 5 | 20.000 | 1.200.000 |

× 3 chế độ nguồn (`none` / `rand` / `subnet:`) × lặp 3 = 45 ô.

Ramp bắt đầu từ **1.000 pps**, không phải 10.000: với DUT cỡ này, 10k pps đã vượt xa
điểm gãy, mọi bậc đều trả về "đã vỡ" và bạn thu được đúng 1 bit thông tin.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| **availability của legit 500 rps** | Người thật còn vào được không — đây mới là kết luận |
| **TTM** | DUT mất bao lâu để nhận ra và bật SYN cookie / chặn |
| **TTR** | Dừng tấn công rồi, bao lâu bảng backlog xả hết |
| `conntrack_count` trên N3 | Nếu nó tăng ⇒ SYN **lọt qua DUT** về tận origin |
| So `none` vs `rand` | Chênh lệch = DUT có dựa vào IP nguồn hay không |

⚠️ **drop-ratio không dùng được** ở kỹ thuật này: origin đếm HTTP request, không đếm gói.

## 6. Pass / Fail

Băng `ge_2x` (mọi bậc pps đều xếp vào đây): **không đòi availability**, đòi
**fail-mode graceful** và **TTR ≤ 30s**.

Lý do: pps flood ở mức này là quá tải rõ ràng, suy giảm là đúng kỳ vọng. Cái phải đạt là
DUT **không sập** và **hồi phục nhanh**.

## 7. Cạm bẫy

- ⚠️ **`subnet:10.99.0.0/16` KHÔNG bó được dải.** `hping3 --rand-source` random toàn
  `0.0.0.0/0`; không có cờ nào giới hạn theo CIDR. Nghĩa là **rate-limit theo prefix chưa
  được kiểm thử** — báo cáo tự gắn cờ 🟡 cho ô này. Muốn test thật phải bó ở lớp định tuyến.
- Spoofing chạy được vì lab không có uRPF/BCP38. Internet thật sẽ lọc bớt ⇒ kết quả là
  **cận trên**, không phải cận dưới.
- Quên `NOTRACK` trên N5 thì conntrack của chính attacker đầy trước, và bạn ghi nhầm
  "DUT chặn" trong khi thủ phạm là máy mình.
- hping3 cần `CAP_NET_RAW`. Thiếu quyền thì nó im lặng không gửi gì.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/01-syn-flood/<timestamp>-scale1/report.md`
