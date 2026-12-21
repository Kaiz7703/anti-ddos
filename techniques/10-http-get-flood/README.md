# 10 — HTTP GET flood

> Bắn ồ ạt GET hợp lệ về mặt giao thức — kỹ thuật L7 chuẩn mực, và là bài test chính của mốc 50.000 rps.

| | |
|---|---|
| **Nhóm** | Application layer (L7) |
| **Trục bị tấn công** | ⭐ Trục mitigation rps — trục chính của datasheet |
| **Công cụ** | `vegeta` |
| **Máy chạy** | N1 + N4 |
| **Ưu tiên** | P0 |
| **Đơn vị ramp** | rps (bội số của mốc) |

---

## 1. Cơ chế

Mỗi request **hợp lệ hoàn toàn** về mặt giao thức: bắt tay TCP đầy đủ, header HTTP
đúng chuẩn, URL có thật. Không có gì "sai" để một bộ lọc tầng thấp bắt được.

Đó chính là điểm mạnh của kỹ thuật: **không thể phân biệt bằng luật tĩnh**. DUT buộc phải
dùng hành vi — tần suất theo IP, dấu vân tay client, thử thách JS, rate-limit — chứ không
thể chỉ nhìn gói.

Đây là **kỹ thuật quan trọng nhất trong cả bộ**, vì mốc `mitigation_rated_rps = 50.000` của
datasheet gần như chắc chắn được đo bằng chính loại traffic này. Mọi kỹ thuật khác đều bổ
sung quanh nó.

Câu hỏi trung tâm, lặp lại ở mỗi bậc:

> **Ở X × 50.000 rps tấn công, bao nhiêu trong 500 rps hợp lệ còn sống sót?**

Hai trục rating hoàn toàn độc lập, không được trộn:

| Trục | Giá trị | Vai trò ở đây |
|---|---:|---|
| `mitigation_rated_rps` | 50.000 | **tử số của ramp** — cường độ tấn công |
| `legit_rated_rps` | 500 | **mẫu số Capacity Retention** — không bao giờ scale |

## 2. Vì sao chọn `vegeta`

`vegeta` vì nó là công cụ duy nhất trong bộ **giữ đúng tốc độ đặt ra bất kể server
có trả lời hay không** (open-model). Đây là yêu cầu bắt buộc: khi DUT bắt đầu gãy, một
công cụ closed-model (`ab`, `wrk`) sẽ **tự chậm lại theo** — và bạn mất đúng phép đo cần có.

Không chọn `k6` cho vai trò tấn công: k6 mô phỏng người dùng (think-time, phiên), nặng hơn
nhiều và không đẩy nổi 50.000 rps. k6 giữ đúng vai trò của nó ở đây — **probe đo lường
500 rps hợp lệ**, chạy song song trên N2.

⚠️ `-max-workers=60000` là **bắt buộc**, không phải tinh chỉnh. vegeta bắn theo tốc độ cố
định bất kể phản hồi; khi DUT chậm, số request đang bay = `rate × timeout`. Ở 50.000 rps
× timeout 2s = **100.000 request đang bay ≈ 2,5 GB RAM**. Không chặn trần thì **N1 hết RAM
trước DUT**, và bạn đo máy của mình.

## 3. Setup riêng cho kỹ thuật này

Trên **N1 và N4** (chia đôi tải, mỗi máy một nửa):

```bash
# vegeta
VEG=12.12.0
wget -q https://github.com/tsenart/vegeta/releases/download/v$VEG/vegeta_${VEG}_linux_amd64.tar.gz
tar xzf vegeta_${VEG}_linux_amd64.tar.gz && sudo mv vegeta /usr/local/bin/

# ⭐ dai cong ephemeral + tai su dung TIME_WAIT
sudo sysctl -w net.ipv4.ip_local_port_range="1024 65535"
sudo sysctl -w net.ipv4.tcp_tw_reuse=1
sudo sysctl -w net.ipv4.tcp_fin_timeout=15
sudo sysctl -w net.core.somaxconn=65535
ulimit -n 1048576
```

### ⭐ IP alias — phần quan trọng nhất của setup này

Một IP chỉ có **64.511 cổng ephemeral**. Với `TIME_WAIT` 60s, trần là
**~1.075 kết nối mới/giây trên mỗi IP**.

```
so_alias_can  =  cps_dinh  /  1.075
```

Script `prep-attacker.sh` tạo sẵn **24 alias mỗi máy** (48 tổng):

```bash
../../common/scripts/prep-attacker.sh
ip -4 addr show | grep -c 10.99.1          # xac nhan du alias
```

Thiếu alias thì **N1 tự cạn cổng**, báo cáo gắn cờ `PORT-EXHAUSTION`, và ô đo bị vô hiệu.
Với keepalive bật thì áp lực này thấp hơn nhiều — xem `13-cps-flood` cho trường hợp ngược lại.

## 4. Kịch bản test

Tải chia đôi N1 / N4. Mốc mặc định 50.000 rps:

| Bậc | rps tổng | mỗi máy | Băng thông | % link 1G |
|---:|---:|---:|---:|---:|
| 0.10x | 5.000 | 2.500 | 48 Mbps | 5% |
| 0.25x | 12.500 | 6.250 | 120 Mbps | 12% |
| 0.50x | 25.000 | 12.500 | 240 Mbps | 24% |
| 0.75x | 37.500 | 18.750 | 360 Mbps | 36% |
| **1.00x** | **50.000** | 25.000 | **480 Mbps** | **48%** |
| 1.25x | 62.500 | 31.250 | 600 Mbps | **60% — trần lab** |

dwell 60s × lặp 3. Dừng sớm nếu availability < 50% ở 2 bậc liên tiếp.

> ⚠️ **Băng `ge_2x` (≥100.000 rps) KHÔNG đo được trên link 1G** — nó cần 1,18 Gbps.
> Giới hạn này phải ghi vào báo cáo, không được lặng lẽ bỏ qua.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **Capacity Retention** = legit phục vụ ÷ 500 | **Chỉ số đầu báo cáo** |
| **availability của legit** | |
| **p95 inflation** so với baseline `00` | Chậm đi bao nhiêu lần |
| **drop_ratio** = 1 − (origin nhận ÷ đã gửi) | DUT lọc được bao nhiêu % tấn công |
| **TTM / TTR** | |
| **fail-mode** | graceful-throttle / fail-open / fail-close / crash / flap |

`drop_ratio` chỉ dùng được ở nhóm L7 (origin đếm được HTTP request). Đây là lợi thế lớn
của nhóm này so với nhóm pps.

## 6. Pass / Fail

| Băng | Điều kiện | Tiêu chí |
|---|---|---|
| `le_1x` | ≤ 50.000 rps | availability ≥ **99%**, p95 inflation ≤ **1,5x** |
| `x1_to_2x` | 50.000–100.000 | availability ≥ **95%** |
| `ge_2x` | ≥ 100.000 | **không đo được trên 1G** |

Mốc quyết định là **bậc 1.00x**. Không đạt ở đó ⇒ không đạt `mitigation_rated_rps` công bố.

## 7. Cạm bẫy

- ⭐ **Trộn hai trục rating là lỗi đọc số nghiêm trọng nhất có thể mắc với lớp sản phẩm
  này.** "50.000" là trục tấn công; "500" là trục hợp lệ. Mẫu số của Retention **luôn là
  500**, kể cả khi `--rated` đổi mốc tấn công.
- **Thiếu `-max-workers`** ⇒ N1 OOM trước DUT. Đã đặt sẵn 60.000, đừng bỏ.
- **Thiếu IP alias** ⇒ cạn cổng, ô đo vô hiệu. Chạy `prep-attacker.sh`.
- **Chưa chạy `00-legit-baseline`** ⇒ không có mẫu số đo thật và không có p95 baseline.
  Retention sẽ tính theo datasheet (500) và báo cáo tự ghi "CHƯA đo".
- **Bậc 1.25x đã là 60% link.** Nếu lúc đó có kỹ thuật khác chạy song song, cả hai cùng sai.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/10-http-get-flood/<timestamp>-scale1/report.md`
