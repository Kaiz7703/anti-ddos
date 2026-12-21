# 13 — CPS flood (bắt tay mới liên tục)

> Mỗi request một kết nối TCP mới, không tái sử dụng — tấn công trục kết nối/giây thay vì request/giây.

| | |
|---|---|
| **Nhóm** | Application layer / connection (L7) |
| **Trục bị tấn công** | ⭐ CPS — bắt tay mới/giây, trục ĐỘC LẬP với rps |
| **Công cụ** | `vegeta` |
| **Máy chạy** | N1 + N4 |
| **Ưu tiên** | P1 |
| **Đơn vị ramp** | rps = cps (keepalive tắt) |

---

## 1. Cơ chế

Khác biệt duy nhất so với `10-http-get-flood`: **`keepalive = false`**.

Một cờ, nhưng nó đổi hẳn tài nguyên bị tấn công:

| | Keepalive BẬT (`10`) | Keepalive TẮT (kỹ thuật này) |
|---|---|---|
| 50.000 rps dùng | ~vài nghìn kết nối | **50.000 bắt tay MỚI mỗi giây** |
| Chi phí/request | xử lý HTTP | **bắt tay + cấp slot + teardown + TIME_WAIT** |
| Trục bị cạn | rps | **CPS** |

Bắt tay TCP đắt hơn xử lý request **rất nhiều**: ba gói qua lại, cấp phát socket, một ô
trong bảng kết nối, rồi `TIME_WAIT` giữ thêm 60 giây sau khi đóng.

⭐ **Vì sao đây là một trục riêng, không phải biến thể của GET flood:**

Datasheet công bố 50.000 **rps**. Nó **không** nói gì về **cps**. Một sản phẩm đạt 50.000
rps với keepalive hoàn toàn có thể chỉ đạt 5.000 cps — chênh 10 lần. Nhiều DUT bị giới hạn
ở trục này mà không ai để ý, vì không ai đo nó.

Và đây là trục mà kẻ tấn công **chọn được**: chỉ cần không gửi `Connection: keep-alive`.

## 2. Vì sao chọn `vegeta`

`vegeta` với `keepalive: false`. Cùng công cụ với `10`, cùng lý do (mô hình mở).

Dùng chính vegeta thay vì một công cụ chuyên CPS là **có chủ đích**: giữ nguyên mọi biến
số khác so với `10-http-get-flood` để **chênh lệch kết quả chỉ do keepalive**. Đổi công cụ
sẽ làm mất khả năng so sánh trực tiếp đó.

## 3. Setup riêng cho kỹ thuật này

⭐ **Setup nặng nhất trong cả bộ test.** Kỹ thuật này cạn cổng ephemeral của **chính
máy tấn công** trước khi kịp chạm DUT.

### Toán cổng ephemeral

```
Moi IP co  65.535 - 1.024  =  64.511 cong
TIME_WAIT giu moi cong  60 giay
=>  tran  =  64.511 / 60  ≈  1.075 cps / IP
```

Để đạt 50.000 cps cần:

```
50.000 / 1.075  ≈  47 IP alias
```

### Thực hiện trên N1 và N4

```bash
../../common/scripts/prep-attacker.sh      # tao 24 alias moi may = 48 tong

# ⭐ bat buoc rieng cho ky thuat nay
sudo sysctl -w net.ipv4.tcp_tw_reuse=1     # tai su dung TIME_WAIT khi an toan
sudo sysctl -w net.ipv4.tcp_fin_timeout=15 # 60s -> 15s, tang tran len ~4x
sudo sysctl -w net.ipv4.ip_local_port_range="1024 65535"
ulimit -n 1048576

# xac nhan
ip -4 addr show | grep -c 10.99.1          # mong doi: 24
sysctl net.ipv4.tcp_tw_reuse               # mong doi: 1
```

Với `tcp_fin_timeout=15`, trần mỗi IP lên ~4.300 cps → 24 alias ≈ **103.000 cps/máy**, dư sức.

**Bỏ qua bước này** ⇒ báo cáo gắn cờ `PORT-EXHAUSTION`, mọi ô đo bị vô hiệu, và bạn đang
đo giới hạn của N1 chứ không của DUT.

## 4. Kịch bản test

| Bậc | cps tổng | mỗi máy | alias cần (TW 15s) |
|---:|---:|---:|---:|
| 0.10x | 5.000 | 2.500 | 1 |
| 0.25x | 12.500 | 6.250 | 2 |
| **0.50x** | **25.000** | 12.500 | 3 |

dwell 60s × lặp 3 = 9 ô.

⚠️ **Ramp dừng ở 0.50x.** Hai lý do, cả hai đều là giới hạn lab:
1. 50.000 cps cần ~47 alias nếu không chỉnh `tcp_fin_timeout` — sát trần cấu hình.
2. Điểm gãy CPS của DUT gần như chắc chắn **thấp hơn nhiều** so với điểm gãy rps. Nếu
   DUT còn khoẻ ở 25.000 cps, hãy tăng ramp bằng `RAMP=0.5,0.75,1.0 ./run.sh`.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **CPS thật đạt được** | Có đạt mức đặt ra không — nếu không, ô vô hiệu |
| ⭐ **So điểm gãy với `10-http-get-flood`** | Chênh lệch = khoảng trống trục CPS |
| **Capacity Retention** | |
| `conntrack_count` trên N3 | Bảng kết nối có đầy không |
| Cờ `PORT-EXHAUSTION` | Phải **không** xuất hiện |

Kết quả đi vào `dut_profile.measured_cps` — con số **datasheet không có**, và là một trong
những đóng góp giá trị nhất của cả bài test.

## 6. Pass / Fail

| Băng | Tiêu chí |
|---|---|
| `le_1x` (mọi bậc ở đây) | availability ≥ **99%**, p95 inflation ≤ **1,5x** |

Phát hiện quan trọng nhất không phải pass/fail, mà là **tỉ lệ**:

```
diem_gay_CPS  /  diem_gay_RPS
```

Nhỏ hơn 1 nhiều (ví dụ 5.000 cps vs 50.000 rps) ⇒ CPS là **điểm yếu thật**, và kẻ tấn
công chỉ cần tắt keepalive là khai thác được.

## 7. Cạm bẫy

- ⭐ **Cạn cổng ở máy tấn công là cạm bẫy số một.** Triệu chứng giống hệt "DUT chặn
  được": kết nối thất bại, throughput tụt. Luôn kiểm tra cờ `PORT-EXHAUSTION` trước khi
  kết luận bất cứ điều gì.
- **`tcp_tw_reuse` chỉ an toàn cho kết nối đi ra** (đúng trường hợp này). Đừng bật trên
  origin hay DUT.
- Đừng so con số tuyệt đối với `10-http-get-flood` rồi nói "CPS kém hơn". Đó là **hai đơn
  vị khác nhau**. Điều đáng báo cáo là *tỉ lệ* giữa hai điểm gãy.
- DUT là proxy L7 có pool kết nối tới origin thì origin **không** thấy 50.000 cps — DUT
  hấp thụ hết. Đó là hành vi đúng; kiểm tra `conntrack` trên N3 để xác nhận.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/13-cps-flood/<timestamp>-scale1/report.md`
