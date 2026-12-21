# 11 — HTTP POST flood

> Bắn POST có body — mỗi request buộc DUT và origin phải ĐỌC và XỬ LÝ dữ liệu, không chỉ định tuyến.

| | |
|---|---|
| **Nhóm** | Application layer (L7) |
| **Trục bị tấn công** | CPU xử lý body + băng thông chiều lên |
| **Công cụ** | `vegeta` |
| **Máy chạy** | N1 + N4 |
| **Ưu tiên** | P0 |
| **Đơn vị ramp** | rps (bội số của mốc) |

---

## 1. Cơ chế

Khác GET ở hai chỗ, và cả hai đều làm tăng chi phí:

**1. Chi phí xử lý.** GET chỉ cần đọc header rồi định tuyến. POST buộc phải **đọc hết body,
đệm nó, và nếu có WAF thì quét toàn bộ nội dung**. Với ModSecurity + OWASP CRS, quét body
1 KB tốn gấp nhiều lần so với chỉ kiểm header.

**2. Chi phí băng thông bất đối xứng.** Body đi theo **chiều lên** — chính là chiều mà
tấn công đang lấp đầy.

| Loại | Byte/giao dịch | rps lấp 85% link 1G |
|---|---:|---:|
| GET | ~1.200 | ~88.000 |
| **POST body 1 KB** | **~2.124** | **~50.000** |
| POST body 4 KB | ~5.300 | ~20.000 |

⭐ Đây là lý do `body_bytes` đặt **1024, không phải 4096**: ở 4 KB, trần link rơi xuống
**20.000 rps** — thấp hơn cả mốc 1x. Bạn sẽ đo đường truyền chứ không đo DUT, và tệ hơn,
báo cáo sẽ trông như DUT gãy ở 0,4x.

Với 1 KB, trần link đúng bằng 50.000 rps — vừa đủ chạm mốc, nên ramp dừng ở **0.75x** để
giữ biên an toàn.

## 2. Vì sao chọn `vegeta`

`vegeta` với `mode: post`. Cùng lý do như `10-http-get-flood`: mô hình mở, giữ đúng
tốc độ khi DUT gãy.

`body_bytes: 1024` là **quyết định thiết kế quan trọng nhất của kỹ thuật này** — xem phần
Cơ chế. Nếu datasheet của DUT có nói kích thước body dùng khi đo 50.000 rps, hãy chỉnh
theo con số đó và tính lại trần link.

## 3. Setup riêng cho kỹ thuật này

Giống `10-http-get-flood` (nếu đã làm thì không cần lặp lại):

```bash
../../common/scripts/prep-attacker.sh      # alias IP + sysctl + vegeta
```

⭐ **Riêng kỹ thuật này: xác nhận origin thực sự ĐỌC HẾT body.** Nếu origin trả lời ngay
mà không đọc body, bạn đang đo một đường đi rẻ hơn nhiều so với thực tế:

```bash
curl -s -X POST --data "$(head -c 1024 /dev/zero | tr '\0' 'x')" \
     http://<ORIGIN>:8080/api/post
# phai thay bytes_read = 1024 trong phan hoi
```

`origin.go` đã đọc hết body ở `/api/post` — kiểm tra này là để bắt lỗi cấu hình DUT ở giữa
(một số proxy đệm và cắt body).

## 4. Kịch bản test

Tải chia đôi N1 / N4. Body **1 KB**:

| Bậc | rps tổng | Băng thông | % link 1G |
|---:|---:|---:|---:|
| 0.10x | 5.000 | 85 Mbps | 8% |
| 0.25x | 12.500 | 212 Mbps | 21% |
| 0.50x | 25.000 | 425 Mbps | 42% |
| **0.75x** | **37.500** | **637 Mbps** | **64% — dừng ở đây** |

dwell 60s × lặp 3 = 12 ô.

⚠️ **Ramp dừng ở 0.75x, không tới 1.00x.** Ở 50.000 rps POST, băng thông là **850 Mbps =
85% link** — vượt ngưỡng an toàn, và hệ đo lường sẽ bắt đầu bị ảnh hưởng. Đây là giới hạn
của lab, **không phải** kết luận về DUT, và báo cáo phải ghi đúng như vậy.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **Capacity Retention** | |
| **So p95 với `10-http-get-flood` ở cùng rps** | Chênh lệch = chi phí xử lý body |
| **CPU của DUT so với GET flood** | WAF quét body đắt hơn nhiều |
| **drop_ratio** | |
| **% băng thông đã dùng** | Phải luôn kiểm tra ở kỹ thuật này |

So sánh **bắt buộc**: chạy `10` và `11` ở cùng **25.000 rps** rồi đối chiếu. Nếu POST tốn
CPU gấp nhiều lần, DUT đang quét body — thông tin kiến trúc có giá trị cho báo cáo.

## 6. Pass / Fail

| Băng | Tiêu chí |
|---|---|
| `le_1x` (mọi bậc ở đây) | availability ≥ **99%**, p95 inflation ≤ **1,5x** |

Vì ramp dừng ở 0.75x, **toàn bộ kỹ thuật này nằm trong băng `le_1x`** — tiêu chí chặt nhất.
Không đạt ở 0.75x là tín hiệu rõ ràng, vì đó còn chưa tới mốc công bố.

## 7. Cạm bẫy

- ⭐ **`body_bytes: 4096` sẽ phá hỏng phép đo.** Trần link rơi xuống 20.000 rps và báo
  cáo sẽ cho thấy "DUT gãy ở 0,4x" trong khi thủ phạm là đường truyền. Nếu phải tăng body,
  **tính lại trần link và giảm ramp tương ứng**.
- **Không chạy tới 1.00x được** là giới hạn lab. Đừng ghi "DUT đạt mốc POST 50.000 rps" —
  bạn chưa đo được điều đó.
- Proxy ở giữa có thể **đệm body** và trả lời sớm, làm DUT trông nhanh giả tạo. Kiểm tra
  `bytes_read` trên origin.
- Đừng so `drop_ratio` giữa GET và POST mà quên rằng chúng ở mức rps khác nhau.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/11-http-post-flood/<timestamp>-scale1/report.md`
