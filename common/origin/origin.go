// origin — backend/origin tối giản cho bài test anti-DDoS.
//
// Mục đích chính: ĐẾM SỐ REQUEST THỰC SỰ TỚI NƠI, để tính
//     drop-ratio = 1 − arrived_origin / sent_generator
// (nguồn dữ liệu #6 còn thiếu trong dự án gốc), đồng thời phục vụ cả GET lẫn POST
// với chi phí gần như bằng 0 để origin KHÔNG BAO GIỜ là nút thắt.
//
// Endpoint:
//   GET  /health            200 "ok"            — legit probe + blackbox (nhẹ nhất)
//   GET  /static?size=N     200 payload N byte  — GET flood (mặc định 512)
//   GET  /cache?rnd=<uuid>  như /static         — cache-busting (query khác nhau mỗi lần)
//   POST /api/post          đọc HẾT body, 200   — POST flood (đo body_bytes)
//   GET  /slow?ms=N         trả chậm N ms       — ép queue/timeout
//   GET  /stats             JSON counters       — tính drop-ratio
//   GET  /metrics           Prometheus text     — TTM/TTR + arrived rate
//   POST /reset             zero counters       — gọi trước mỗi ô đo
//
// Build:  go build -o origin origin.go      (không dependency ngoài)
// Chạy :  ./origin -addr :8080 -payload 512
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"strconv"
	"sync/atomic"
	"time"
)

var (
	cTotal, cGet, cPost      uint64
	cHealth, cStatic, cCache uint64
	cAPIPost, cSlow          uint64
	cBodyBytes, cRespBytes   uint64
	cConcurrent              int64
	cPeakConcurrent          int64

	startTime = time.Now()
	payload   []byte
)

func track(name *uint64, h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		cur := atomic.AddInt64(&cConcurrent, 1)
		for {
			peak := atomic.LoadInt64(&cPeakConcurrent)
			if cur <= peak || atomic.CompareAndSwapInt64(&cPeakConcurrent, peak, cur) {
				break
			}
		}
		defer atomic.AddInt64(&cConcurrent, -1)

		atomic.AddUint64(&cTotal, 1)
		atomic.AddUint64(name, 1)
		if r.Method == http.MethodPost {
			atomic.AddUint64(&cPost, 1)
		} else {
			atomic.AddUint64(&cGet, 1)
		}
		h(w, r)
	}
}

func sizeOf(r *http.Request, def int) int {
	if s := r.URL.Query().Get("size"); s != "" {
		if n, err := strconv.Atoi(s); err == nil && n > 0 && n <= 8<<20 {
			return n
		}
	}
	return def
}

func writeBytes(w http.ResponseWriter, n int) {
	if n > len(payload) {
		n = len(payload)
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(200)
	b, _ := w.Write(payload[:n])
	atomic.AddUint64(&cRespBytes, uint64(b))
}

func main() {
	addr := flag.String("addr", ":8080", "địa chỉ lắng nghe")
	defPayload := flag.Int("payload", 512, "kích thước response mặc định (byte)")
	maxPayload := flag.Int("max-payload", 1<<20, "payload tối đa cấp sẵn")
	readTimeout := flag.Duration("read-timeout", 0, "0 = không giới hạn (cần cho test slow-POST)")
	flag.Parse()

	payload = make([]byte, *maxPayload)
	for i := range payload {
		payload[i] = 'A' + byte(i%26)
	}

	mux := http.NewServeMux()

	mux.HandleFunc("/health", track(&cHealth, func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(200)
		io.WriteString(w, "ok\n")
	}))

	mux.HandleFunc("/static", track(&cStatic, func(w http.ResponseWriter, r *http.Request) {
		writeBytes(w, sizeOf(r, *defPayload))
	}))

	// Query string khác nhau mỗi request → ép xuyên cache của DUT về tận origin.
	mux.HandleFunc("/cache", track(&cCache, func(w http.ResponseWriter, r *http.Request) {
		writeBytes(w, sizeOf(r, *defPayload))
	}))

	// ĐỌC HẾT body — bắt buộc, nếu không client nhận RST và số đo sai.
	mux.HandleFunc("/api/post", track(&cAPIPost, func(w http.ResponseWriter, r *http.Request) {
		n, _ := io.Copy(io.Discard, r.Body)
		atomic.AddUint64(&cBodyBytes, uint64(n))
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(200)
		fmt.Fprintf(w, `{"ok":true,"got":%d}`, n)
	}))

	mux.HandleFunc("/slow", track(&cSlow, func(w http.ResponseWriter, r *http.Request) {
		ms := 100
		if s := r.URL.Query().Get("ms"); s != "" {
			if n, err := strconv.Atoi(s); err == nil && n >= 0 && n <= 60000 {
				ms = n
			}
		}
		time.Sleep(time.Duration(ms) * time.Millisecond)
		writeBytes(w, sizeOf(r, *defPayload))
	}))

	mux.HandleFunc("/stats", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{
			"uptime_sec":       time.Since(startTime).Seconds(),
			"total":            atomic.LoadUint64(&cTotal),
			"get":              atomic.LoadUint64(&cGet),
			"post":             atomic.LoadUint64(&cPost),
			"health":           atomic.LoadUint64(&cHealth),
			"static":           atomic.LoadUint64(&cStatic),
			"cache":            atomic.LoadUint64(&cCache),
			"api_post":         atomic.LoadUint64(&cAPIPost),
			"slow":             atomic.LoadUint64(&cSlow),
			"body_bytes":       atomic.LoadUint64(&cBodyBytes),
			"resp_bytes":       atomic.LoadUint64(&cRespBytes),
			"concurrent":       atomic.LoadInt64(&cConcurrent),
			"peak_concurrent":  atomic.LoadInt64(&cPeakConcurrent),
		})
	})

	mux.HandleFunc("/metrics", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4")
		f := func(name, typ, help string, v any) {
			fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n%s %v\n", name, help, name, typ, name, v)
		}
		f("origin_requests_total", "counter", "Tong request toi origin", atomic.LoadUint64(&cTotal))
		f("origin_get_total", "counter", "GET toi origin", atomic.LoadUint64(&cGet))
		f("origin_post_total", "counter", "POST toi origin", atomic.LoadUint64(&cPost))
		f("origin_health_total", "counter", "Request /health", atomic.LoadUint64(&cHealth))
		f("origin_api_post_total", "counter", "Request /api/post", atomic.LoadUint64(&cAPIPost))
		f("origin_cache_total", "counter", "Request /cache (cache-busting)", atomic.LoadUint64(&cCache))
		f("origin_body_bytes_total", "counter", "Byte body da doc", atomic.LoadUint64(&cBodyBytes))
		f("origin_concurrent", "gauge", "Ket noi dang xu ly", atomic.LoadInt64(&cConcurrent))
		f("origin_peak_concurrent", "gauge", "Dinh concurrent", atomic.LoadInt64(&cPeakConcurrent))
		f("origin_up", "gauge", "Origin con song", 1)
	})

	mux.HandleFunc("/reset", func(w http.ResponseWriter, r *http.Request) {
		for _, p := range []*uint64{&cTotal, &cGet, &cPost, &cHealth, &cStatic,
			&cCache, &cAPIPost, &cSlow, &cBodyBytes, &cRespBytes} {
			atomic.StoreUint64(p, 0)
		}
		atomic.StoreInt64(&cPeakConcurrent, 0)
		w.WriteHeader(200)
		io.WriteString(w, "reset\n")
	})

	srv := &http.Server{
		Addr:              *addr,
		Handler:           mux,
		ReadHeaderTimeout: 0,            // 0: để DUT là nơi chặn slowloris, không phải origin
		ReadTimeout:       *readTimeout, // 0 = không giới hạn (cần cho slow-POST qua DUT)
		IdleTimeout:       120 * time.Second,
	}
	log.Printf("origin lắng nghe %s · payload mặc định %d B", *addr, *defPayload)
	log.Fatal(srv.ListenAndServe())
}
