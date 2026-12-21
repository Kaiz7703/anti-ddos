# 15 — Slowloris

> Mở hàng nghìn kết nối rồi nhỏ giọt header mãi không kết thúc — chiếm slot kết nối với gần như không tốn tài nguyên.

| | |
|---|---|
| **Nhóm** | Low-and-slow (L7) |
| **Trục bị tấn công** | ⭐ Slot kết nối đồng thời — trục ĐỘC LẬP với rps |
| **Công cụ** | `slowhttptest` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P0 |
| **Đơn vị ramp** | số socket đồng thời |

---

## 1. Cơ chế

Mở một kết nối, gửi dòng đầu của request HTTP, rồi **nhỏ giọt thêm một header mỗi
10 giây, mãi mãi**:

```
GET /health HTTP/1.1\r\n
Host: target\r\n
X-a: 1\r\n          <- sau 10 giay
X-b: 2\r\n          <- sau 10 giay nua
...                   <- khong bao gio gui dong trong ket thuc header
```

Server **buộc phải chờ** — nó chưa biết request có kết thúc hay không, nên giữ slot mở.
Nhân lên 10.000 kết nối, và mọi slot đều bị chiếm.

⭐ **Vì sao đây là P0 — ưu tiên cao nhất cùng với GET flood:**

| | Slowloris | GET flood |
|---|---|---|
| Băng thông cần | **~vài chục kbps** | 480 Mbps |
| CPU trên N5 | **< 1 core** | nhiều core |
| RAM trên N5 | **~100 MB** cho 10.000 socket | hàng GB |
| Trục bị tấn công | **slot kết nối** | rps |

Rẻ nhất trong cả bộ test, mà khả năng hạ DUT **cao nhất**.

Và điểm quyết định: **một DUT giới hạn ở 50.000 rps hoàn toàn không được bảo vệ gì trước
kỹ thuật này.** Rate-limit đếm request/giây; Slowloris gửi gần như **không có request nào**.
Nó hoàn toàn vô hình với mọi ngưỡng dựa trên tần suất.

Phòng thủ đúng phải là timeout đọc header, giới hạn kết nối theo IP, hoặc reverse proxy
đệm request — tất cả đều là cơ chế **khác** với rate-limit.

## 2. Vì sao chọn `slowhttptest`

`slowhttptest` với cờ `-H`. Đây là công cụ chuẩn công nghiệp cho cả ba biến thể
low-and-slow, và là lựa chọn duy nhất hợp lý: nó quản lý vòng đời hàng nghìn socket, nhỏ
giọt theo lịch, và tự báo cáo thời điểm dịch vụ trở nên không khả dụng.

Không chọn `vegeta`/`k6`: chúng gửi request **hoàn chỉnh**, không nhỏ giọt được.

Tham số đã chọn trong adapter:
- `-i 10` — giãn cách 10s giữa các lần nhỏ giọt (đủ chậm để tiết kiệm, đủ nhanh để không
  bị timeout mặc định cắt)
- `-r min(conns, 500)` — tốc độ mở kết nối, chặn ở 500/s để không vô tình thành CPS flood
- `-x 24` — độ dài mỗi lần gửi thêm
- `-p 3` — ngưỡng coi là "service unavailable"

## 3. Setup riêng cho kỹ thuật này

Trên **N5**:

```bash
sudo apt install -y slowhttptest

# ⭐ BAT BUOC: 10.000 socket can file descriptor
ulimit -n 65535
# vinh vien:
echo "* soft nofile 1048576" | sudo tee -a /etc/security/limits.conf
echo "* hard nofile 1048576" | sudo tee -a /etc/security/limits.conf

# xac nhan
ulimit -n                                   # phai >= 65535
```

### ⭐ Origin PHẢI KHÔNG tự bảo vệ

`common/origin/origin.go` cố tình đặt:

```go
ReadHeaderTimeout: 0,    // 0: de DUT la noi chan slowloris, khong phai origin
ReadTimeout:       0,    // 0 = khong gioi han
IdleTimeout:       120 * time.Second,
```

Đây **không phải thiếu sót cấu hình**. Một web server bình thường sẽ tự ngắt kết nối nhỏ
giọt sau vài giây — và nếu origin làm vậy, bạn đang đo **origin tự bảo vệ**, không phải đo
DUT. Để kết luận "DUT chặn được" có nghĩa, origin phải **cố tình không tự vệ**.

```bash
# tren N3, xac nhan origin giu duoc nhieu socket
docker compose --profile origin up -d
grep -A3 ulimits docker-compose.yml        # nofile: 1048576
```

### DUT là proxy hay L3 inline?

| Kiểu DUT | Kết nối nhỏ giọt dừng ở đâu | Cấu hình origin |
|---|---|---|
| Reverse proxy | **tại DUT** — origin không thấy gì | ít quan trọng |
| L3 inline trong suốt | **đi thẳng tới origin** | **cực kỳ quan trọng** |

Nếu không chắc DUT thuộc loại nào, chạy kỹ thuật rồi xem `conntrack_count` trên N3: tăng
theo số socket ⇒ L3 inline.

## 4. Kịch bản test

| Bậc | socket đồng thời | RAM trên N5 |
|---:|---:|---:|
| 1 | 1.000 | ~10 MB |
| 2 | 5.000 | ~50 MB |
| 3 | 10.000 | ~100 MB |

dwell 60s × lặp 3 = 9 ô. Toàn bộ kỹ thuật tốn **dưới 1 core và ~100 MB** trên N5.

Đổi mốc:

```bash
RAMP_SOCKETS=500,2000,8000,20000 LIVE=1 ./run.sh
```

Nếu DUT chịu được 10.000 socket, đẩy lên 20.000–50.000 — N5 vẫn dư sức, và điểm gãy thật
có thể cao hơn nhiều.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **availability của legit 500 rps** | Người thật còn vào được không — kết luận chính |
| ⭐ **Số socket tại điểm gãy** | → `dut_profile.measured_concurrent`, con số datasheet KHÔNG có |
| **TTM** | DUT mất bao lâu để nhận ra kết nối nhỏ giọt |
| **TTR** | Sau khi dừng, slot được giải phóng nhanh không |
| `conntrack_count` trên N3 | Tăng ⇒ DUT **không** terminate, kết nối tới tận origin |

So với `10-http-get-flood`: nếu DUT giữ được 50.000 rps nhưng gãy ở 2.000 socket, báo cáo
phải nói rõ — **rating rps hoàn toàn không phản ánh năng lực ở trục này.**

## 6. Pass / Fail

Băng `low_slow`: **availability ≥ 95%**.

Chú ý băng này **không dùng tiêu chí theo cường độ** như nhóm rps. Lý do: không có "mốc
socket công bố" nào để so. Mọi bậc đều chấm bằng một tiêu chí — người dùng thật có còn
vào được không.

| Quan sát | Kết luận |
|---|---|
| Giữ ≥95% ở 10.000 socket | ✅ có phòng thủ low-and-slow hiệu lực |
| Gãy ở 1.000–5.000 socket | ❌ **lỗ hổng nghiêm trọng** — rẻ để khai thác, dễ để lặp lại |
| TTM rất cao | ⚠️ có phòng thủ nhưng phản ứng quá chậm |

## 7. Cạm bẫy

- ⭐ **Đừng so số socket với rps.** 10.000 socket **không phải** 10.000 rps. Đây là hai
  trục hoàn toàn khác nhau, và chính sự khác nhau đó là lý do họ kỹ thuật này tồn tại.
- **Thiếu `ulimit -n`** ⇒ slowhttptest im lặng chỉ mở được ~1.024 socket, và bạn kết luận
  nhầm "DUT chặn được". Kiểm tra `ulimit -n` **trước mỗi lần chạy**.
- **Origin tự bảo vệ** ⇒ đo nhầm đối tượng. Xem phần Setup.
- **`RATED` / `MAX_RPS` không có tác dụng ở đây** — đơn vị là socket. Dùng `RAMP_SOCKETS`.
- **DUT là reverse proxy đệm request thì kỹ thuật này tự nhiên bị vô hiệu** — đó là kiến
  trúc đúng, và là kết quả tốt. Nhưng hãy xác nhận bằng `conntrack` trên N3 thay vì chỉ
  nhìn availability.

## 8. Chạy

```bash
./run.sh                                      # DRY-RUN
LIVE=1 ./run.sh                               # bắn thật
RAMP_SOCKETS=500,2000,8000 LIVE=1 ./run.sh    # tự đặt ramp số socket
```

> `RATED` / `MAX_RPS` **không áp dụng**: đơn vị là **số socket đồng thời**.
> 10.000 socket không phải 10.000 rps — đó là điểm cốt lõi của họ kỹ thuật này.

Kết quả: `results/15-slowloris/<timestamp>-scale1/report.md`
