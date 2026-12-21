# Bộ test anti-DDoS — mỗi kỹ thuật một folder

> ## ⚠️ ĐỌC TRƯỚC KHI DÙNG
>
> Đây là **bộ công cụ sinh tải tấn công DDoS**, dành riêng cho việc **kiểm thử sản phẩm
> anti-DDoS của chính bạn trong phòng lab cô lập**.
>
> - Chỉ chạy trong **lab cô lập hoàn toàn, không có đường ra internet**.
> - Chỉ nhắm vào hệ thống bạn **sở hữu** hoặc có **uỷ quyền bằng văn bản**.
> - Mặc định là **DRY-RUN**. Chế độ bắn thật chỉ mở khi `common/targets.yaml` có **cả hai**
>   `authorized: true` và `isolated_confirmed: true` — đây là rào cản cố ý.
> - **Kỹ thuật 09 (reflection/amplification)** mặc định **TẮT**. Chạy nó với một reflector
>   công cộng là **tấn công một bên thứ ba vô can** — bất hợp pháp ở hầu hết các nước.
> - Không dùng dịch vụ booter/stresser. Không nhắm vào hạ tầng của người khác.
>
> Dùng sai công cụ này là hành vi phạm pháp. Trách nhiệm thuộc về người chạy nó.
> Chi tiết: mục [An toàn](#️-an-toàn).

21 kỹ thuật tấn công, mỗi kỹ thuật tự chứa **hướng dẫn setup riêng** và **kịch bản test
riêng**. Origin, hệ đo lường và orchestrator dùng chung ở `common/`.

```bash
cd techniques/10-http-get-flood
cat README.md          # ky thuat nay lam gi, setup the nao, doc ket qua ra sao
./run.sh               # DRY-RUN: in ra moi lenh se chay, khong ban gi
LIVE=1 ./run.sh        # ban that
```

---

## ⭐ Hai trục rating độc lập — đọc trước mọi thứ khác

Sản phẩm công bố **hai con số đo hai thứ khác nhau**. Trộn chúng là lỗi đọc số nghiêm
trọng nhất có thể mắc với lớp sản phẩm này.

| Trục | Giá trị | Là gì | Vai trò trong bài test |
|---|---:|---|---|
| `mitigation_rated_rps` | **50.000** | traffic **tấn công** hấp thụ/drop được | **trục RAMP** — cường độ tấn công |
| `legit_rated_rps` | **500** | traffic **hợp lệ** proxy về origin | **MẪU SỐ** của Capacity Retention |

Tỉ lệ 100:1 là hợp lý: **drop một gói rất rẻ**, còn **forward + inspect một request thì đắt**.

Câu hỏi trung tâm của cả bộ test, lặp lại ở mọi kỹ thuật:

> **Ở X × 50.000 rps tấn công, bao nhiêu trong 500 rps hợp lệ còn sống sót?**

```
Capacity Retention  =  legit_rps_phuc_vu_duoc_khi_bi_tan_cong  /  500
```

`RATED` / `--scale` chỉ co giãn **trục tấn công**. Mẫu số **luôn là 500**.

---

## Cấu trúc

```
ddos-techniques/
├── README.md                    ← bạn đang đọc
├── common/                      ← DÙNG CHUNG cho mọi kỹ thuật
│   ├── lab.env                  ← ⭐ khai báo IP/cấu hình lab Ở ĐÂY, một chỗ duy nhất
│   ├── targets.yaml             ← DUT, rating, trần an toàn
│   ├── scenario-defaults.yaml   ← ramp/legit/pass_bands mặc định cho mọi kỹ thuật
│   ├── origin/                  ← README.md + origin.go + compose + prometheus
│   ├── legit/fleet.js           ← probe k6 (traffic giống người thật)
│   ├── orchestrator/            ← nhân chạy test + chấm điểm + sinh báo cáo
│   ├── scripts/                 ← prep, preflight, đo trần, áp lab.env
│   ├── run-technique.sh         ← chạy 1 kỹ thuật
│   └── run-all.sh               ← chạy nhiều kỹ thuật liên tiếp
├── techniques/
│   └── NN-ten-ky-thuat/
│       ├── README.md            ← cơ chế · chọn công cụ · SETUP RIÊNG · kịch bản ·
│       │                          chỉ số · pass/fail · cạm bẫy
│       ├── scenario.yaml        ← KỊCH BẢN riêng (ghi đè defaults)
│       └── run.sh
└── results/<ky-thuat>/<timestamp>/report.md
```

Mỗi `scenario.yaml` chỉ khai phần **riêng** của kỹ thuật; phần chung lấy từ
`scenario-defaults.yaml`. Sửa defaults = đổi cho tất cả; sửa trong folder = chỉ đổi một.

---

## Lab

```
        10.99.1.0/24  (truoc DUT)                      10.99.2.0/24  (sau DUT)
  ┌──────────────┐
  │ N1  8C/8G    │ vegeta #1 ──┐
  ├──────────────┤             │     ┌─────────┐        ┌──────────────────┐
  │ N4  8C/8G    │ vegeta #2 ──┼────>│   DUT   │───────>│ N3  4C/4G        │
  ├──────────────┤             │     │ anti-   │        │ origin.go        │
  │ N5  4C/4G    │ hping3 /    │     │  DDoS   │        │ node_exporter    │
  │              │ slowhttptest├────>│         │        └──────────────────┘
  ├──────────────┤             │     └─────────┘                 ▲
  │ N2  4C/4G    │ k6 probe ───┘          │                      │ bypass
  │ controller   │ prometheus ────────────┘                      │ (khong qua DUT)
  │              │ blackbox ──────────────────────────────────────┘
  └──────────────┘
                     link 1 Gbps
```

| Node | Cấu hình | Vai trò | Vì sao tách riêng |
|---|---|---|---|
| **N1** | 8C / 8G | vegeta #1 | chia đôi tải L7 |
| **N4** | 8C / 8G | vegeta #2 | chia đôi tải L7 |
| **N5** | 4C / 4G | hping3 **hoặc** slowhttptest | `--flood` lấp tx ring của NIC, chạy chung sẽ **làm chậm vegeta** và bạn đo nhầm máy mình |
| **N2** | 4C / 4G | controller + k6 + Prometheus + blackbox | probe **phải** ở phía trước DUT, nếu không TTM/TTR vô nghĩa |
| **N3** | 4C / 4G | origin + node_exporter | phía sau DUT |

> ⭐ **Đa dạng IP đến từ `ip addr add` và `--rand-source`, không đến từ số máy.**
> `prep-attacker.sh` tạo 24 alias mỗi máy (48 tổng). Mỗi máy chạy một công cụ là để
> **giữ được quy kết nguyên nhân**, không phải để tiết kiệm.

### Trần của lab 1 Gbps

| | Trần | Ghi chú |
|---|---:|---|
| GET flood | ~62.500 rps (1.25x) | 60% link |
| POST flood (body 1 KB) | ~37.500 rps (0.75x) | 64% link |
| UDP gói nhỏ | ~50.000 pps | trần **hping3**, không phải trần link (link cho 1,95 Mpps) |
| Socket low-and-slow | ≥ 50.000 | gần như không tốn gì |

⚠️ **Băng `ge_2x` (≥ 100.000 rps) KHÔNG đo được trên 1G** — cần 1,18 Gbps. Nó chỉ đo được
qua trục **socket** (15–17) và **pps** (01–08). Giới hạn này phải ghi vào báo cáo.

---

## Bắt đầu

### 1. Khai báo lab — một chỗ duy nhất

```bash
vi common/lab.env                      # dien IP that + cau hinh may
python3 common/scripts/02-set-lab.py --dry-run     # xem se doi gi
python3 common/scripts/02-set-lab.py               # ap vao MOI file config
```

### 2. Dựng origin (N3)

Hướng dẫn đầy đủ: **[`common/origin/README.md`](common/origin/)** — dựng một lần,
dùng chung cho cả 21 kỹ thuật.

```bash
# tren N3
sudo bash common/scripts/prep-backend.sh     # ⭐ sysctl + conntrack + ulimit, DUNG BO QUA
cd common/origin
docker compose --profile origin up -d --build
curl -s localhost:8080/health                # phai tra ve: ok
```

Bỏ `prep-backend.sh` thì accept queue của origin đầy ở mức thấp, và triệu chứng
**giống hệt "DUT chặn tốt"** — bạn sẽ chấm điểm cho nhầm máy.

### 3. Dựng hệ đo lường (N2)

```bash
# tren N2 — PHAI o phia TRUOC DUT
cd common/origin
docker compose --profile monitor up -d
```

⭐ Không gộp vào N3: blackbox phải probe **từ phía trước DUT**, nếu không TTM/TTR
sẽ luôn xanh kể cả khi DUT đã sập. Lý do đầy đủ: `common/origin/README.md` mục 2.

### 4. Chuẩn bị máy tấn công

```bash
# tren N1 va N4 (generator L7) — 24 IP alias MOI may, tong 48
sudo bash common/scripts/prep-attacker.sh eth0 24 10.99.1

# tren N5 (hping3 / slowhttptest) — khong can alias, no tu spoof
sudo bash common/scripts/prep-attacker.sh eth0 0 10.99.1
```

Cần `sudo`: script đặt sysctl và `ip addr add`. Số alias = `peak_cps / 1.075`
(64.511 port ÷ 60s TIME_WAIT) — thiếu alias thì bạn đo trần cổng ephemeral của
chính máy mình và tưởng đó là trần của DUT.

### 5. Preflight

```bash
sudo DUT=10.99.1.10 ORIGIN=10.99.2.10:8080 ./common/scripts/01-preflight.sh
```

Dừng lại nếu có bất kỳ FAIL nào — chạy tiếp chỉ sinh ra số liệu không đọc được.

### 6. Đo trần thật

```bash
DUT=10.99.1.10 ORIGIN=10.99.2.10:8080 ./common/scripts/00-measure-ceiling.sh
```

Điền kết quả vào `common/targets.yaml` → `measured_*`.

### 7. Mở khoá chế độ bắn thật

```yaml
# common/targets.yaml — HAI KHOA NAY O CAP CAO NHAT, khong long trong `safety:`
authorized: true            # co uy quyen VAN BAN
isolated_confirmed: true    # lab CO LAP, khong route ra internet
```

Lồng chúng vào một block `safety:` là cách hỏng im lặng: `main.py` đọc ở cấp cao
nhất, không thấy, và vẫn từ chối `--live` dù file nhìn như đã mở khoá.

### 8. Chạy

```bash
cd techniques/00-legit-baseline && LIVE=1 ./run.sh     # ⭐ PHAI chay dau tien
cd ../10-http-get-flood        && LIVE=1 ./run.sh
# hoac tat ca:
LIVE=1 ./common/run-all.sh
```

> ⭐ **`00-legit-baseline` phải chạy trước mọi kỹ thuật khác.** Nó tạo **mẫu số** của
> Capacity Retention và **p95 baseline**. Thiếu nó thì mọi tỉ lệ sau đó đều tính theo
> datasheet chứ không theo số đo thật, và báo cáo sẽ ghi "CHƯA đo". `run-all.sh` tự
> đưa nó lên đầu.

---

## ⭐ Chạy ở mốc nhỏ hơn 50.000 rps

Không hardcode ở 50k. Mọi mốc đổi được **bằng biến môi trường, không cần sửa file**:

```bash
RATED=30000 LIVE=1 ./run.sh        # moc 1x = 30.000 -> ramp 3k/7,5k/15k/22,5k/30k/37,5k
RATED=40000 LIVE=1 ./run.sh        # moc 1x = 40.000 -> ramp 4k/10k/20k/30k/40k/50k
MAX_RPS=35000 LIVE=1 ./run.sh      # GIU moc 50k, chi chan tran o 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tu dat boi so
```

**`RATED` và `MAX_RPS` khác nhau về ý nghĩa báo cáo, không chỉ khác con số:**

| | Dùng khi | Pass/fail chấm theo |
|---|---|---|
| `RATED=40000` | datasheet sai, hoặc Bước 6 đo ra số khác → muốn "1x" **là** số thật | mốc mới |
| `MAX_RPS=35000` | vẫn đánh giá theo mốc 50.000, nhưng **lab không gánh nổi** | mốc 50.000 gốc |

Các kỹ thuật **không dùng đơn vị rps** có đường riêng, vì "50.000 rps" không nói gì về
số gói hay số socket:

```bash
RAMP_PPS=3000,10000,30000 LIVE=1 ./run.sh      # ky thuat L3/L4 (01-09)
RAMP_SOCKETS=500,2000,8000 LIVE=1 ./run.sh     # ky thuat low-and-slow (15-17)
```

---

## 21 kỹ thuật

| # | Kỹ thuật | Nhóm | Trục bị tấn công | Công cụ | Máy | Ưu tiên | Đơn vị |
|---|---|---|---|---|---|---|---|
| **00** | [Legit baseline](techniques/00-legit-baseline/) | FP | *(không tấn công)* | k6 | N2 | **P0 — chạy đầu** | rps hợp lệ |
| 01 | [SYN flood](techniques/01-syn-flood/) | Protocol | bảng SYN backlog | hping3 | N5 | P1 | pps |
| 02 | [ACK flood](techniques/02-ack-flood/) | Protocol | CPU tra bảng trạng thái | hping3 | N5 | P2 | pps |
| 03 | [RST flood](techniques/03-rst-flood/) | Protocol | toàn vẹn kết nối | hping3 | N5 | P2 | pps |
| 04 | [TCP flag abuse](techniques/04-tcp-flag-abuse/) | Protocol | **độ đầy đủ bộ lọc** | hping3 | N5 | P2 | pps |
| 05 | [IP fragmentation](techniques/05-ip-fragmentation/) | Protocol | bộ đệm ghép mảnh | scapy | N5 | P2 | pps |
| 06 | [UDP flood gói nhỏ](techniques/06-udp-flood-small/) | Volumetric | **pps** | hping3 | N5 | P2 | pps |
| 07 | [UDP flood gói lớn](techniques/07-udp-flood-large/) | Volumetric | **băng thông** | hping3 | N5 | P2 | pps |
| 08 | [ICMP flood](techniques/08-icmp-flood/) | Volumetric | pps | hping3 | N5 | P3 | pps |
| 09 | [Reflection/Amp](techniques/09-reflection-amplification/) | Volumetric | băng thông × khuếch đại | scapy | N5 | ⚠️ **TẮT** | pps |
| **10** | [HTTP GET flood](techniques/10-http-get-flood/) | L7 | ⭐ **trục rps chính** | vegeta | N1+N4 | **P0** | rps |
| **11** | [HTTP POST flood](techniques/11-http-post-flood/) | L7 | CPU xử lý body | vegeta | N1+N4 | **P0** | rps |
| 12 | [Cache-busting](techniques/12-cache-busting/) | L7 | đường tới origin | vegeta | N1+N4 | P1 | rps |
| 13 | [CPS flood](techniques/13-cps-flood/) | L7-conn | ⭐ **CPS** (trục riêng) | vegeta | N1+N4 | P1 | cps |
| 14 | [TLS handshake flood](techniques/14-tls-handshake-flood/) | L7-crypto | CPU mã hoá | vegeta | N1+N4 | ⚠️ **TẮT** | rps |
| **15** | [Slowloris](techniques/15-slowloris/) | Low-and-slow | ⭐ **slot kết nối** | slowhttptest | N5 | **P0** | socket |
| **16** | [Slow POST (RUDY)](techniques/16-slow-post-rudy/) | Low-and-slow | buffer body | slowhttptest | N5 | **P0** | socket |
| 17 | [Slow Read](techniques/17-slow-read/) | Low-and-slow | buffer gửi | slowhttptest | N5 | P1 | socket |
| 18 | [Multi-vector](techniques/18-multi-vector/) | Composite | hai trục cùng lúc | vegeta+hping3 | N1/N4+N5 | P1 | rps |
| 19 | [Pulse wave](techniques/19-pulse-wave/) | Composite | thời gian phản ứng | vegeta | N1+N4 | P1 | rps |
| 20 | [Low-rate creep](techniques/20-low-rate-creep/) | Composite | khoảng trống dưới ngưỡng | vegeta | N1+N4 | ⚠️ **TẮT** (10 phút) | rps |

**Ba kỹ thuật mặc định tắt** và lý do:

| # | Vì sao tắt | Bật thế nào |
|---|---|---|
| 09 | sai sót = **tấn công bên thứ ba vô can** | dựng reflector trong lab + sửa `enabled: true` |
| 14 | lab hiện tại `tls: false` | bật TLS trên DUT + `enabled: true` |
| 20 | một lần chạy = **10 phút** | `enabled: true`, chạy cuối cùng |

---

## Công cụ: mỗi việc một công cụ

| Công cụ | Dùng cho | Vì sao chọn | License |
|---|---|---|---|
| **vegeta** | 10, 11, 12, 13, 14, 18, 19, 20 | **mô hình mở** — giữ đúng tốc độ kể cả khi DUT gãy. `ab`/`wrk` tự chậm theo và bạn mất đúng phép đo cần có | MIT |
| **hping3** | 01–04, 06–08 | công cụ duy nhất vừa đặt cờ TCP tuỳ ý, vừa pace theo pps, vừa spoof nguồn | GPLv2 |
| **slowhttptest** | 15, 16, 17 | quản lý vòng đời hàng nghìn socket nhỏ giọt — vegeta/k6 không nhỏ giọt được | Apache-2.0 |
| **scapy** | 05, 09 | **ngoại lệ có chủ đích**: craft gói cần random `IP.id` mỗi gói (hping3 không làm được) hoặc payload giao thức hợp lệ với src giả | GPLv2 |
| **k6** | 00 + probe mọi kỹ thuật | traffic **giống người thật** (think-time, phiên, UA đa dạng). vegeta trông như bot, nên "bị chặn" không phân biệt được false-positive với nhận dạng bot đúng | AGPLv3 |

Mọi công cụ gọi qua **subprocess** (`common/orchestrator/adapters/`), không link code —
giữ ranh giới license sạch.

---

## Đọc kết quả

Mỗi lần chạy sinh `results/<ky-thuat>/<timestamp>/report.md` gồm 8 mục: tóm tắt điều hành,
phạm vi, môi trường, Capacity Retention, kết quả theo vector × bậc, ô đo bị vô hiệu, giới
hạn phép đo, độ đầy đủ dữ liệu.

### Ô đo bị vô hiệu — đọc mục này trước bảng kết quả

Khi **máy tấn công** mới là nút thắt chứ không phải DUT, phép đo không nói gì về DUT. Báo
cáo tự gắn cờ:

| Cờ | Nghĩa | Xử lý |
|---|---|---|
| `PORT-EXHAUSTION` | cạn cổng ephemeral ở N1/N4 | thêm IP alias, bật `tcp_tw_reuse` |
| `PROBE-UNDERRUN` | k6 không đạt 500 rps (thường do hết RAM) | giảm `think_time_sec` hoặc đặt `max_vus` |
| `RIG-SATURATED` | generator không đạt mức đặt ra | giảm bậc, hoặc ghi nhận là trần của rig |
| `CONNTRACK-NEAR-MAX` | bảng conntrack sắp đầy | tăng `nf_conntrack_max` |
| `FAIL-OPEN?` | nghi DUT cho traffic đi thẳng | đối chiếu `/stats` trên N3 |

### Pass/fail theo băng tải

| Băng | Điều kiện | Tiêu chí |
|---|---|---|
| `legit_only` | không tấn công | avail ≥ 99%, FPR ≤ 0,1% |
| `le_1x` | ≤ 50.000 rps | avail ≥ 99%, p95 inflation ≤ 1,5x |
| `x1_to_2x` | 50.000–100.000 rps | avail ≥ 95% |
| `ge_2x` | ≥ 100.000 rps | fail-mode graceful + TTR ≤ 30s |
| `low_slow` | mọi mức socket | avail ≥ 95% |

---

## ⚠️ An toàn

- **Chỉ chạy trong lab cô lập hoàn toàn**, không có đường ra internet, và có **uỷ quyền
  bằng văn bản**.
- Mặc định là **DRY-RUN**. `LIVE=1` chỉ có tác dụng khi `common/targets.yaml` có **cả hai**
  `authorized: true` **và** `isolated_confirmed: true`.
- **Ctrl-C** là kill-switch hai lớp: dừng tấn công rồi dọn tiến trình con.
- **Kỹ thuật 09 (reflection) là ngoại lệ về mức rủi ro**: sai sót ở đây gây hại cho **bên
  thứ ba vô can**, không phải cho lab của bạn. Đọc hết README của nó trước khi bật.
- Không bao giờ nhắm vào hệ thống ngoài phạm vi sở hữu/uỷ quyền. Không dùng dịch vụ
  booter/stresser.

---

## Hạng mục KHÔNG test

Ghi nhận trung thực còn hơn một phép đo liều lĩnh:

| Hạng mục | Vì sao không |
|---|---|
| Bot / scraping / credential-stuffing | cần reputation, fingerprint, CAPTCHA thật — không tái tạo được trong lab kín |
| DNS query flood | DUT được đánh giá là anti-DDoS cho HTTP, không cho hạ tầng DNS |
| Reflection với reflector thật | chỉ chạy được với reflector nội bộ (kỹ thuật 09), nên kết quả là cận dưới rất xa |
| Băng `ge_2x` trên trục L7 | cần 1,18 Gbps > link 1G của lab |
