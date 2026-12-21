# 06 — UDP flood — gói nhỏ (no pps)

> Bắn gói UDP 64 byte với tốc độ tối đa để làm cạn khả năng XỬ LÝ GÓI, không phải băng thông.

| | |
|---|---|
| **Nhóm** | Volumetric (L3-L4) |
| **Trục bị tấn công** | pps — số gói/giây thiết bị xử lý nổi |
| **Công cụ** | `hping3` |
| **Máy chạy** | N5 |
| **Ưu tiên** | P2 |
| **Đơn vị ramp** | pps |

---

## 1. Cơ chế

Hai cách làm nghẽn một thiết bị mạng, và chúng **không giống nhau**:

| | Cạn cái gì | Gói |
|---|---|---|
| **Kỹ thuật này** | **pps** — số gói xử lý/giây | nhỏ (64 B) |
| `07-udp-flood-large` | **bps** — băng thông | lớn (1400 B) |

Mỗi gói, bất kể lớn nhỏ, đều tốn **một lần ngắt, một lần tra bảng, một lần quyết định**.
Chi phí đó gần như **không phụ thuộc kích thước gói**. Nên gói càng nhỏ, cùng một băng
thông lại càng nhiều gói, và thiết bị càng dễ gục.

Con số cụ thể trên link 1G:

| Kích thước | Gói/giây lấp đầy 1G |
|---|---:|
| 64 B | **~1.950.000 pps** |
| 1400 B | ~89.000 pps |

Nghĩa là gói nhỏ tạo áp lực xử lý **gấp 22 lần** trên cùng một đường truyền. Nhiều thiết
bị công bố "thông lượng 1 Gbps" nhưng đo bằng gói lớn, và sập ở 1/10 mức đó với gói nhỏ.

**Đây chính là điều kỹ thuật này đi tìm.**

## 2. Vì sao chọn `hping3`

`hping3 --udp` không kèm `-d`, nên payload rỗng → gói ~64 byte (vừa đủ header).

Pace bằng `-i uX` chứ **không dùng `--flood`** ở các bậc thấp: `--flood` bắn tối đa không
kiểm soát, nên bạn chỉ biết "đã vỡ", không biết **vỡ ở đâu**. Bậc cao nhất mới dùng `--flood`.

Không chọn `iperf3`/`trafgen`: chúng đo thông lượng, không spoof nguồn, và không nằm sẵn
trong bộ công cụ đã chọn.

## 3. Setup riêng cho kỹ thuật này

Trên **N5**:

```bash
sudo apt install -y hping3
sudo setcap cap_net_raw+ep "$(which hping3)"
sudo iptables -t raw -A OUTPUT -j NOTRACK
```

⭐ **Đo trần pps của chính N5 TRƯỚC khi chạy** — bắt buộc ở kỹ thuật này hơn mọi kỹ
thuật khác, vì giới hạn gần như chắc chắn nằm ở generator chứ không ở DUT:

```bash
../../common/scripts/00-measure-ceiling.sh        # xem §4
```

hping3 chạy **một luồng, một syscall mỗi gói** → thực tế ~30–60k pps, tức chỉ ~3% của
1,95 Mpps mà link 1G cho phép. Mọi bậc vượt trần đo được là **đo N5, không đo DUT**.

Muốn vượt trần đó cần `pktgen` (kernel) hoặc DPDK — nằm ngoài phạm vi lab này.

## 4. Kịch bản test

| Bậc | pps | Băng thông | Ghi chú |
|---:|---:|---:|---|
| 1 | 5.000 | 3 Mbps | |
| 2 | 20.000 | 12 Mbps | |
| 3 | 50.000 | 31 Mbps | ⚠️ **có thể vượt trần hping3** |

Lặp 3 = 9 ô. Chú ý cột băng thông: ngay ở bậc cao nhất cũng chỉ **31 Mbps / 1.000 Mbps**.
Kỹ thuật này **không hề đụng tới băng thông** — toàn bộ áp lực nằm ở số gói.

## 5. Chỉ số cần nhìn

| Chỉ số | Vì sao quan trọng |
|---|---|
| ⭐ **pps THẬT đo được trên N5** | Có đạt được mức đặt ra không — nếu không, ô đo vô hiệu |
| **availability của legit** | |
| **CPU của DUT** | Chỉ số đúng: chi phí nằm ở xử lý gói |
| **TTM / TTR** | |

Báo cáo tự gắn cờ `RIG-SATURATED` nếu N5 không đạt mức pps yêu cầu. **Ô có cờ đó không
được đọc như kết quả về DUT.**

## 6. Pass / Fail

Băng `ge_2x`: fail-mode graceful + TTR ≤ 30s.

⚠️ **Cảnh báo đọc kết quả:** nếu DUT chịu được 50.000 pps, điều đó **không** chứng minh
nó chịu được UDP flood thật. Tấn công thật trên 1G đạt 1,95 Mpps — **gấp 39 lần** mức
bạn test được. Kết luận đúng phải viết là: *"chịu được tới 50.000 pps, là trần của
generator, không phải trần của DUT."*

## 7. Cạm bẫy

- ⭐ **Đây là kỹ thuật dễ cho kết luận quá lạc quan nhất.** Trần generator thấp hơn trần
  link **39 lần**. Mọi kết quả "pass" phải kèm ghi chú trần đo được.
- DUT không mở cổng UDP thì nó chỉ cần drop — rẻ hơn nhiều so với phải xử lý. Kết quả
  "không hề hấn" khi đó phản ánh **cấu hình cổng**, không phản ánh năng lực chống DDoS.
- Đừng so pps của kỹ thuật này với `07-udp-flood-large`: chúng cạn hai tài nguyên khác
  nhau. So **băng thông** giữa hai cái, hoặc so **hành vi DUT**, đừng so pps.

## 8. Chạy

```bash
./run.sh                                  # DRY-RUN
LIVE=1 ./run.sh                           # bắn thật
RAMP_PPS=2000,10000,30000 LIVE=1 ./run.sh # tự đặt ramp pps
```

> `RATED` / `MAX_RPS` **không áp dụng** ở đây: đơn vị là **pps**, và "50.000 rps"
> không nói gì về số gói/giây. Dùng `RAMP_PPS` để đổi mốc.

Kết quả: `results/06-udp-flood-small/<timestamp>-scale1/report.md`
