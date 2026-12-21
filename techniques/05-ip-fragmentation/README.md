# 05 — IP fragmentation flood

> Gửi mảnh gói IP không bao giờ ghép đủ, làm đầy bộ đệm ghép mảnh của DUT.

| | |
|---|---|
| **Nhóm** | Protocol / state-exhaustion (L3-L4) |
| **Trục bị tấn công** | Bộ đệm ghép mảnh (reassembly buffer) |
| **Công cụ** | `scapy` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P2 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Khi một gói IP bị chia mảnh, thiết bị nhận phải **giữ các mảnh trong bộ nhớ** chờ
đủ bộ rồi mới ghép lại. Tấn công khai thác đúng chỗ đó: gửi mảnh **không bao giờ đủ bộ**.

Mỗi mảnh mồ côi chiếm một ô trong bảng ghép mảnh, giữ tới khi hết thời gian chờ
(mặc định Linux 30s). Bất đối xứng: attacker gửi một mảnh rồi quên; DUT phải nhớ nó 30 giây.

Điểm quyết định: **mỗi gói phải có `IP.id` khác nhau**. Dùng chung một `IP.id` thì mọi
mảnh thuộc về *cùng một* gói đang chờ ghép, và nạn nhân chỉ giữ **đúng MỘT ô** — tấn công
không có tác dụng gì.

> Đây chính là lỗi có trong bộ orchestrator gốc: nó dựng một gói rồi gửi lặp, `IP.id` cố
> định. `_scapy_runner.py` ở đây đã sửa — random `IP.id`, `frag` và độ dài mỗi gói.

## 2. Vì sao chọn `scapy`

`scapy`, không phải `hping3` — đây là **ngoại lệ duy nhất** trong nhóm L3/L4.

`hping3` có cờ phân mảnh (`-x`, `-f`) nhưng **không kiểm soát được `IP.id` theo từng gói**,
mà đó lại là yếu tố quyết định tấn công có tác dụng hay không. Dùng hping3 ở đây sẽ cho
kết quả "DUT chịu được" một cách giả tạo.

Đánh đổi đã chấp nhận: scapy là Python nên **chậm** — thực tế vài nghìn pps. Nhưng kỹ
thuật này no **bộ nhớ**, không no băng thông: 2.000 pps × 30s timeout = 60.000 mảnh mồ côi
đang chờ, đủ gây áp lực thật. Volume không phải thứ cần ở đây.

## 3. Setup riêng cho kỹ thuật này

Trên **N5**:

```bash
sudo apt install -y python3-scapy        # hoặc: pip install scapy
sudo setcap cap_net_raw+ep "$(readlink -f "$(which python3)")"
```

Kiểm tra scapy gửi được gói thô:

```bash
sudo python3 -c "from scapy.all import IP,send; send(IP(dst='<DUT_IP>')/b'x', verbose=1)"
```

⚠️ **Kiểm tra đường truyền không tự ghép mảnh hộ bạn.** Một số NIC có offload
(`rx-gro`, `lro`) sẽ ghép mảnh trước khi DUT thấy, làm tấn công vô hiệu mà bạn không biết:

```bash
sudo ethtool -K <iface> gro off lro off      # trên N5
```

## 4. Kịch bản test

| Bậc | pps | Mảnh mồ côi tích luỹ (timeout 30s) |
|---:|---:|---:|
| 1 | 1.000 | ~30.000 |
| 2 | 5.000 | ~150.000 |

Lặp 3 = 6 ô. Ramp ngắn vì scapy không đẩy cao hơn được, và cũng **không cần**: áp lực
đến từ số ô bị giữ, không từ pps.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| **availability của legit** | |
| **bộ nhớ của DUT** (nếu đọc được) | Chỉ số *đúng* cho kỹ thuật này — nó no RAM |
| **TTR** | Sau khi dừng, bảng ghép mảnh phải xả trong ~30s |
| `rx_drop` trên N3 | Mảnh có lọt qua DUT không |

TTR dài hơn 30s đáng kể ⇒ DUT không xả bảng đúng cách.

## 6. Pass / Fail

Băng `ge_2x`: fail-mode graceful + TTR ≤ 30s.

TTR đặc biệt có ý nghĩa ở đây vì nó **trùng với timeout ghép mảnh**. Hồi phục đúng 30s ⇒
DUT chỉ đang chờ timeout tự nhiên. Lâu hơn nhiều ⇒ có rò rỉ bộ nhớ.

## 7. Cạm bẫy

- ⭐ **`IP.id` cố định làm tấn công vô hiệu hoàn toàn.** Nếu kết quả cho thấy "DUT hoàn
  toàn không hề hấn", kiểm chứng `_scapy_runner.py` đang random `IP.id` thật (nó có, nhưng
  đây là lỗi bộ gốc từng mắc nên đáng kiểm tra lại).
- **Offload của NIC ghép mảnh hộ** — tắt `gro`/`lro` trên N5, nếu không bạn đang gửi gói
  nguyên vẹn mà tưởng là mảnh.
- scapy chậm là **bình thường**, không phải lỗi. Đừng tăng pps để "bù" — hãy tăng thời
  gian dwell nếu muốn áp lực lớn hơn.
- Đây là kỹ thuật duy nhất nhóm L3/L4 không dùng hping3. Đừng "thống nhất công cụ" ở đây.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/05-ip-fragmentation/<timestamp>-scale1/report.md`
