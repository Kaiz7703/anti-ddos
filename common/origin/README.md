# Origin — backend dùng chung cho cả 21 kỹ thuật

Dựng **một lần**, dùng cho mọi kỹ thuật. Không kỹ thuật nào cần origin riêng.

| | |
|---|---|
| **Máy** | N3 (4C/4G) — phía **sau** DUT, segment `10.99.2.0/24` |
| **Cổng** | 8080 |
| **Thành phần** | `origin.go` (Go, zero dependency) + `node_exporter` |
| **Đi kèm** | `blackbox` + `prometheus` chạy trên **N2**, không phải N3 |

---

## 1. Vai trò — vì sao không dùng nginx/httpbin cho xong

Origin trong bài test này không phải "một web server để có cái mà bắn". Nó là
**nguồn dữ liệu thứ 6**: bộ đếm `arrived`.

```
drop-ratio = 1 − arrived_origin / sent_generator
```

Không có bộ đếm này thì khi availability tụt bạn **không biết DUT đã chặn
(tốt) hay DUT đã sập và cho lọt hết (tệ)** — hai thứ cho ra cùng một đồ thị
nhìn từ phía client.

Hệ quả kéo theo, và đây là ràng buộc cứng của cả dự án:

> **Origin phải sống lâu hơn DUT.**
> Nếu origin gục trước, mọi ô đo sau đó đo chính origin chứ không đo DUT, và
> bạn không phân biệt được *DUT fail-open* với *origin chết*.

Vì vậy origin được viết để chi phí mỗi request gần bằng 0: payload cấp sẵn
trong RAM, không log, không template, không I/O đĩa.

## 2. Vì sao tách làm hai profile, hai máy

```
          ┌─────────┐        ┌─────────┐        ┌──────────────┐
 N1/N4/N5 │ attacker│───────▶│   DUT   │───────▶│  N3  origin  │
          └─────────┘        └─────────┘        │  :8080       │
                                  ▲             │  :9100       │
          ┌─────────┐             │             └──────────────┘
          │   N2    │─────────────┘  blackbox_dut        ▲
          │ monitor │─────────────────────────────────────┘
          └─────────┘  blackbox_bypass (KHÔNG qua DUT)
```

| Profile | Chạy ở | Gồm | Lý do |
|---|---|---|---|
| `origin` | **N3** | `origin` + `node_exporter` | nằm sau DUT, là đích thật |
| `monitor` | **N2** | `blackbox` + `prometheus` | phải nằm **trước** DUT |

⭐ **Blackbox bắt buộc ở N2.** Chuỗi `probe_success` của nó là thứ sinh ra TTM
(DUT mất bao lâu để nhận ra tấn công) và TTR (bao lâu để hồi phục). Probe phát
từ N3 **không đi qua đường mà traffic tấn công đi** — nó sẽ luôn xanh kể cả khi
DUT đã sập hoàn toàn, và TTM/TTR trở thành con số vô nghĩa.

Prometheus đi cùng blackbox vì scrape 1s qua DUT thì chính việc scrape cũng bị
tấn công ảnh hưởng.

Hai job probe cho ra **quy kết đúng hop**:

| | `blackbox_dut` | `blackbox_bypass` | Kết luận |
|---|---|---|---|
| | ✅ | ✅ | bình thường |
| | ❌ | ✅ | **DUT là điểm gãy** ← cái ta muốn đo |
| | ❌ | ❌ | origin gãy → ô đo **vô hiệu**, xem mục 7 |

> Lab chỉ có 3 máy, buộc phải gộp? `docker compose --profile origin --profile monitor up -d`
> — chấp nhận được, nhưng TTM/TTR đo từ sai phía và **phải ghi rõ trong báo cáo**.

## 3. Setup

### Bước 1 — Khai IP (làm một lần cho cả dự án)

```bash
vi ../lab.env                                 # ORIGIN_IP, DUT_IP, ...
python3 ../scripts/02-set-lab.py --dry-run    # xem truoc
python3 ../scripts/02-set-lab.py              # ap vao prometheus.yml + moi scenario
```

### Bước 2 — Tinh chỉnh kernel N3 ⭐ ĐỪNG BỎ QUA

```bash
# tren N3
sudo bash ../scripts/prep-backend.sh
```

Đây là bước hay bị bỏ nhất và cũng là bước làm hỏng kết quả im lặng nhất.
Mặc định của kernel:

| sysctl | Mặc định | Đặt thành | Bỏ qua thì sao |
|---|---:|---:|---|
| `net.core.somaxconn` | 4096 | 65535 | accept queue đầy → origin drop SYN, trông như DUT chặn |
| `nf_conntrack_max` | 262.144 | 2.000.000 | 15k CPS × 60s TIME_WAIT = 900k entry → **đầy trong vài giây** |
| `tcp_max_syn_backlog` | 1024 | 65535 | kỹ thuật 01 đo trúng backlog của origin thay vì của DUT |
| `nofile` | 1024 | 1.048.576 | 15/16/17 (slow-*) chết ở ~1k socket |

Conntrack ở 2 triệu entry tốn ~600 MB RAM trên 4 GB của N3 — đã tính, vẫn vừa.

### Bước 3 — Dựng origin (N3)

```bash
# tren N3
docker compose --profile origin up -d --build
curl -s localhost:8080/health            # ok
curl -s localhost:8080/stats             # JSON counters
curl -s localhost:9100/metrics | head    # node_exporter
```

### Bước 4 — Dựng hệ đo (N2)

```bash
# tren N2 — PHIA TRUOC DUT
docker compose --profile monitor up -d
curl -s localhost:9090/-/ready
```

### Bước 5 — Xác minh đường đi, trước khi bắn bất cứ thứ gì

```bash
# tu N2: qua DUT
curl -s http://$DUT_IP/health            # ok   <- neu fail, DUT chua cau hinh dung
# tu N2: bypass, thang origin
curl -s http://$ORIGIN_IP:8080/health    # ok

# ca hai job probe deu phai UP
curl -s 'localhost:9090/api/v1/query?query=probe_success' | python3 -m json.tool
```

Hai job đều phải trả `1`. Nếu `blackbox_bypass` đã đỏ từ lúc chưa tấn công thì
mọi ô đo sau đó đều vô nghĩa — sửa trước.

## 4. Endpoint

| Endpoint | Trả về | Kỹ thuật dùng |
|---|---|---|
| `GET /health` | `200 "ok"` | legit probe + blackbox — nhẹ nhất, mọi kỹ thuật |
| `GET /static?size=N` | payload N byte (mặc định 512) | 10, 13, 18, 19, 20 |
| `GET /cache?rnd=<rand>` | như `/static` | **12** — query khác nhau mỗi lần, xuyên cache DUT |
| `POST /api/post` | đọc **hết** body rồi `200` | 11, 16, 18 |
| `GET /slow?ms=N` | trả chậm N ms | ép queue/timeout |
| `GET /stats` | JSON counters | orchestrator tính drop-ratio |
| `GET /metrics` | Prometheus text | TTM/TTR + arrived rate |
| `POST /reset` | zero counters | orchestrator gọi **trước mỗi ô đo** |

`/api/post` **đọc hết body** là chủ ý: nếu trả 200 mà bỏ body dở, client nhận
RST và số đo POST sai hoàn toàn.

`/reset` do orchestrator tự gọi giữa các ô đo — không cần gọi tay.

## 5. Tham số

```yaml
command: ["-addr", ":8080", "-payload", "512"]
```

| Cờ | Mặc định | Ghi chú |
|---|---|---|
| `-addr` | `:8080` | |
| `-payload` | 512 | kích thước response mặc định |
| `-max-payload` | 1 MB | trần cho `?size=` |
| `-read-timeout` | **0** | ⭐ xem dưới |

### ⭐ `ReadHeaderTimeout: 0` và `ReadTimeout: 0` là CỐ Ý

Đây là điểm dễ bị "sửa cho đúng chuẩn" nhất trong cả dự án, và sửa là hỏng.

Go mặc định không đặt hai timeout này, và mọi hướng dẫn production đều bảo bạn
phải đặt. Ở đây thì **không**: nếu origin tự chặn Slowloris, thì kỹ thuật 15/16/17
sẽ luôn "pass" — nhưng pass đó là của origin, không phải của DUT. Bạn sẽ ký nghiệm
thu cho một sản phẩm chưa từng được kiểm tra.

Để `0` nghĩa là: **DUT là thứ duy nhất có thể chặn low-and-slow**. Nếu nó không
chặn, bạn thấy origin cạn socket — và đó chính là kết quả cần báo cáo.

Origin này chỉ chạy trong lab cô lập nên để `0` không có rủi ro gì.

## 6. Kiểm tra trong lúc chạy

```bash
# tren N3 — chay song song voi moi o do
watch -n1 'curl -s localhost:8080/stats | python3 -m json.tool | head -20'
watch -n1 'cat /proc/sys/net/netfilter/nf_conntrack_count'
```

| Nhìn gì | Ngưỡng báo động |
|---|---|
| `peak_concurrent` | tăng không dừng ⇒ origin sắp cạn fd |
| `conntrack_count` | > 80% `nf_conntrack_max` ⇒ cờ `CONNTRACK-NEAR-MAX`, ô đo vô hiệu |
| CPU N3 (`node_exporter`) | > 80% ⇒ cờ `RIG-SATURATED`, origin đang là nút thắt |

## 7. Cạm bẫy

**Origin gãy trước DUT** — ô đo đó **không dùng được**, không phải "DUT tốt".
Dấu hiệu: `blackbox_bypass` đỏ, hoặc CPU N3 cắm trần. Xử lý: hạ bậc ramp, hoặc
nếu lặp lại thì N3 không đủ sức cho mức đó và phải ghi giới hạn này vào báo cáo.

**Quên `prep-backend.sh`** — triệu chứng rất giống "DUT chặn tốt": availability
tụt ở mức thấp bất thường, drop-ratio cao. Thực ra là accept queue của origin đầy.
Kiểm tra nhanh: `ss -ltn` xem cột `Send-Q`, và `nstat -az TcpExtListenDrops`.

**Dựng monitor trên N3 cho tiện** — TTM/TTR sẽ luôn đẹp, kể cả khi DUT sập.
Đây là cách hỏng nguy hiểm nhất vì báo cáo trông hoàn toàn bình thường.

**`network_mode: host` bị đổi thành bridge** — NAT của Docker làm méo toàn bộ số
đo pps và conntrack, và chính nó trở thành nút thắt trước cả origin.

**Dùng `nginx-origin.conf` khi có POST** — nginx `return` **không đọc body**, số
đo POST sẽ sai. File đó chỉ dùng khi test **thuần GET** và cần trần cao nhất;
đổi lại mất `arrived` theo từng endpoint (`stub_status` chỉ cho tổng).

## 8. Dừng / dọn

```bash
# N3
docker compose --profile origin stop          # giu du lieu
docker compose --profile origin down          # xoa container

# N2 — `down -v` xoa luon toan bo lich su Prometheus 30 ngay
docker compose --profile monitor down         # giu prom-data
```

⚠️ `down -v` trên N2 xoá volume `prom-data` — mất hết chuỗi đo của các lần chạy
trước, tức là mất luôn khả năng so sánh trước/sau khi vendor tune. Chỉ dùng khi
thực sự muốn bắt đầu lại từ đầu.

## 9. File trong folder này

| File | Vai trò |
|---|---|
| `origin.go` | backend, bộ đếm `arrived` |
| `Dockerfile` | build Go trong container — N3 không cần cài Go |
| `docker-compose.yml` | 2 profile: `origin` (N3) / `monitor` (N2) |
| `prometheus.yml` | scrape 1s + 2 job probe (qua DUT / bypass) |
| `blackbox.yml` | module `http_health`, `http_any_status`, `tcp_connect` |
| `nginx-origin.conf` | **tuỳ chọn**, thay origin.go khi test thuần GET |
