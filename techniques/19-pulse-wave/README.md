# 19 — Pulse wave (tấn công theo nhịp)

> Bật 10 giây, tắt 10 giây, lặp lại — ép DUT bật/tắt mitigation liên tục để lộ flapping và TTM lần hai.

| | |
|---|---|
| **Nhóm** | Composite / evasion |
| **Trục bị tấn công** | Thời gian phản ứng của cơ chế mitigation |
| **Công cụ** | `vegeta` |
| **Máy chạy** | N1 + N4 |
| **Ưu tiên** | P1 |
| **Đơn vị ramp** | rps (bội số của mốc) |

---

## 1. Cơ chế

Mọi kỹ thuật khác đều tấn công **liên tục** trong 60 giây. Kỹ thuật này cố tình
**ngắt quãng**:

```
BAT 10s ──┐        ┌── BAT 10s ──┐        ┌── BAT 10s ──┐
          └─ TAT 10s ┘           └─ TAT 10s ┘           └─
```

Nó khai thác một điểm yếu mà tấn công liên tục **không bao giờ chạm tới**: hầu hết cơ chế
mitigation đều có **độ trễ hai chiều**.

| Giai đoạn | Thời gian điển hình | Kẻ tấn công khai thác gì |
|---|---|---|
| Phát hiện → bật phòng thủ (**TTM**) | 5–30s | **cửa sổ 10s nằm gọn trong đây** |
| Hết tấn công → tắt phòng thủ | 30–300s | phòng thủ còn bật khi không cần |

Với nhịp 10s, tấn công **kết thúc trước khi DUT kịp phản ứng**. Rồi lại bắt đầu. DUT
không bao giờ ổn định.

⭐ **Ba hiện tượng chỉ kỹ thuật này phát hiện được:**

1. **TTM lần hai khác TTM lần đầu.** Nhiều DUT phản ứng nhanh ở đợt đầu nhưng chậm dần —
   hoặc ngược lại, giữ phòng thủ bật nên đợt sau nhanh hơn.
2. **Flapping.** DUT bật/tắt mitigation liên tục, và chính việc chuyển trạng thái đó gây
   gián đoạn cho người dùng thật — kể cả trong khoảng "tắt".
3. **Phòng thủ dính lại.** Mitigation không tắt sau khi tấn công dừng, và người dùng thật
   tiếp tục bị chặn khi **không còn tấn công nào**. Đây là false-positive tệ nhất.

Pulse wave là hình thái tấn công phổ biến trong thực tế từ khoảng 2017, chính vì nó hiệu
quả trước các hệ thống dựa vào ngưỡng.

## 2. Vì sao chọn `vegeta`

`vegeta` với `pattern: {on_sec: 10, off_sec: 10, cycles: 3}`. Runner bật/tắt tiến
trình tấn công theo nhịp trong khi legit probe **chạy liên tục suốt cả chu kỳ** — đó là
điều kiện bắt buộc để thấy được giai đoạn "tắt".

**`rate_multiple: 1.25`, không phải 2.0.** Ở 2.0x = 100.000 rps, băng thông là **1,18 Gbps**
— vượt link 1G. Mà mục đích của kỹ thuật này **không cần biên độ lớn**: chỉ cần **vượt
ngưỡng kích hoạt** của DUT để ép nó bật mitigation. 1.25x = 62.500 rps (74% link) thừa sức
làm điều đó.

## 3. Setup riêng cho kỹ thuật này

Giống `10-http-get-flood`:

```bash
../../common/scripts/prep-attacker.sh
```

### ⭐ Riêng kỹ thuật này: độ phân giải đo lường phải đủ mịn

Nhịp 10 giây nghĩa là **mọi thứ quan trọng xảy ra trong vòng 10 giây**. Scrape interval 15s
mặc định sẽ **bỏ sót hoàn toàn** chu kỳ bật/tắt.

Trên **N2**, giảm scrape interval trước khi chạy:

```bash
# common/origin/prometheus.yml
global:
  scrape_interval: 2s          # mac dinh 15s -> KHONG du min cho nhip 10s
  evaluation_interval: 2s
```

```bash
docker compose --profile monitor restart prometheus
curl -s localhost:9090/api/v1/status/config | grep scrape_interval
```

Nhớ đổi lại 15s sau khi chạy xong, nếu không các kỹ thuật dài sẽ sinh quá nhiều dữ liệu.

### Blackbox probe phải ở phía client

Nếu blackbox chạy trên N3 (sau DUT), bạn **không đo được TTM/TTR** — và kỹ thuật này
hoàn toàn dựa vào hai chỉ số đó.

```bash
docker compose --profile monitor ps      # phai chay tren N2, KHONG phai N3
```

## 4. Kịch bản test

| Tham số | Giá trị |
|---|---|
| Cường độ | 1.25x = **62.500 rps** (74% link) |
| Nhịp | **10s bật / 10s tắt** |
| Số chu kỳ | **3** |
| Tổng thời gian | 60s |

Lặp 3 = 3 ô. Legit 500 rps chạy **liên tục suốt 60 giây**, xuyên qua cả giai đoạn bật và tắt.

Muốn nhịp khác, sửa `pattern` trong `scenario.yaml`:
- `on_sec: 5, off_sec: 5` — khắc nghiệt hơn, nhiều DUT không kịp phản ứng gì
- `on_sec: 30, off_sec: 30` — gần với tấn công liên tục hơn

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **TTM của từng đợt** (đợt 1, 2, 3) | Có khác nhau không — phát hiện chính |
| ⭐ **availability trong giai đoạn TẮT** | Còn thấp ⇒ **phòng thủ dính lại** |
| ⭐ **fail-mode = `flap`** | Bằng chứng trực tiếp của hiện tượng |
| **TTR sau đợt cuối** | Phòng thủ có tắt hẳn không |
| p95 theo thời gian | Nhìn đồ thị, không nhìn số tổng |

⭐ **Bảng đọc kết quả:**

| Quan sát | Kết luận |
|---|---|
| TTM ổn định, giai đoạn tắt phục hồi hoàn toàn | ✅ mitigation phản ứng đúng |
| TTM tăng dần qua từng đợt | ⚠️ DUT **chậm dần** — tấn công kéo dài sẽ tệ hơn |
| Giai đoạn tắt vẫn mất legit | ❌ **phòng thủ dính lại** — false-positive khi không có tấn công |
| fail-mode = `flap` | ❌ trạng thái không ổn định |

## 6. Pass / Fail

Băng xếp theo bậc 62.500 rps → `x1_to_2x`: availability ≥ **95%**.

Nhưng tiêu chí quan trọng hơn ở kỹ thuật này là **định tính**:

- fail-mode **không được** là `flap`
- availability trong giai đoạn **tắt** phải trở lại gần 100%

Hai điều đó không nằm trong ngưỡng tự động — phải đọc bằng mắt từ đồ thị trong báo cáo.

## 7. Cạm bẫy

- ⭐ **Scrape interval 15s làm kỹ thuật này vô nghĩa hoàn toàn.** Với nhịp 10s, bạn sẽ
  lấy mẫu ngẫu nhiên 1–2 điểm mỗi chu kỳ và không thấy gì. Đổi xuống 2s trước khi chạy —
  đây là bước setup bắt buộc, không phải tuỳ chọn.
- **Blackbox ở sai phía DUT** ⇒ TTM/TTR vô nghĩa ⇒ mất toàn bộ giá trị.
- **Đừng chỉ đọc availability tổng.** Trung bình của "100% khi tắt, 60% khi bật" là 80% —
  con số đó không nói lên điều gì. Phải nhìn theo thời gian.
- `rate_multiple: 2.0` sẽ vượt link 1G. Giữ ở 1.25x trừ khi lab có đường truyền lớn hơn.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/19-pulse-wave/<timestamp>-scale1/report.md`
