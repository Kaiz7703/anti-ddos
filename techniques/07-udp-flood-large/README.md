# 07 — UDP flood — gói lớn (no băng thông)

> Bắn gói UDP 1400 byte để lấp đầy ĐƯỜNG TRUYỀN — kỹ thuật duy nhất thực sự chạm trần 1G.

| | |
|---|---|
| **Nhóm** | Volumetric (L3-L4) |
| **Trục bị tấn công** | bps — băng thông đường truyền |
| **Công cụ** | `hping3` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P2 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Mặt còn lại của `06-udp-flood-small`. Ở đây **kích thước gói mới là vũ khí**.

Mỗi gói mang 1400 byte payload, nên chỉ cần **~89.000 pps là lấp kín 1 Gbps**. Số gói
nhỏ hơn 22 lần so với gói 64 byte, nhưng băng thông thì chạm trần.

Điều này quan trọng vì nó mô phỏng kiểu tấn công **không thể chống đỡ tại chỗ**: khi
đường truyền đã đầy, gói hợp lệ **không còn chỗ để đi vào** — DUT có lọc giỏi đến đâu
cũng vô nghĩa, vì nó chỉ thấy phần đã lọt qua đường ống đầy.

Đây là kỹ thuật duy nhất trong cả bộ test cho thấy **giới hạn thật của phòng thủ tại
chỗ**, và vì sao thực tế phải scrub ở thượng nguồn.

| Bậc | pps | Băng thông | % link 1G |
|---:|---:|---:|---:|
| 1 | 5.000 | 56 Mbps | 6% |
| 2 | 20.000 | 224 Mbps | 22% |
| 3 | 50.000 | 560 Mbps | **56%** |

## 2. Vì sao chọn `hping3`

`hping3 --udp -d 1400`. Cùng công cụ với `06` — chỉ khác đúng một cờ `-d`.

Giữ **1400 byte chứ không phải 1472**: tránh phân mảnh IP (MTU 1500 − 20 IP − 8 UDP = 1472,
nhưng để biên an toàn cho mọi encapsulation trong lab). Nếu gói bị phân mảnh, bạn vô tình
đang test `05-ip-fragmentation` chứ không phải kỹ thuật này.

## 3. Setup riêng cho kỹ thuật này

Giống `06-udp-flood-small`:

```bash
sudo apt install -y hping3
sudo setcap cap_net_raw+ep "$(which hping3)"
sudo iptables -t raw -A OUTPUT -j NOTRACK
```

⚠️ **Riêng kỹ thuật này: kiểm tra MTU trước khi chạy.**

```bash
ip link show <iface> | grep mtu                       # phải là 1500
ping -M do -s 1400 -c 2 <DUT_IP>                      # không được báo "message too long"
```

MTU nhỏ hơn 1500 ⇒ gói bị phân mảnh ⇒ bạn đang đo nhầm kỹ thuật.

⭐ **Và cảnh báo quan trọng nhất của cả lab:** kỹ thuật này đẩy link tới 56%. Nếu chạy
song song với bất kỳ kỹ thuật L7 nào, **cả hai đều mất giá trị** vì link bão hoà. Chạy
một mình.

## 4. Kịch bản test

| Bậc | pps | Băng thông |
|---:|---:|---:|
| 1 | 5.000 | 56 Mbps |
| 2 | 20.000 | 224 Mbps |
| 3 | 50.000 | **560 Mbps (56% link)** |

Lặp 3 = 9 ô. **Dừng ở 50.000 pps**, không đẩy cao hơn: ở 89.000 pps link đầy 100%, và
khi đó traffic **đo lường** của chính bạn (probe, Prometheus, legit) cũng không đi được
→ bạn mất khả năng quan sát đúng lúc cần nó nhất.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **% băng thông link đã dùng** | Chỉ số chính — đọc từ `tx_bytes` của N5 |
| **availability của legit** | |
| **TTM** | DUT có nhận ra không, hay chỉ bị chôn vùi |
| **TTR** | |

So sánh bắt buộc với `06-udp-flood-small`: nếu DUT gục ở **56 Mbps** (gói nhỏ, bậc 3 của
`06` là 31 Mbps) mà chịu được 560 Mbps ở đây, thì DUT bị giới hạn bởi **pps**, không phải
băng thông — một kết luận kiến trúc rất có giá trị cho báo cáo.

## 6. Pass / Fail

Băng `ge_2x`: fail-mode graceful + TTR ≤ 30s.

**Nhưng với kỹ thuật này, "fail" ở bậc 3 không phải lỗi của DUT.** Khi link đầy 56% và
legit bắt đầu rớt, đó là vật lý của đường truyền. Báo cáo phải nói rõ: thiết bị tại chỗ
không thể chống tấn công lớn hơn đường truyền của nó — cần scrubbing thượng nguồn.

## 7. Cạm bẫy

- ⭐ **Đừng chạy chung với kỹ thuật nào khác.** 56% link là đủ để làm sai lệch mọi phép
  đo song song.
- **MTU** — xem phần Setup. Gói bị phân mảnh biến kỹ thuật này thành kỹ thuật khác.
- Đẩy lên 89.000 pps (100% link) sẽ làm **chính hệ đo lường mù**: blackbox probe, scrape
  Prometheus, k6 đều phải đi qua link đó. Bạn sẽ có một ô đo không đọc được.
- Kết quả "DUT chịu được 560 Mbps" hợp lệ, nhưng phải ghi kèm: *tấn công thật thường
  đo bằng chục Gbps, vượt xa mọi đường truyền truy cập.*

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/07-udp-flood-large/<timestamp>-scale1/report.md`
