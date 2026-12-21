# 16 — Slow POST (RUDY)

> Khai báo Content-Length lớn rồi gửi body từng byte — ép server giữ buffer và chờ dữ liệu không bao giờ tới đủ.

| | |
|---|---|
| **Nhóm** | Low-and-slow (L7) |
| **Trục bị tấn công** | Buffer body + slot kết nối |
| **Công cụ** | `slowhttptest` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P0 |
| **Đơn vị ramp** | số socket đồng thời |

---

## 1. Cơ chế

Tên gốc **RUDY** — "R-U-Dead-Yet". Cùng họ với Slowloris nhưng tấn công **giai đoạn
khác của request**:

| | Slowloris | RUDY |
|---|---|---|
| Nhỏ giọt phần nào | **header** | **body** |
| Server đang chờ gì | dòng trống kết thúc header | đủ `Content-Length` byte |
| Tài nguyên bị giữ | slot kết nối | slot **+ buffer body** |

Cách làm: gửi header **hoàn chỉnh và hợp lệ**, khai báo `Content-Length: 10000000`, rồi
gửi body **một byte mỗi 10 giây**.

Server đã đọc xong header nên **không thể áp timeout header** — nó đã qua giai đoạn đó.
Giờ nó phải chờ đủ 10 triệu byte, và sẽ chờ rất lâu.

⭐ **Vì sao tách riêng khỏi Slowloris dù cùng công cụ:** hai cơ chế phòng thủ **hoàn toàn
khác nhau**.

| Phòng thủ | Chặn Slowloris | Chặn RUDY |
|---|---|---|
| `ReadHeaderTimeout` | ✅ | ❌ (header đã xong) |
| `ReadTimeout` toàn request | ✅ | ✅ |
| Giới hạn `Content-Length` | ❌ | ✅ |
| Reverse proxy đệm request | ✅ | ✅ |

Rất nhiều hệ thống đặt `ReadHeaderTimeout` (chặn được Slowloris) nhưng quên `ReadTimeout`
(để lọt RUDY). Chạy cả hai mới phát hiện được khoảng trống đó.

Thêm một điểm riêng: RUDY còn **chiếm bộ nhớ đệm**, không chỉ slot. Chi phí phía nạn nhân
cao hơn Slowloris.

## 2. Vì sao chọn `slowhttptest`

`slowhttptest` với cờ `-B` (body). Cùng công cụ với `15-slowloris` — chỉ khác một cờ,
và đó là chủ ý: giữ nguyên mọi biến số khác để **chênh lệch kết quả chỉ do cơ chế**.

Nhắm vào `/api/post` chứ không `/health`: cần một endpoint **thật sự nhận và đọc body**.
`origin.go` đọc hết body ở `/api/post` — nếu nhắm nhầm endpoint chỉ-GET, server sẽ từ chối
sớm và kỹ thuật vô hiệu.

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

### ⭐ Riêng kỹ thuật này: xác nhận endpoint nhận body

```bash
curl -s -X POST --data "test" http://<ORIGIN>:8080/api/post
# phai tra ve JSON co bytes_read, khong phai 404/405
```

Và xác nhận **không có giới hạn `Content-Length`** chặn sớm ở origin (DUT thì nên có —
đó là thứ đang được test).

## 4. Kịch bản test

| Bậc | socket đồng thời |
|---:|---:|
| 1 | 1.000 |
| 2 | 5.000 |
| 3 | 10.000 |

dwell 60s × lặp 3 = 9 ô. Giống `15-slowloris` để **so sánh trực tiếp được** — đây là mục
đích chính của việc giữ nguyên ramp.

```bash
RAMP_SOCKETS=500,2000,8000 LIVE=1 ./run.sh
```

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **So điểm gãy với `15-slowloris`** | Chênh lệch = khoảng trống trong cấu hình timeout |
| **availability của legit** | |
| **Bộ nhớ của DUT** | RUDY chiếm buffer, không chỉ slot — nên theo dõi RAM |
| **TTM / TTR** | |

⭐ **Bảng đọc kết quả so sánh:**

| Slowloris | RUDY | Kết luận |
|---|---|---|
| chặn được | chặn được | ✅ timeout đầy đủ cả hai giai đoạn |
| chặn được | **lọt** | ⚠️ có `ReadHeaderTimeout`, **thiếu `ReadTimeout`** |
| lọt | lọt | ❌ không có phòng thủ low-and-slow nào |
| lọt | chặn được | ⚠️ bất thường — kiểm tra lại cấu hình test |

## 6. Pass / Fail

Băng `low_slow`: **availability ≥ 95%**.

Phát hiện giá trị nhất ở đây là **sự khác biệt** so với `15-slowloris`, không phải pass/fail
đơn lẻ. Chạy cả hai rồi đối chiếu bằng bảng trên.

## 7. Cạm bẫy

- ⭐ **Đừng so số socket với rps.** 10.000 socket **không phải** 10.000 rps. Đây là hai
  trục hoàn toàn khác nhau, và chính sự khác nhau đó là lý do họ kỹ thuật này tồn tại.
- **Thiếu `ulimit -n`** ⇒ slowhttptest im lặng chỉ mở được ~1.024 socket, và bạn kết luận
  nhầm "DUT chặn được". Kiểm tra `ulimit -n` **trước mỗi lần chạy**.
- **Origin tự bảo vệ** ⇒ đo nhầm đối tượng. Xem phần Setup.
- **`RATED` / `MAX_RPS` không có tác dụng ở đây** — đơn vị là socket. Dùng `RAMP_SOCKETS`.
- ⭐ **Nhắm nhầm endpoint là lỗi riêng của kỹ thuật này.** Nếu URL không nhận body, server
  từ chối ngay và bạn kết luận nhầm "DUT chặn được". Kiểm tra `/api/post` trước.
- **Đừng chạy kỹ thuật này mà bỏ `15-slowloris`** — giá trị nằm ở phép so sánh giữa hai cái.
- Một số WAF giới hạn `Content-Length` tối đa. Nếu DUT trả `413 Payload Too Large` ngay,
  đó là phòng thủ **đúng** — ghi nhận và đọc kết quả theo hướng đó, đừng coi là lỗi test.

## 8. Chạy

```bash
./run.sh                                      # DRY-RUN
LIVE=1 ./run.sh                               # bắn thật
RAMP_SOCKETS=500,2000,8000 LIVE=1 ./run.sh    # tự đặt ramp số socket
```

> `RATED` / `MAX_RPS` **không áp dụng**: đơn vị là **số socket đồng thời**.
> 10.000 socket không phải 10.000 rps — đó là điểm cốt lõi của họ kỹ thuật này.

Kết quả: `results/16-slow-post-rudy/<timestamp>-scale1/report.md`
