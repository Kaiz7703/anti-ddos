# 00 — Legit baseline (chuẩn FPR)

> KHÔNG tấn công. Đo DUT phục vụ người dùng thật tốt đến đâu khi yên bình — mẫu số cho mọi kỹ thuật còn lại.

| | |
|---|---|
| **Nhóm** | False-positive / collateral |
| **Trục bị tấn công** | Không tấn công — đo trục HỢP LỆ |
| **Công cụ** | `k6` |
| **Máy chạy** | N2 |
| **Ưu tiên** | P0 — chạy ĐẦU TIÊN |
| **Đơn vị ramp** | rps hợp lệ (bội số của 500) |

---

## 1. Cơ chế

Phát traffic **giống người thật** qua DUT: think-time phân phối Poisson, phiên 3 bước
(`/health` → `/static` → `POST /api/post`), 4 User-Agent, 3 Accept-Language. Ramp tải hợp lệ
250 → 500 → 750 → 1.000 rps **mà không có bất kỳ tấn công nào**.

Hai thứ thu được, và cả hai đều không thể lấy từ chỗ khác:

1. **FPR nền** — tỉ lệ người dùng thật bị DUT chặn nhầm khi *không* có tấn công.
2. ⭐ **Trần legit sạch** — DUT thật sự proxy được bao nhiêu rps hợp lệ. Đây là **mẫu số**
   của Capacity Retention ở mọi kỹ thuật khác.

## 2. Vì sao chọn `k6`

`k6` chứ không phải `vegeta`, vì đây là chỗ duy nhất trong bộ test cần traffic **giống
người**. vegeta bắn phẳng từ một nguồn, một URL, không think-time, không phiên — nó *trông
như bot*. Nếu DUT chặn traffic vegeta, bạn không biết đó là false-positive hay là DUT nhận
dạng bot đúng. Với k6 thì bị chặn **là** false-positive.

Ở mọi kỹ thuật khác, vai trò của k6 là *probe đo lường*, nên chạy ở mức cố định 500 rps.
Chỉ ở đây nó là **đối tượng đo**, nên mới ramp.

## 3. Setup riêng cho kỹ thuật này

Trên **N2** (controller):

```bash
k6 version                      # cần k6
free -m                         # cần ≥2,5 GB trống
```

RAM: `fleet.js` quy đổi rps → iteration/giây (mỗi iteration = 2,3 request), rồi cấp
`VU = iter_rate × think × 1,15 × 1,5`, mỗi VU ≈ 3 MB:

| Bậc | rps | VU | RAM |
|---:|---:|---:|---:|
| 0.5x | 250 | 189 | 0,6 GB |
| 1.0x | 500 | 375 | 1,1 GB |
| 1.5x | 750 | 563 | 1,6 GB |
| 2.0x | 1.000 | 751 | **2,2 GB** |

Vừa node 4 GB ở cả 4 bậc. Chỉ cần đặt trần khi tăng `think_time_sec` lên ≥4s:

```yaml
# scenario.yaml → legit.max_vus: 1000
```

Không cần chuẩn bị gì trên N1/N4/N5 — kỹ thuật này không bắn tấn công.

## 4. Kịch bản test

| Bậc | rps hợp lệ | Ý nghĩa |
|---:|---:|---|
| 0.5x | 250 | nửa tải — phải hoàn hảo |
| **1.0x** | **500** | **mức cam kết của datasheet** |
| 1.5x | 750 | còn biên bao nhiêu |
| 2.0x | 1.000 | điểm gãy thật của trục hợp lệ |

dwell 60s × lặp 3. Dừng sớm nếu availability sập 2 bậc liên tiếp.

## 5. Chỉ số cần nhìn

| Chỉ số | Kỳ vọng |
|---|---|
| **FPR %** | ≈ 0 (ngưỡng 0,1%) |
| **availability %** ở bậc 1.0x | ≥ 99% |
| **p95 sạch** | đây là *baseline* cho mọi kỹ thuật khác so sánh |
| Bậc cao nhất còn ≥99% | → điền vào `measured_legit_rps` |

## 6. Pass / Fail

Băng `legit_only`: availability ≥ **99%**, FPR ≤ **0,1%**, p95 inflation ≤ **1,2x**.

Không đạt ở bậc 1.0x ⇒ **datasheet sai ở con số dễ kiểm chứng nhất**, và phải ghi điều đó
ngay trang đầu báo cáo. Mọi tỉ lệ Retention sau đó phải đọc kèm ghi chú này.

## 7. Cạm bẫy

- **Chạy kỹ thuật khác trước kỹ thuật này là vô nghĩa** — không có mẫu số thì không có
  Capacity Retention, và không biết "legit bị chặn" là do tấn công hay vốn đã bị chặn.
- DUT có cơ chế học/baseline thì cho nó chạy ấm trước (`warmup_sec` trong `targets.yaml`),
  nếu không bạn đang đo giai đoạn nó chưa học xong.
- k6 hết RAM sẽ tự giảm VU và **rate tụt** — báo cáo sẽ gắn cờ `PROBE-UNDERRUN`, ô đo
  thành vô hiệu. Kiểm tra `free -m` trước.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/00-legit-baseline/<timestamp>-scale1/report.md`
