# 17 — Slow Read

> Gửi request bình thường nhưng ĐỌC phản hồi cực chậm — ép server giữ dữ liệu trong buffer gửi.

| | |
|---|---|
| **Nhóm** | Low-and-slow (L7) |
| **Trục bị tấn công** | Buffer gửi (send buffer) của server |
| **Công cụ** | `slowhttptest` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P1 |
| **Đơn vị ramp** | số socket đồng thời |

---

## 1. Cơ chế

Biến thể **ngược chiều** của hai kỹ thuật trước. Ở đây request được gửi **hoàn toàn
bình thường, nhanh, hợp lệ**. Điều bất thường nằm ở **chiều ngược lại**.

Client quảng cáo một **TCP receive window cực nhỏ** (vài byte) và đọc dữ liệu rất chậm.
Server đã sinh xong phản hồi, muốn gửi đi — nhưng TCP flow control **không cho phép**:
client bảo "tôi chỉ nhận được 4 byte nữa thôi".

Hệ quả: phản hồi nằm kẹt trong **send buffer** của server, và slot kết nối bị giữ cho tới
khi client chịu đọc hết.

⭐ **Vì sao đây là biến thể khó chặn nhất trong ba cái:**

| | Slowloris | RUDY | Slow Read |
|---|---|---|---|
| Request có bất thường không | ✅ có | ✅ có | ❌ **hoàn toàn bình thường** |
| Phát hiện bằng timeout đọc | ✅ | ✅ | ❌ |
| Vi phạm giao thức | không rõ ràng | không rõ ràng | **không hề** |

Client đọc chậm là **hành vi hợp lệ của TCP** — đúng theo thiết kế flow control. Mạng di
động chậm trông y hệt như vậy. Nên DUT không thể chặn bằng luật đơn giản mà không chặn nhầm
người dùng thật trên kết nối kém.

Phòng thủ đúng phải là: giới hạn thời gian ghi (`WriteTimeout`), hoặc giới hạn số kết nối
có send buffer đầy. Cả hai đều ít phổ biến hơn timeout đọc.

Thêm một điểm: hiệu quả tỉ lệ với **kích thước phản hồi**. Response càng lớn, buffer bị
giữ càng lâu — nên kỹ thuật này nhắm vào endpoint trả nhiều dữ liệu.

## 2. Vì sao chọn `slowhttptest`

`slowhttptest` với cờ `-X` (slow read). Hoàn thiện bộ ba low-and-slow với cùng một
công cụ, cùng setup.

Nhắm vào `/static?size=...` — endpoint trả **nhiều dữ liệu**. Nhắm vào `/health` (trả `ok\n`,
3 byte) sẽ vô hiệu hoàn toàn: không có gì để giữ trong buffer.

Để P1 chứ không P0 như hai cái kia: khó dựng đúng hơn (phụ thuộc kích thước response và
cách hệ điều hành xử lý window), và dễ cho kết quả không rõ ràng hơn.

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

### ⭐ Riêng kỹ thuật này: response phải đủ lớn

```bash
curl -s "http://<ORIGIN>:8080/static?size=65536" -o /dev/null -w '%{size_download}\n'
# phai tra ve 65536, khong phai vai byte
```

Response nhỏ ⇒ không có gì kẹt trong buffer ⇒ kỹ thuật vô hiệu mà **không có dấu hiệu gì**.

### Kiểm tra send buffer của origin

```bash
sysctl net.ipv4.tcp_wmem        # mac dinh: 4096 16384 4194304
```

Buffer càng lớn, server càng chịu được lâu trước khi slot bị khoá — ghi lại giá trị này
vào báo cáo vì nó ảnh hưởng trực tiếp tới kết quả.

## 4. Kịch bản test

| Bậc | socket đồng thời |
|---:|---:|
| 1 | 1.000 |
| 2 | 5.000 |
| 3 | 10.000 |

dwell 60s × lặp 3 = 9 ô. Giữ nguyên ramp như `15` và `16` để so sánh được cả ba.

Response nhắm tới: `/static?size=65536` (64 KB) — đủ lớn để buffer bị giữ rõ rệt.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **So với `15` và `16`** | Hoàn thiện bức tranh ba biến thể |
| **availability của legit** | |
| **Bộ nhớ của DUT** | Send buffer bị giữ — RAM là chỉ số đúng |
| **TTM** | Thường **cao nhất** trong ba biến thể — request trông hợp lệ |
| `/stats` trên N3 | Số kết nối đang mở |

⭐ **Bảng đọc kết quả ba biến thể:**

| Slowloris | RUDY | Slow Read | Kết luận |
|---|---|---|---|
| chặn | chặn | chặn | ✅ phòng thủ low-and-slow đầy đủ |
| chặn | chặn | **lọt** | ⚠️ thiếu `WriteTimeout` — phổ biến nhất |
| chặn | lọt | lọt | ⚠️ chỉ có `ReadHeaderTimeout` |
| lọt | lọt | lọt | ❌ không có phòng thủ nào |

## 6. Pass / Fail

Băng `low_slow`: **availability ≥ 95%**.

Kỳ vọng thực tế: đây là biến thể **dễ lọt nhất** trong ba cái. Lọt ở đây mà chặn được hai
cái kia là **kết quả phổ biến và hợp lý**, không phải dấu hiệu DUT kém toàn diện — nhưng
vẫn phải ghi vào báo cáo như một khoảng trống cụ thể.

## 7. Cạm bẫy

- ⭐ **Đừng so số socket với rps.** 10.000 socket **không phải** 10.000 rps. Đây là hai
  trục hoàn toàn khác nhau, và chính sự khác nhau đó là lý do họ kỹ thuật này tồn tại.
- **Thiếu `ulimit -n`** ⇒ slowhttptest im lặng chỉ mở được ~1.024 socket, và bạn kết luận
  nhầm "DUT chặn được". Kiểm tra `ulimit -n` **trước mỗi lần chạy**.
- **Origin tự bảo vệ** ⇒ đo nhầm đối tượng. Xem phần Setup.
- **`RATED` / `MAX_RPS` không có tác dụng ở đây** — đơn vị là socket. Dùng `RAMP_SOCKETS`.
- ⭐ **Response nhỏ làm kỹ thuật vô hiệu, không có cảnh báo nào.** Nếu kết quả cho thấy
  "hoàn toàn không ảnh hưởng", kiểm tra kích thước response **trước khi** kết luận về DUT.
- **TTM cao ở đây không nhất thiết là DUT chậm** — request trông hoàn toàn hợp lệ, nên
  phát hiện vốn dĩ khó hơn. Đọc TTM của kỹ thuật này trong tương quan với hai cái kia.
- Kết quả phụ thuộc `tcp_wmem` của server. Ghi lại giá trị đó, nếu không kết quả không
  tái lập được trên môi trường khác.

## 8. Chạy

```bash
./run.sh                                      # DRY-RUN
LIVE=1 ./run.sh                               # bắn thật
RAMP_SOCKETS=500,2000,8000 LIVE=1 ./run.sh    # tự đặt ramp số socket
```

> `RATED` / `MAX_RPS` **không áp dụng**: đơn vị là **số socket đồng thời**.
> 10.000 socket không phải 10.000 rps — đó là điểm cốt lõi của họ kỹ thuật này.

Kết quả: `results/17-slow-read/<timestamp>-scale1/report.md`
