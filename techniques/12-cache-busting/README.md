# 12 — Cache-busting flood

> Mỗi request một URL khác nhau, ép mọi request phải đi tới tận origin — vô hiệu hoá toàn bộ lớp cache.

| | |
|---|---|
| **Nhóm** | Application layer (L7) |
| **Trục bị tấn công** | Đường đi tới origin — bỏ qua cache |
| **Công cụ** | `vegeta` |
| **Máy chạy** | N1 + N4 |
| **Ưu tiên** | P1 |
| **Đơn vị ramp** | rps (bội số của mốc) |

---

## 1. Cơ chế

Mọi kiến trúc web đều dựa vào cache: CDN, reverse proxy, cache của chính DUT. Nhờ nó,
10.000 request cho cùng một trang chỉ thành **một** lần chạm origin.

Kỹ thuật này phá chính xác giả định đó. Mỗi request mang một query string **chưa từng
thấy**:

```
GET /cache?rnd=18472  →  cache miss  →  đi tới origin
GET /cache?rnd=90213  →  cache miss  →  đi tới origin
GET /cache?rnd=44158  →  cache miss  →  đi tới origin
```

Tỉ lệ cache hit tụt về **0%**. Cùng một lượng request, nhưng tải lên origin tăng **gấp
hàng trăm lần** so với GET flood thường.

Vì sao đáng tách riêng khỏi `10-http-get-flood`: hai kỹ thuật tạo ra **cùng số request**,
nhưng hậu quả khác hẳn. Một hệ thống chống chịu tốt GET flood nhờ cache sẽ **gục ngay** ở
đây. Chênh lệch giữa hai kết quả chính là **mức độ phụ thuộc vào cache**.

Đây cũng là kỹ thuật khó lọc: mỗi URL thật sự khác nhau, nên không có luật tĩnh nào bắt
được mà không chặn nhầm người thật.

## 2. Vì sao chọn `vegeta`

`vegeta` ở chế độ `cache` — chế độ **duy nhất chạy qua shell**, không dùng file
targets tĩnh:

```bash
while :; do printf 'GET <url>/cache?rnd=%s%s\n\n' $RANDOM $RANDOM; done \
  | vegeta attack -lazy -rate=N ...
```

Lý do: file targets tĩnh **không thể** sinh URL mới mỗi request — mà đó chính là toàn bộ
kỹ thuật. Chế độ `-lazy` cho vegeta đọc targets từ stdin theo dòng.

`$RANDOM` hai lần để tránh trùng lặp: `$RANDOM` đơn chỉ có 32.768 giá trị, ở 25.000 rps
sẽ lặp lại sau hơn một giây và cache bắt đầu hit trở lại — **làm hỏng chính kỹ thuật**.

## 3. Setup riêng cho kỹ thuật này

Giống `10-http-get-flood`:

```bash
../../common/scripts/prep-attacker.sh
```

⭐ **Riêng kỹ thuật này: xác nhận cache thật sự bị bỏ qua.** Nếu DUT chuẩn hoá URL (bỏ
query string khi cache), kỹ thuật này **không có tác dụng** và bạn phải biết điều đó:

```bash
# goi hai lan voi rnd khac nhau, xem origin co nhan ca hai khong
curl -s http://<ORIGIN>:8080/reset
curl -s "http://<DUT>/cache?rnd=1" >/dev/null
curl -s "http://<DUT>/cache?rnd=2" >/dev/null
curl -s http://<ORIGIN>:8080/stats | grep cache
# phai thay 2 request toi origin, khong phai 1
```

Chỉ thấy 1 ⇒ DUT bỏ query string khi cache ⇒ ghi chú vào báo cáo và cân nhắc đổi sang
random **path** thay vì random query.

## 4. Kịch bản test

| Bậc | rps tổng | Ghi chú |
|---:|---:|---:|
| 0.10x | 5.000 | |
| 0.25x | 12.500 | |
| 0.50x | 25.000 | |
| 0.75x | 37.500 | |
| **1.00x** | **50.000** | mốc công bố |

dwell 60s × lặp 3 = 15 ô. Băng thông giống GET flood (~1.200 B/giao dịch) nên bậc 1.00x ở
mức 48% link — an toàn.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **Số request TỚI ORIGIN** (`/stats` trên N3) | Phát hiện chính — so với GET flood cùng rps |
| **Capacity Retention** | |
| **CPU / tải của origin** | Kỹ thuật này đánh origin, không chỉ đánh DUT |
| **drop_ratio** | Thấp hơn hẳn GET flood ⇒ DUT không lọc được |

⭐ **So sánh bắt buộc:** chạy kỹ thuật này và `10-http-get-flood` ở **cùng 25.000 rps**,
rồi đối chiếu số request tới origin:

| Quan sát | Kết luận |
|---|---|
| GET flood: ít tới origin; cache-bust: nhiều | Cache đang gánh phần lớn — và nó bị vô hiệu dễ dàng |
| Hai bên gần bằng nhau | Không có lớp cache nào hiệu lực |

## 6. Pass / Fail

| Băng | Tiêu chí |
|---|---|
| `le_1x` | availability ≥ **99%**, p95 inflation ≤ **1,5x** |

Lưu ý khi đọc: nếu `12` cho kết quả **tệ hơn hẳn** `10` ở cùng rps, vấn đề không nằm ở
năng lực lọc của DUT mà ở **kiến trúc phụ thuộc cache**. Đó là một khuyến nghị khác hẳn
trong báo cáo.

## 7. Cạm bẫy

- ⭐ **DUT chuẩn hoá URL khi cache ⇒ kỹ thuật vô hiệu mà không có dấu hiệu gì.** Luôn
  chạy bước xác nhận trong phần Setup trước.
- **`$RANDOM` đơn không đủ ngẫu nhiên** ở tốc độ cao (32.768 giá trị). Scenario dùng hai
  lần nối nhau — đừng rút gọn.
- Kỹ thuật này làm **origin** chịu tải thật. Nếu origin (N3, 4 core) gãy trước DUT, bạn
  đang đo origin. Theo dõi CPU của N3 và đối chiếu với trần đã đo ở `00-measure-ceiling.sh` §1.
- Đừng kết luận "DUT kém" khi thủ phạm là thiết kế cache của ứng dụng phía sau.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/12-cache-busting/<timestamp>-scale1/report.md`
