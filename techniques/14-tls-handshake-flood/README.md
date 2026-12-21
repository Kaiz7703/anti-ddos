# 14 — TLS handshake flood

> Ép DUT làm phép toán bất đối xứng của bắt tay TLS liên tục — tốn CPU gấp hàng chục lần phía tấn công.

| | |
|---|---|
| **Nhóm** | Application layer / crypto (L7) |
| **Trục bị tấn công** | CPU mã hoá bất đối xứng |
| **Công cụ** | `vegeta` |
| **Máy chạy** | N1 + N4 |
| **Ưu tiên** | P2 — ⚠️ chỉ chạy khi DUT bật TLS |
| **Đơn vị ramp** | rps = bắt tay/giây |

---

## 1. Cơ chế

Bắt tay TLS **cố tình bất đối xứng về chi phí**, và sự bất đối xứng đó nghiêng về
phía **server**:

| Bên | Việc phải làm | Chi phí tương đối |
|---|---|---|
| Client | sinh khoá tạm, mã hoá bằng khoá công khai | **1** |
| **Server** | **giải mã bằng khoá riêng (RSA 2048)** | **~10–20** |

Nghĩa là một máy tấn công có thể ép server tốn CPU gấp hàng chục lần chính nó. Không cần
băng thông lớn, không cần nhiều máy.

Tệ hơn với RSA: client mã hoá bằng số mũ công khai nhỏ (65537) — rất nhanh; server giải mã
bằng khoá riêng 2048 bit — rất chậm. ECDHE cân bằng hơn nhưng vẫn nghiêng về server.

Kỹ thuật này **cộng dồn** với `13-cps-flood`: mỗi kết nối mới vừa tốn bắt tay TCP, vừa tốn
bắt tay TLS. Nếu DUT làm TLS termination, đây thường là **điểm gãy thấp nhất của toàn hệ**.

> ⚠️ **Lab hiện tại có `tls: false`.** Kỹ thuật này mặc định **tắt**. Nó có mặt ở đây vì
> hầu hết triển khai thật đều bật TLS, và bỏ qua nó sẽ để lại một khoảng trống lớn trong
> báo cáo — nhưng phải ghi là **chưa đo**, không được ghi là **đạt**.

## 2. Vì sao chọn `vegeta`

`vegeta` với `keepalive: false` trên URL `https://`. Mỗi request → một kết nối mới →
một bắt tay TLS đầy đủ.

**Hạn chế đã biết, phải ghi vào báo cáo:** công cụ chuyên dụng như `thc-ssl-dos` khai thác
**TLS renegotiation** — ép server bắt tay lại nhiều lần *trong cùng một kết nối*, nên hiệu
quả hơn nhiều mà tốn ít tài nguyên client hơn.

Vẫn chọn vegeta vì:
1. Không thêm phụ thuộc mới vào bộ công cụ.
2. Tích hợp sẵn với hệ đo lường (Retention, p95, drop_ratio) — `thc-ssl-dos` không có gì
   trong số đó.
3. Renegotiation **bị tắt mặc định** ở hầu hết server hiện đại, nên `thc-ssl-dos` thường
   không còn tác dụng.

Đánh đổi: kết quả ở đây là **cận dưới**. DUT chịu được không chứng minh nó chống được
tấn công TLS chuyên dụng.

## 3. Setup riêng cho kỹ thuật này

### Điều kiện tiên quyết

- [ ] DUT **đã bật TLS** và có chứng chỉ
- [ ] `common/targets.yaml` → `dut_profile.tls: true`
- [ ] `dut_url` đổi sang `https://...`

### Trên N1 / N4

```bash
../../common/scripts/prep-attacker.sh      # alias + sysctl (giong 13-cps-flood)

# chung chi tu ky trong lab -> vegeta can bo qua kiem tra
# (adapter tu them -insecure khi targets.yaml co tls: true)
```

### Ghi lại cấu hình TLS của DUT — **bắt buộc cho báo cáo**

Bộ mã hoá quyết định chi phí, nên kết quả không đọc được nếu thiếu thông tin này:

```bash
openssl s_client -connect <DUT>:443 -tls1_2 </dev/null 2>/dev/null \
  | grep -E "Cipher|Protocol|Server public key"
```

| Cấu hình | Chi phí server |
|---|---|
| RSA 2048 + TLS 1.2 | cao nhất — dễ gãy nhất |
| ECDSA P-256 + TLS 1.3 | thấp hơn nhiều |
| Có session resumption | giảm mạnh nếu client tái dùng ticket |

### Bật kỹ thuật

Sửa `enabled: true` trong `scenario.yaml`.

## 4. Kịch bản test

| Bậc | bắt tay/giây |
|---:|---:|
| 0.05x | 2.500 |
| 0.10x | 5.000 |
| 0.25x | 12.500 |

dwell 60s × lặp 3 = 9 ô.

⚠️ **Ramp thấp hơn hẳn mọi kỹ thuật L7 khác — có chủ đích.** Bắt tay TLS đắt cho cả hai
phía: ở 12.500 bắt tay/giây, **N1 và N4 cũng tốn CPU đáng kể**. Đẩy cao hơn thì generator
gãy trước DUT.

Nếu cả ba bậc đều không ảnh hưởng gì, tăng dần bằng `RAMP=0.25,0.5,0.75 ./run.sh` và
**theo dõi CPU của N1/N4** để chắc chắn vẫn đang đo DUT.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **CPU của DUT trên mỗi bắt tay** | Chỉ số đúng của kỹ thuật này |
| ⭐ **CPU của N1/N4** | Phải thấp hơn DUT nhiều — nếu không, bạn đang đo generator |
| **Capacity Retention** | |
| **Tỉ lệ bắt tay thất bại** | DUT bắt đầu từ chối ở mức nào |
| Bộ mã hoá đã thương lượng | Ghi vào báo cáo cùng kết quả |

**So sánh có giá trị nhất:** điểm gãy của kỹ thuật này so với `13-cps-flood` ở cùng mức
cps. Chênh lệch chính là **chi phí riêng của TLS**.

## 6. Pass / Fail

| Băng | Tiêu chí |
|---|---|
| `le_1x` | availability ≥ **99%**, p95 inflation ≤ **1,5x** |

**Nếu không chạy** (lab không bật TLS): ghi `covered: false` trong báo cáo, mục "Giới hạn
phép đo". **Không** được để trống hoặc ghi là đạt — với sản phẩm chạy HTTPS thật, đây là
một khoảng trống lớn.

## 7. Cạm bẫy

- ⭐ **Đây là kỹ thuật dễ đo nhầm generator nhất.** Bắt tay TLS tốn CPU cả hai phía.
  Luôn ghi CPU của N1/N4 song song với CPU của DUT.
- **Session resumption làm kết quả đẹp giả tạo.** Nếu client tái dùng session ticket, bắt
  tay sau rẻ hơn nhiều. Kiểm tra bằng `openssl s_client -no_ticket`.
- **Kết quả là cận dưới** — `thc-ssl-dos` với renegotiation mạnh hơn. Ghi rõ hạn chế này.
- `tls: false` trong lab hiện tại ⇒ **chưa đo**, không phải **đạt**. Phân biệt hai điều
  này rõ ràng trong báo cáo.

## 8. Chạy

```bash
./run.sh                           # DRY-RUN: chỉ in lệnh
LIVE=1 ./run.sh                    # bắn thật, mốc 1x = 50.000 rps
RATED=30000 LIVE=1 ./run.sh        # mốc 1x = 30.000 rps, cả ramp dịch theo
RATED=40000 LIVE=1 ./run.sh        # mốc 1x = 40.000 rps
MAX_RPS=35000 LIVE=1 ./run.sh      # giữ mốc 50k, chỉ CHẶN TRẦN ở 35.000
RAMP=0.2,0.4,0.6 LIVE=1 ./run.sh   # tự đặt bội số
```

Kết quả: `results/14-tls-handshake-flood/<timestamp>-scale1/report.md`
