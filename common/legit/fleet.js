// Legit fleet "giống người" cho k6 — nguồn đo False-Positive.
//
// Vì sao cần: legit phẳng (1 URL, không think-time, không session, UA mặc định) trông
// như bot → bị chặn CHƯA CHẮC là FP. Script này thêm các đặc trưng người thật:
//   * think-time phân phối Poisson (không phải khoảng cách đều)
//   * session nhiều bước (landing → browse → submit) giữ cookie
//   * đa User-Agent / Accept-Language
//   * mix GET/POST theo POST_PCT
//   * phân loại lý do chặn: 403 / 429 / 503 / timeout  ⇒ FPR quy kết được
//
// Chạy:  k6 run -e BASE_URL=http://10.99.1.10 -e RATE=500 -e DURATION=60s -e THINK=1 fleet.js
import http from 'k6/http';
import { Counter } from 'k6/metrics';
import { sleep } from 'k6';

const RATE      = parseInt(__ENV.RATE || '500');   // REQUEST/giay mong muon = legit_rated_rps
const DURATION  = __ENV.DURATION || '60s';
const THINK     = parseFloat(__ENV.THINK || '1');
const POST_PCT  = parseInt(__ENV.POST_PCT || '30');
const BASE      = __ENV.BASE_URL || 'http://127.0.0.1:8080';

// ---------------------------------------------------------------------------
// RATE la REQUEST/giay. Nhung 'constant-arrival-rate' dem ITERATION, ma moi
// iteration phat nhieu hon mot request:
//     GET /health  + GET /static       = 2 request, LUON LUON
//     POST /api/post                   = +1 request, xac suat POST_PCT%
//   => reqPerIter = 2 + POST_PCT/100   (POST_PCT=30 -> 2,3)
// Dat thang rate: RATE se ban RATE x 2,3 request/giay. Voi RATE=500 la ~1.150 rps
// => measured_legit_rps sai 2,3 lan, keo theo MAU SO Capacity Retention cua ca
//    20 ky thuat con lai. Phai chia nguoc.
const REQ_PER_ITER = 2 + POST_PCT / 100;
const ITER_RATE    = Math.max(1, Math.round(RATE / REQ_PER_ITER));

// Thoi luong mot iteration ~ think (sau buoc 1) + 0,5 x think cho nhanh POST.
// VU can ~ iter_rate x iter_sec; nhan 1,5 de con cho khi latency tang duoi tan cong.
// RAM ~3 MB/VU. Sau khi chia nguoc, 1.000 rps -> ~750 VU ~ 2,3 GB (vua node 4 GB).
// MAX_VUS chan tran de k6 khong OOM truoc DUT — dat no khi N2 thieu RAM.
const ITER_SEC = THINK * (1 + 0.5 * POST_PCT / 100);
const MAX_VUS = parseInt(__ENV.MAX_VUS || '0');
const COOKIE  = __ENV.COOKIE || '';
let VUS = Math.max(10, Math.ceil(ITER_RATE * ITER_SEC * 1.5));
if (MAX_VUS > 0 && VUS > MAX_VUS) VUS = MAX_VUS;

export const options = {
  scenarios: {
    legit: {
      executor: 'constant-arrival-rate',
      rate: ITER_RATE, timeUnit: '1s', duration: DURATION,
      preAllocatedVUs: VUS, maxVUs: VUS * 2,
      gracefulStop: '5s',
    },
  },
  // ngưỡng chỉ để k6 tô màu; pass/fail thật do orchestrator chấm theo băng tải
  thresholds: { http_req_failed: ['rate<0.05'] },
};

const blocked   = new Counter('legit_blocked');
const c403      = new Counter('legit_403');
const c429      = new Counter('legit_429');
const c503      = new Counter('legit_503');
const cTimeout  = new Counter('legit_timeout');

const UAS = [
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36',
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15',
  'Mozilla/5.0 (X11; Linux x86_64; rv:126.0) Gecko/20100101 Firefox/126.0',
  'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148',
];
const LANGS = ['vi-VN,vi;q=0.9,en;q=0.8', 'en-US,en;q=0.9', 'vi,en-US;q=0.7'];

function pick(a) { return a[Math.floor(Math.random() * a.length)]; }

// Think-time Poisson: khoảng cách mũ, KHÔNG phải sleep cố định (dấu hiệu bot rõ nhất)
function thinkTime() {
  return -Math.log(1 - Math.random()) * THINK;
}

function classify(res) {
  if (res.status === 0)   { cTimeout.add(1); blocked.add(1); return; }
  if (res.status === 403) { c403.add(1);     blocked.add(1); return; }
  if (res.status === 429) { c429.add(1);     blocked.add(1); return; }
  if (res.status === 503) { c503.add(1);     blocked.add(1); return; }
  // Challenge của WAF: 200 nhưng body là trang JS challenge, KHÔNG phải nội dung
  // origin. Phải đếm là BỊ CHẶN — nếu không, cổng thử thách trả 200 sẽ được tính
  // là phục vụ thành công và availability đọc ra 100% trong khi không một request
  // nào chạm tới origin.
  //
  // `document.cookie` bắt đúng cổng của DUT này (D1N): body là
  //   <script>document.cookie="D1N=…";window.location.reload(true);</script>
  // không chứa chữ "captcha"/"challenge" nào nên ba mẫu cũ KHÔNG khớp.
  // Origin (origin.go) chỉ trả `ok`, payload A-Z, hoặc JSON — không bao giờ trả
  // HTML có JS, nên mẫu này không thể dương tính giả.
  if (res.status === 200 &&
      /captcha|challenge|cf-browser|document\.cookie|window\.location\.reload/i
        .test(res.body || '')) {
    blocked.add(1);
  }
}

export default function () {
  const headers = {
    'User-Agent': pick(UAS),
    'Accept-Language': pick(LANGS),
    'Accept': 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
    'Connection': 'keep-alive',
  };
  // Cookie thu thach cua DUT: dat bang document.cookie trong JS, khong phai
  // header Set-Cookie => cookie jar cua k6 khong bat duoc va k6 khong chay JS.
  // Orchestrator boc san bang regex roi truyen vao day.
  if (COOKIE) headers['Cookie'] = COOKIE;

  // bước 1 — landing (ai cũng làm)
  classify(http.get(`${BASE}/health`, { headers, timeout: '5s' }));
  sleep(thinkTime());

  // bước 2 — browse
  classify(http.get(`${BASE}/static?size=512`, { headers, timeout: '5s' }));

  // bước 3 — một phần người dùng submit form (POST)
  if (Math.random() * 100 < POST_PCT) {
    sleep(thinkTime() * 0.5);
    const payload = JSON.stringify({ q: 'search', page: Math.floor(Math.random() * 20) });
    classify(http.post(`${BASE}/api/post`, payload, {
      headers: Object.assign({ 'Content-Type': 'application/json' }, headers),
      timeout: '5s',
    }));
  }
}
