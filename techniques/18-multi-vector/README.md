# 18 — Multi-vector (nhiều trục đồng thời)

> POST flood và SYN flood chạy cùng lúc — tấn công hai đường xử lý khác nhau của DUT trong cùng một thời điểm.

| | |
|---|---|
| **Nhóm** | Composite / evasion |
| **Trục bị tấn công** | Hai trục cùng lúc: CPU proxy-path + CPU packet-path |
| **Công cụ** | `vegeta + hping3` |
| **Máy chạy** | N1/N4 (vegeta) + N5 (hping3) |
| **Ưu tiên** | P1 |
| **Đơn vị ramp** | rps (bội số của mốc) |

---

## 1. Cơ chế

Mọi kỹ thuật trước đều tấn công **một trục**. Tấn công thật hiếm khi lịch sự như vậy.

Kỹ thuật này chạy **đồng thời** hai thứ đánh vào hai đường xử lý hoàn toàn khác nhau:

| Thành phần | Chạy trên | Đánh vào |
|---|---|---|
| **POST flood** 25.000 rps | N1 + N4 | đường proxy L7 — parse HTTP, đệm body, chạy ruleset |
| **SYN flood** 5.000 pps | N5 | đường xử lý gói L3/L4 — bảng backlog, conntrack |

⭐ **Vì sao tổng không bằng tổng các phần:**

Hầu hết DUT **chia sẻ CPU** giữa hai đường này. Một thiết bị chịu được 50.000 rps khi *chỉ*
có L7, và chịu được 20.000 pps khi *chỉ* có SYN, hoàn toàn có thể gãy ở **25.000 rps + 5.000
pps** — mức mà riêng lẻ thì nó dư sức.

Thêm một hiệu ứng nữa, thường bị bỏ sót: **cơ chế mitigation xung đột nhau**. DUT bật
SYN cookie để chống SYN flood; SYN cookie đổi cách xử lý kết nối mới; điều đó lại ảnh
hưởng tới đường L7 đang chịu POST flood. Kết quả có thể tệ hơn nhiều so với dự đoán cộng
dồn đơn giản.

Đây là kỹ thuật **gần với tấn công thật nhất** trong cả bộ test.

## 2. Vì sao chọn `vegeta + hping3`

**Hai công cụ cùng lúc, mỗi cái trên máy riêng** — đây là lý do kiến trúc lab tách
N1/N4 (vegeta) khỏi N5 (hping3).

Chạy chung một máy sẽ hỏng phép đo: `hping3 --flood` lấp đầy tx ring của NIC và **làm chậm
chính SYN của vegeta**. Bạn sẽ đo sự giành giật tài nguyên trên máy tấn công, không đo DUT.

Mức đã chọn và lý do:
- **POST 0.5x = 25.000 rps** (425 Mbps), không phải 1.0x: ở 1.0x băng thông là 850 Mbps =
  85% link, và SYN flood còn chạy song song trên cùng đường truyền.
- **SYN 5.000 pps**: đủ để kích hoạt cơ chế chống SYN của DUT, đủ nhỏ để không chiếm băng thông.

## 3. Setup riêng cho kỹ thuật này

Cần chuẩn bị **cả hai nhóm máy**. Nếu đã chạy `10`/`11` và `01` thì đã xong:

### N1 + N4 (vegeta)
```bash
../../common/scripts/prep-attacker.sh
```

### N5 (hping3)
```bash
sudo apt install -y hping3
sudo setcap cap_net_raw+ep "$(which hping3)"
sudo iptables -t raw -A OUTPUT -j NOTRACK
```

### ⭐ Kiểm tra băng thông tổng trước khi chạy

```
POST 25.000 rps x 2.124 B x 8  =  425 Mbps
SYN  5.000 pps  x   64 B x 8  =    2,6 Mbps
legit  500 rps  x 1.477 B x 8  =    5,9 Mbps
-------------------------------------------
tong                            ≈  434 Mbps  =  43% link 1G   ✅
```

43% là an toàn. Nếu bạn tăng bậc POST, **tính lại con số này** — vượt 70% là mất khả năng
đo chính xác.

### Đồng bộ thời gian giữa các máy

Bắt buộc ở kỹ thuật này, vì hai tấn công phải thật sự **chồng lên nhau**:

```bash
timedatectl status | grep synchronized     # tren CA N1, N4, N5
```

## 4. Kịch bản test

Một bậc duy nhất, hai thành phần chạy song song:

| Thành phần | Mức | Máy |
|---|---:|---|
| POST flood | 0.5x = 25.000 rps | N1 + N4 |
| SYN flood | 5.000 pps | N5 |

dwell 60s × lặp 3 = 3 ô. Legit 500 rps chạy song song suốt từ N2.

Muốn đẩy mạnh hơn: `RAMP=0.75 ./run.sh` — nhưng kiểm tra lại băng thông tổng trước.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **So với `11` và `01` chạy riêng** | Đây là toàn bộ giá trị của kỹ thuật này |
| **Capacity Retention** | |
| **fail-mode** | `flap` đặc biệt đáng chú ý ở đây |
| **TTM** | DUT có xử lý được hai loại cùng lúc không |

⭐ **Bảng đọc kết quả — bắt buộc so sánh ba chiều:**

| POST 25k riêng | SYN 5k riêng | Cả hai | Kết luận |
|---|---|---|---|
| ok | ok | ok | ✅ hai đường xử lý độc lập thật |
| ok | ok | **gãy** | ⚠️ **chia sẻ CPU** — đây là phát hiện chính |
| ok | ok | flap | ❌ mitigation xung đột nhau |

Trường hợp thứ hai là thứ kỹ thuật này sinh ra để tìm, và **không kỹ thuật đơn lẻ nào
phát hiện được**.

## 6. Pass / Fail

Băng xếp theo bậc rps đại diện (25.000) → `le_1x`: availability ≥ **99%**,
p95 inflation ≤ **1,5x**.

Tiêu chí chặt là có chủ đích: 25.000 rps mới là **nửa mốc công bố**, và 5.000 pps là mức
thấp. Nếu DUT không giữ nổi ở đây, nó không đạt mốc trong điều kiện thực tế.

## 7. Cạm bẫy

- ⭐ **Đừng chạy kỹ thuật này mà bỏ các kỹ thuật đơn lẻ.** Không có số liệu riêng của
  `11` và `01` thì kết quả ở đây **không diễn giải được** — bạn không biết phần nào do
  thành phần nào.
- **Chạy hai công cụ trên cùng một máy sẽ cho kết quả sai.** Giữ đúng N1/N4 cho vegeta,
  N5 cho hping3.
- **Băng thông cộng dồn** — luôn tính tổng trước khi tăng bậc.
- Đồng hồ lệch giữa các máy ⇒ hai tấn công không thật sự chồng lên nhau ⇒ bạn đang chạy
  hai test tuần tự mà tưởng là đồng thời.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/18-multi-vector/<timestamp>-scale1/report.md`
