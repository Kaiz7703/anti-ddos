# 20 — Low-rate creep (bò dưới ngưỡng)

> Tấn công ở 90% ngưỡng kích hoạt, kéo dài 10 phút — không bao giờ chạm trigger, nhưng vẫn bào mòn tài nguyên.

| | |
|---|---|
| **Nhóm** | Composite / evasion |
| **Trục bị tấn công** | Khoảng trống giữa ngưỡng kích hoạt và điểm gãy thật |
| **Công cụ** | `vegeta` |
| **Máy chạy** | N1 + N4 |
| **Ưu tiên** | P2 — ⚠️ chạy 10 phút |
| **Đơn vị ramp** | rps (bội số của mốc) |

---

## 1. Cơ chế

Đối cực của mọi kỹ thuật khác. Thay vì đẩy mạnh nhất có thể, kỹ thuật này **cố ý
giữ dưới ngưỡng** và chờ.

Tấn công ở **0.9x = 45.000 rps** — ngay dưới mốc 50.000 — và duy trì **10 phút liên tục**.

Logic khai thác:

```
Nguong kich hoat mitigation  :  ~50.000 rps  (theo datasheet)
Tan cong giu o               :   45.000 rps  (90%)
=> mitigation KHONG BAO GIO BAT
=> DUT xu ly 45.000 rps "hop le" bang tai nguyen thuc
```

⭐ **Ba thứ chỉ xuất hiện khi chạy dài, và mọi test 60 giây đều bỏ sót:**

| Hiện tượng | Vì sao test 60s không thấy |
|---|---|
| **Rò rỉ bộ nhớ** | 60s chưa đủ tích luỹ |
| **Bảng trạng thái đầy dần** | conntrack/session table bò lên từ từ |
| **Suy giảm dần** | p95 tăng chậm, 60s nhìn vẫn bình thường |

Đây là kỹ thuật **gần nhất với tấn công có chủ đích của kẻ hiểu sản phẩm**: không cần
volume lớn, không gây cảnh báo, chỉ cần kiên nhẫn.

Câu hỏi nó trả lời:

> **Giữa ngưỡng kích hoạt mitigation và điểm gãy thật của DUT có khoảng trống không?**

Có khoảng trống ⇒ kẻ tấn công sống trong đó, vô hình với mọi cảnh báo.

## 2. Vì sao chọn `vegeta`

`vegeta` với `rate_multiple: 0.9` và `dwell_sec: 600`.

**`0.9x` là tham số quan trọng nhất và nó phụ thuộc DUT của bạn.** Nếu ngưỡng kích hoạt
thật không phải 50.000 rps (phát hiện được từ TTM của `10-http-get-flood`), hãy chỉnh lại:

```bash
RAMP=0.9 ./run.sh                # 45.000 rps
RATED=30000 RAMP=0.9 ./run.sh    # 27.000 rps, neu nguong that la 30k
```

Băng thông: 45.000 rps × 2.124 B × 8 = **765 Mbps = 76% link**. Sát trần — cân nhắc giảm
`body_bytes` xuống 512 nếu muốn biên an toàn hơn.

## 3. Setup riêng cho kỹ thuật này

Giống `10-http-get-flood`:

```bash
../../common/scripts/prep-attacker.sh
```

### ⭐ Riêng kỹ thuật này: chuẩn bị cho một lần chạy DÀI

**1. Ghi chỉ số nền trước khi bắt đầu** — không có số liệu đầu thì không phát hiện được
rò rỉ:

```bash
# tren N3 va DUT (neu truy cap duoc)
free -m > /tmp/mem-before.txt
cat /proc/sys/net/netfilter/nf_conntrack_count >> /tmp/mem-before.txt
curl -s http://<ORIGIN>:8080/stats > /tmp/stats-before.json
```

**2. Prometheus phải giữ đủ dữ liệu 10 phút** — scrape 15s là phù hợp ở đây (ngược với
`19-pulse-wave`):

```bash
curl -s localhost:9090/api/v1/status/runtimeinfo | grep -i retention
```

**3. N1/N4 phải chạy ổn định 10 phút** — `-max-workers` càng quan trọng hơn ở đây vì rò rỉ
phía generator cũng tích luỹ:

```bash
# theo doi trong luc chay, tren N1
watch -n30 'ps -o rss= -C vegeta | awk "{s+=\$1} END {print s/1024\" MB\"}"'
```

**4. Dọn trạng thái trước khi chạy:**

```bash
curl -s http://<ORIGIN>:8080/reset
```

## 4. Kịch bản test

| Tham số | Giá trị |
|---|---|
| Cường độ | **0.9x = 45.000 rps** (90% ngưỡng) |
| dwell | **600s = 10 phút** |
| Lặp | 1 (không lặp 3 — quá dài) |
| Băng thông | 765 Mbps = **76% link** |

**Mặc định tắt** (`enabled: false`) vì thời gian chạy. Bật bằng cách sửa `scenario.yaml`.

⏱️ Một lần chạy = **10 phút**. Đây là kỹ thuật dài nhất trong cả bộ test. Chạy nó **cuối
cùng**, sau khi mọi kỹ thuật khác đã xong.

## 5. Chỉ số cần nhìn

| Chỉ số | Cách đọc |
|---|---|
| ⭐ **Bộ nhớ DUT/origin theo thời gian** | Tăng tuyến tính ⇒ **rò rỉ** |
| ⭐ **p95 phút 1 so với phút 10** | Tăng dần ⇒ **suy giảm tích luỹ** |
| ⭐ **TTM** | Nếu mitigation **không bao giờ bật** ⇒ đúng như thiết kế kỹ thuật |
| `conntrack_count` theo thời gian | Bò lên không xả ⇒ bảng đầy dần |
| availability theo thời gian | Tụt dần ⇒ bào mòn |

⭐ **Bảng đọc kết quả:**

| Quan sát | Kết luận |
|---|---|
| Mọi chỉ số phẳng suốt 10 phút | ✅ không có khoảng trống khai thác được |
| p95 tăng dần, availability tụt dần | ❌ **suy giảm tích luỹ** — test ngắn không thấy |
| RAM tăng tuyến tính | ❌ **rò rỉ bộ nhớ** — nghiêm trọng, báo cáo riêng |
| Mitigation bật giữa chừng | ⚠️ ngưỡng thật **thấp hơn** 45.000 rps — chỉnh lại và chạy lại |

**So sánh bắt buộc:** p95 ở đây so với p95 của `11-http-post-flood` ở bậc 0.75x (37.500 rps,
chỉ 60 giây). Nếu kỹ thuật này tệ hơn đáng kể dù cường độ tương đương, thủ phạm là **thời
lượng**, không phải cường độ.

## 6. Pass / Fail

Băng xếp theo bậc 45.000 rps → `le_1x`: availability ≥ **99%**, p95 inflation ≤ **1,5x**.

Tiêu chí tự động **không đủ** cho kỹ thuật này. Phải đọc thêm bằng mắt:

- Đường bộ nhớ có **phẳng** suốt 10 phút không?
- p95 phút 10 có gần p95 phút 1 không?

Pass tiêu chí tự động mà đường bộ nhớ đi lên ⇒ vẫn phải báo cáo là **có vấn đề**.

## 7. Cạm bẫy

- ⭐ **Đọc giá trị trung bình sẽ che mất toàn bộ phát hiện.** Suy giảm tích luỹ chỉ nhìn
  thấy ở **xu hướng theo thời gian**. Trung bình 10 phút trông hoàn toàn bình thường.
- **Không ghi chỉ số nền trước khi chạy** ⇒ không có gì để so ⇒ không phát hiện được rò rỉ.
  Chạy phần Setup bước 1.
- **Rò rỉ có thể nằm ở generator, không ở DUT.** Theo dõi RSS của vegeta trên N1 song song.
- **0.9x chỉ đúng nếu ngưỡng thật là 50.000 rps.** Nếu `10-http-get-flood` cho thấy
  mitigation bật sớm hơn, chỉnh `RAMP` xuống cho phù hợp — nếu không bạn đang chạy một
  POST flood thường kéo dài 10 phút, không phải creep.
- 76% link là **sát trần**. Không chạy song song với bất cứ thứ gì.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/20-low-rate-creep/<timestamp>-scale1/report.md`
