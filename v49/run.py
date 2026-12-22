#!/usr/bin/env python3
"""
run.py ⚡ ULTRA GOD — Web Truyện + zrok
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Chạy : python run.py
Dừng : Ctrl+C  →  menu

GOD-TIER features:
  ┌─ KHỞI ĐỘNG ─────────────────────────────────────────────────────┐
  │  • Flask + zrok khởi động SONG SONG (không chờ nhau)            │
  │  • Smart poll /ping mỗi 200ms → biết sẵn sàng chính xác         │
  └──────────────────────────────────────────────────────────────────┘
  ┌─ PRE-WARM 3 GIAI ĐOẠN ──────────────────────────────────────────┐
  │  Phase 1: Warm danh sách toàn bộ truyện vào RAM (song song 12t) │
  │  Phase 2: Warm chapter refs chương mới nhất mỗi truyện          │
  │  Phase 3: Trigger cover pre-warm (ảnh bìa vào blob cache)        │
  │  → Trang chủ / detail / reader = NGAY LẬP TỨC không chờ         │
  └──────────────────────────────────────────────────────────────────┘
  ┌─ FILE WATCHER ──────────────────────────────────────────────────┐
  │  • Phát hiện thêm/xóa thư mục VÀ file archive (.zip/.rar/...)  │
  │  • Gọi API refresh < 0.8s sau thay đổi                          │
  │  • Truyện mới → pre-warm riêng ngay lập tức                     │
  └──────────────────────────────────────────────────────────────────┘
  ┌─ TỰ PHỤC HỒI ───────────────────────────────────────────────────┐
  │  • Flask crash → restart + re-warm toàn bộ tự động              │
  │  • zrok crash → reconnect tự động                                │
  │  • Crash counter reset sau 5 phút ổn định                        │
  └──────────────────────────────────────────────────────────────────┘
  ┌─ LIÊN TỤC ──────────────────────────────────────────────────────┐
  │  • Keep-alive /ping mỗi 18s chống zrok sleep                    │
  │  • Cache refresh mỗi 90s → cache không bao giờ stale            │
  │  • Health monitor + Internet watchdog mỗi 15s                   │
  │  • HTTP persistent connection (tái dùng socket)                  │
  └──────────────────────────────────────────────────────────────────┘
"""

import subprocess, threading, sys, os, time, signal
import socket, json, hashlib
import urllib.request, urllib.error, urllib.parse
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection

# ══════════════════════════════════════════════════════════════════════════
#  CẤU HÌNH
# ══════════════════════════════════════════════════════════════════════════
ZROK_TOKEN = os.environ.get("ZROK_TOKEN", "")
ZROK_NAME = os.environ.get("ZROK_NAME", "")
APP_PORT      = 3000
PUBLIC_URL    = f"https://{ZROK_NAME}.share.zrok.io"
APP_FILE      = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")

BASE           = f"http://127.0.0.1:{APP_PORT}"
PING_URL       = f"{BASE}/ping"
HEALTH_URL     = f"{BASE}/api/health"
COMICS_URL     = f"{BASE}/api/comics"        # /api/comics (đầy đủ, không phân trang)
COMIC_ONE_URL  = f"{BASE}/api/comic"         # /api/comic/<name>
REFRESH_URL    = f"{BASE}/api/refresh_cache"
CHAPTERS_URL   = f"{BASE}/api/chapters"      # /api/chapters/<name>

PING_EVERY        = 15    # giây — health check
RESTART_WAIT      = 2     # giây — chờ trước khi restart
MAX_CRASH         = 12    # crash tối đa
CRASH_RESET_SECS  = 300   # reset crash counter sau 5 phút ổn định
WATCH_INTERVAL    = 0.8   # giây — file watcher
PREWARM_WORKERS   = 12    # threads pre-warm (tăng từ 8)
CACHE_REFRESH_SEC = 90    # giây — định kỳ refresh cache

# ── Khớp CHÍNH XÁC với app.py COMIC_FOLDERS ──
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COMIC_FOLDERS = [
    os.path.join(_BASE_DIR, 'static', 'comics'),
    '/storage/emulated/0/Download/Truyện/static/comics',
    '/storage/3735-3035/Download/Truyen/static/hv2t',
    '/storage/3735-3035/Download/Truyen/static/Lxmanwha',
    '/storage/3735-3035/Download/Truyen/static/damconuong',
    '/storage/3735-3035/Download/Truyen/static/Sayhentai',
    '/storage/3735-3035/Download/Truyen/static/luottruyen6',
    '/storage/emulated/0/Download/bi',
    '/storage/emulated/0/Download/truyenqq',
    '/storage/emulated/0/Download/dextruyen',
]
ARCHIVE_EXTS = ('.zip', '.cbz', '.rar', '.cbr', '.7z')

# ══════════════════════════════════════════════════════════════════════════
#  MÀU + LOG
# ══════════════════════════════════════════════════════════════════════════
B="\033[1m"; R="\033[0m"
GREEN="\033[92m"; CYAN="\033[96m"; YELLOW="\033[93m"
RED="\033[91m";   MAGENTA="\033[95m"; DIM="\033[2m"; BLUE="\033[94m"

def _ts(): return datetime.now().strftime("%H:%M:%S")
def log_ok  (m): print(f"  {DIM}{_ts()}{R} {GREEN}✔{R}  {m}", flush=True)
def log_warn(m): print(f"  {DIM}{_ts()}{R} {YELLOW}⚠{R}  {m}", flush=True)
def log_err (m): print(f"  {DIM}{_ts()}{R} {RED}✖{R}  {m}", flush=True)
def log_info(m): print(f"  {DIM}{_ts()}{R} {CYAN}→{R}  {m}", flush=True)
def log_heal(m): print(f"  {DIM}{_ts()}{R} {MAGENTA}⟳{R}  {m}", flush=True)
def log_fast(m): print(f"  {DIM}{_ts()}{R} {B}{GREEN}⚡{R}  {m}", flush=True)
def log_phase(n,m): print(f"  {DIM}{_ts()}{R} {B}{BLUE}[P{n}]{R} {m}", flush=True)

# ══════════════════════════════════════════════════════════════════════════
#  TRẠNG THÁI
# ══════════════════════════════════════════════════════════════════════════
_lock          = threading.Lock()
_procs         = []
_stopping      = False
_pause_event   = threading.Event()
_resume_flag   = {'action': None}
_flask_ready   = threading.Event()
_flask_crashes = 0
_zrok_crashes  = 0
_last_stable_t = time.time()   # thời điểm ổn định cuối cùng (reset crash counter)
_pool          = ThreadPoolExecutor(max_workers=PREWARM_WORKERS)

# ══════════════════════════════════════════════════════════════════════════
#  HTTP PERSISTENT CONNECTION
#  Tái dùng TCP socket thay vì tạo mới mỗi request → giảm latency
# ══════════════════════════════════════════════════════════════════════════

_http_conn     = None
_http_conn_lock= threading.Lock()

def _get_conn():
    """Trả về HTTPConnection tái dùng. Tạo mới nếu bị ngắt."""
    global _http_conn
    with _http_conn_lock:
        if _http_conn is None:
            c = HTTPConnection("127.0.0.1", APP_PORT, timeout=8)
            c.connect()
            _http_conn = c
        return _http_conn

def _reset_conn():
    global _http_conn
    with _http_conn_lock:
        try:
            if _http_conn: _http_conn.close()
        except Exception: pass
        _http_conn = None

def _http_get(url, timeout=5):
    """GET nhanh. Fallback urllib nếu persistent conn lỗi."""
    # Dùng urllib.request cho đơn giản và ổn định hơn với persistent conn
    try:
        req = urllib.request.Request(
            url,
            headers={'Connection': 'keep-alive', 'Accept-Encoding': 'gzip'}
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except Exception:
        return None, None

def _http_post(url, data=None, timeout=8):
    """POST JSON. Trả về (status, bytes)."""
    try:
        body = json.dumps(data or {}).encode()
        req  = urllib.request.Request(
            url, data=body,
            headers={'Content-Type': 'application/json', 'Connection': 'keep-alive'},
            method='POST'
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except Exception:
        return None, None

# ══════════════════════════════════════════════════════════════════════════
#  PROCESS MANAGER
# ══════════════════════════════════════════════════════════════════════════

def _kill_proc(p):
    try:
        p.terminate()
        try: p.wait(timeout=3)
        except subprocess.TimeoutExpired: p.kill()
    except Exception: pass

def kill_all():
    global _procs
    with _lock:
        procs, _procs = list(_procs), []
    for p in procs: _kill_proc(p)

def _run_and_watch(cmd, label, on_exit_cb=None):
    global _stopping
    try:
        p = subprocess.Popen(cmd, shell=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, bufsize=1)
        with _lock: _procs.append(p)
        for line in p.stdout:
            if _stopping: break
            line = line.rstrip()
            if not line: continue
            ll = line.lower()
            if any(w in ll for w in ['error','lỗi','fail','traceback','exception']):
                print(f"  {RED}[{label}]{R} {line}", flush=True)
            elif any(w in ll for w in ['running','started','ready','warmup','ok','⚡','ultra','god']):
                print(f"  {GREEN}[{label}]{R} {line}", flush=True)
            elif any(w in ll for w in ['warn','cảnh báo']):
                print(f"  {YELLOW}[{label}]{R} {line}", flush=True)
            else:
                print(f"  {DIM}[{label}]{R} {line}", flush=True)
        rc = p.wait()
        with _lock:
            if p in _procs: _procs.remove(p)
        if on_exit_cb and not _stopping: on_exit_cb(rc)
    except Exception as e:
        if not _stopping:
            log_err(f"[{label}] {e}")
            if on_exit_cb: on_exit_cb(-1)

# ══════════════════════════════════════════════════════════════════════════
#  SMART WAIT — poll 200ms → phát hiện Flask online cực nhanh
# ══════════════════════════════════════════════════════════════════════════

def _wait_flask_ready(timeout=25):
    deadline = time.time() + timeout
    dots = 0
    while time.time() < deadline:
        st, _ = _http_get(PING_URL, timeout=2)
        if st == 200:
            _flask_ready.set()
            return True
        time.sleep(0.2)   # poll 200ms (giảm từ 300ms)
        dots += 1
        if dots % 15 == 0:
            log_info(f"Đang chờ Flask... ({int(time.time()-deadline+timeout)}s)")
    return False

# ══════════════════════════════════════════════════════════════════════════
#  ⚡ PRE-WARMER 3 GIAI ĐOẠN
# ══════════════════════════════════════════════════════════════════════════

def _fetch_comics_list():
    """Lấy danh sách toàn bộ truyện từ /api/comics."""
    st, body = _http_get(COMICS_URL, timeout=15)
    if st != 200 or not body: return []
    try:
        data = json.loads(body)
        lst  = data if isinstance(data, list) else data.get('comics', [])
        return [c for c in lst if c.get('real_name') or c.get('name')]
    except Exception:
        return []

def _warm_one_comic(name):
    """Warm 1 truyện: gọi /api/comic/<name> → Flask nạp vào _COMIC_CACHE."""
    if _stopping: return False
    enc = urllib.parse.quote(str(name), safe='')
    st, _ = _http_get(f"{COMIC_ONE_URL}/{enc}", timeout=10)
    return st == 200

def _warm_one_chapters(name):
    """Warm chapter list của 1 truyện → Flask nạp vào _CHAPTER_REFS_CACHE."""
    if _stopping: return
    enc = urllib.parse.quote(str(name), safe='')
    st, body = _http_get(f"{CHAPTERS_URL}/{enc}", timeout=10)
    if st != 200 or not body: return
    try:
        chaps = json.loads(body)
        if not chaps: return
        # Warm chapter MỚI NHẤT (index -1) → đọc truyện ngay lập tức
        latest = chaps[-1]
        enc2   = urllib.parse.quote(str(latest), safe='')
        _http_get(f"{BASE}/api/chapter_refs/{enc}/{enc2}", timeout=10)
    except Exception:
        pass

def _prewarm_all():
    """
    PRE-WARM 3 GIAI ĐOẠN — chạy sau khi Flask ready.

    Phase 1 — Warm comic metadata (song song 12 threads):
              Gọi /api/comic/<name> cho mỗi truyện
              → _COMIC_CACHE đầy → trang chủ / detail = ngay lập tức

    Phase 2 — Warm chapter refs (song song 6 threads):
              Gọi /api/chapters/<name> + warm chapter mới nhất
              → _CHAPTER_REFS_CACHE đầy → chuyển chương = ngay lập tức

    Phase 3 — Trigger cover pre-warm trong app.py:
              Gọi /api/health → app.py biết đây là lần đầu → warm covers
              → _IMAGE_BLOB_CACHE đầy covers → ảnh bìa hiện tức thì
    """
    if _stopping: return
    t_total = time.time()

    # ── Lấy danh sách ──
    log_phase(1, "Đang lấy danh sách truyện...")
    comics = _fetch_comics_list()
    if not comics:
        log_warn("Pre-warmer: danh sách trống (Flask chưa load xong?) — thử lại sau 5s...")
        time.sleep(5)
        comics = _fetch_comics_list()
    if not comics:
        log_warn("Pre-warmer: bỏ qua lần này.")
        return

    names = [c.get('real_name') or c.get('name', '') for c in comics]
    names = [n for n in names if n]
    total = len(names)
    log_phase(1, f"Warm {total} truyện ({PREWARM_WORKERS} threads song song)...")

    # ── Phase 1: Comic metadata ──
    done = [0]
    t1   = time.time()
    lock = threading.Lock()

    def _p1(name):
        if _stopping: return
        _warm_one_comic(name)
        with lock:
            done[0] += 1
            n = done[0]
            if n == 1 or n % max(1, total//5) == 0 or n == total:
                pct = n * 100 // total
                bar = '█' * (pct // 10) + '░' * (10 - pct // 10)
                log_phase(1, f"[{bar}] {n}/{total} ({pct}%)")

    list(_pool.map(_p1, names))
    log_fast(f"Phase 1 hoàn tất trong {time.time()-t1:.1f}s — metadata {total} truyện ✓")

    if _stopping: return

    # ── Phase 2: Chapter refs (6 threads — nhẹ hơn, không áp lực Flask) ──
    log_phase(2, f"Warm chapter refs {total} truyện (6 threads)...")
    t2    = time.time()
    done2 = [0]
    pool2 = ThreadPoolExecutor(max_workers=6)

    def _p2(name):
        if _stopping: return
        _warm_one_chapters(name)
        with lock:
            done2[0] += 1
            n = done2[0]
            if n % max(1, total//4) == 0 or n == total:
                log_phase(2, f"{n}/{total} chapter refs warmed...")

    list(pool2.map(_p2, names))
    pool2.shutdown(wait=False)
    log_fast(f"Phase 2 hoàn tất trong {time.time()-t2:.1f}s — chapter refs ✓")

    if _stopping: return

    # ── Phase 3: Trigger cover pre-warm trong app.py ──
    log_phase(3, "Trigger cover pre-warm (ảnh bìa vào blob cache)...")
    # Gọi /api/health → app.py sẽ detect và warm covers nếu cần
    _http_get(HEALTH_URL, timeout=5)
    # Gọi thêm /api/refresh_cache nhẹ để trigger background warmup
    _http_post(f"{BASE}/api/refresh_cache", timeout=8)
    log_fast("Phase 3 xong — covers đang warm trong background ✓")

    elapsed = time.time() - t_total
    log_fast(f"⚡ PRE-WARM HOÀN TẤT trong {elapsed:.1f}s")
    log_fast("Trang chủ / Detail / Reader / Chuyển chương = NGAY LẬP TỨC ⚡")

def _start_prewarm():
    threading.Thread(target=_prewarm_all, daemon=True).start()

# ══════════════════════════════════════════════════════════════════════════
#  📂 FILE WATCHER — phát hiện thêm/xóa DIR + ARCHIVE
# ══════════════════════════════════════════════════════════════════════════

def _get_snapshot():
    """
    Snapshot toàn bộ COMIC_FOLDERS — 2 cấp:
      Cấp 1: comic (thư mục / archive ở top-level)
      Cấp 2: chương bên trong mỗi comic folder
    Phát hiện: thêm/xóa thư mục, archive VÀ thêm/xóa chương trong comic.
    """
    snap = {}
    for folder in COMIC_FOLDERS:
        if not os.path.isdir(folder): continue
        try:
            entries = set()
            for e in os.listdir(folder):
                if e.startswith('.'): continue
                full = os.path.join(folder, e)
                if os.path.isdir(full):
                    entries.add(e)  # comic folder (cấp 1)
                    # ── Scan chương bên trong comic folder (cấp 2) ──
                    try:
                        for ch in os.listdir(full):
                            if ch.startswith('.'): continue
                            ch_full = os.path.join(full, ch)
                            if os.path.isdir(ch_full):
                                entries.add(f"{e}/{ch}")
                            elif ch.lower().endswith(ARCHIVE_EXTS):
                                try:
                                    mt = int(os.path.getmtime(ch_full))
                                    entries.add(f"{e}/{ch}@{mt}")
                                except Exception:
                                    entries.add(f"{e}/{ch}")
                    except Exception:
                        pass
                elif e.lower().endswith(ARCHIVE_EXTS):
                    # Archive comic top-level: track mtime để phát hiện replace
                    try:
                        mt = int(os.path.getmtime(full))
                        entries.add(f"{e}@{mt}")
                    except Exception:
                        entries.add(e)
            snap[folder] = entries
        except Exception:
            snap[folder] = set()
    return snap

def _snap_hash(snap):
    raw = json.dumps({k: sorted(v) for k, v in sorted(snap.items())}, ensure_ascii=False)
    return hashlib.md5(raw.encode()).hexdigest()

def _file_watcher():
    log_info(f"📂 File Watcher khởi động (poll {WATCH_INTERVAL}s | dir + archive)")
    _flask_ready.wait(timeout=35)
    if _stopping: return

    last_snap = _get_snapshot()
    last_hash = _snap_hash(last_snap)

    while not _stopping:
        time.sleep(WATCH_INTERVAL)
        if _stopping: break
        try:
            curr_snap = _get_snapshot()
            curr_hash = _snap_hash(curr_snap)
            if curr_hash == last_hash: continue

            # ── Tính diff (2 cấp: comic + chương) ──
            added, removed = [], []
            chap_updated = set()   # comics có thay đổi chương bên trong

            for folder in set(list(last_snap) + list(curr_snap)):
                old = last_snap.get(folder, set())
                new = curr_snap.get(folder, set())
                for e in new - old:
                    base = e.split('@')[0]
                    if '/' in base:
                        # Cấp 2: chương thêm → ghi nhận tên comic
                        chap_updated.add(base.split('/')[0])
                    else:
                        added.append(base)
                for e in old - new:
                    base = e.split('@')[0]
                    if '/' in base:
                        # Cấp 2: chương xóa → ghi nhận tên comic
                        chap_updated.add(base.split('/')[0])
                    else:
                        removed.append(base)

            if added:
                log_fast(f"📂 +{len(added)} truyện mới: {', '.join(added[:3])}{'...' if len(added)>3 else ''}")
            if removed:
                log_fast(f"📂 -{len(removed)} truyện xóa: {', '.join(removed[:3])}{'...' if len(removed)>3 else ''}")
            if chap_updated:
                log_fast(f"📂 Chương thay đổi trong: {', '.join(list(chap_updated)[:3])}{'...' if len(chap_updated)>3 else ''}")

            # Gọi API refresh (cho thêm/xóa comic)
            st, body = _http_post(REFRESH_URL, timeout=10)
            if st == 200:
                try:
                    info = json.loads(body or b'{}')
                    log_fast(f"Cache refresh! +{info.get('added',0)} -{info.get('removed',0)} ⚡")
                except Exception:
                    log_fast("Cache refresh thành công ⚡")
            else:
                log_warn(f"refresh_cache → {st}")

            # Cập nhật cache ngay cho truyện có chương thêm/xóa
            if chap_updated:
                def _update_chap(names):
                    for n in names:
                        if _stopping: break
                        enc = urllib.parse.quote(str(n), safe='')
                        st2, _ = _http_post(f"{BASE}/api/update_comic/{enc}", timeout=5)
                        if st2 == 200: log_fast(f"⚡ Cập nhật chương '{n}' ✓")
                        else: log_warn(f"update_comic '{n}' → {st2}")
                threading.Thread(target=_update_chap, args=(set(chap_updated),), daemon=True).start()

            # Pre-warm riêng từng truyện MỚI ngay lập tức
            if added:
                def _warm_new(new_names):
                    for n in new_names:
                        if _stopping: break
                        ok = _warm_one_comic(n)
                        if ok: log_fast(f"⚡ '{n}' đã warm vào cache!")
                threading.Thread(target=_warm_new, args=(list(added),), daemon=True).start()

            last_snap = curr_snap
            last_hash = curr_hash

        except Exception as e:
            if not _stopping: log_warn(f"File Watcher: {e}")

# ══════════════════════════════════════════════════════════════════════════
#  💓 HEALTH MONITOR + INTERNET WATCHDOG
# ══════════════════════════════════════════════════════════════════════════

def _health_monitor():
    ok_count  = 0
    bad_count = 0
    last_bad_internet = 0

    while not _stopping:
        time.sleep(PING_EVERY)
        if _stopping: break

        # ── Flask health ──
        st, body = _http_get(HEALTH_URL, timeout=4)
        if st == 200:
            ok_count  += 1
            bad_count  = 0
            # In mỗi 5 lần OK (= 75s)
            if ok_count == 1 or ok_count % 5 == 0:
                try:
                    d = json.loads(body or b'{}')
                    n = d.get('comics', '?')
                    log_ok(f"Online | {n} truyện | {PUBLIC_URL}")
                except Exception:
                    log_ok("Hệ thống bình thường")
        else:
            bad_count += 1
            ok_count   = 0
            if bad_count == 2:
                log_warn("Flask phản hồi chậm — kiểm tra...")
            elif bad_count >= 4:
                log_err(f"Flask không phản hồi {bad_count} lần liên tiếp!")
                # Thử ping đơn giản hơn
                st2, _ = _http_get(PING_URL, timeout=2)
                if st2 != 200:
                    log_err("Flask có thể đã chết — auto-restart sẽ xử lý.")

        # ── Internet watchdog ──
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(3)
            s.connect(("8.8.8.8", 53))
            s.close()
        except OSError:
            now = time.time()
            if now - last_bad_internet > 30:  # cảnh báo tối đa 30s 1 lần
                log_warn("⚠ Mất kết nối internet! zrok tunnel có thể bị ngắt.")
                last_bad_internet = now

# ══════════════════════════════════════════════════════════════════════════
#  🔄 CACHE REFRESH SCHEDULER — giữ cache luôn tươi
# ══════════════════════════════════════════════════════════════════════════

def _cache_refresh_scheduler():
    """
    Mỗi CACHE_REFRESH_SEC giây gọi /api/refresh_cache nhẹ.
    Đảm bảo cache không bao giờ stale → không có delay khi load.
    """
    # Chờ pre-warm xong trước
    time.sleep(60)
    while not _stopping:
        time.sleep(CACHE_REFRESH_SEC)
        if _stopping: break
        try:
            st, _ = _http_post(REFRESH_URL, timeout=8)
            if st == 200:
                log_info("Cache refresh định kỳ ✓")
        except Exception:
            pass

# ══════════════════════════════════════════════════════════════════════════
#  🏓 KEEP-ALIVE — chống zrok sleep + giữ cache nóng
# ══════════════════════════════════════════════════════════════════════════

def _keepalive():
    """
    Ping luân phiên nhiều endpoint mỗi 18s:
      /ping         → zrok không sleep
      /api/health   → giữ health endpoint nóng
      /api/comics   → giữ comics list nóng (mỗi 54s)
    """
    time.sleep(10)
    tick = 0
    endpoints = [PING_URL, PING_URL, HEALTH_URL]  # ratio 2:1
    while not _stopping:
        url = endpoints[tick % len(endpoints)]
        _http_get(url, timeout=3)
        # Mỗi 3 lần (= 54s) warm comics list
        if tick % 3 == 2:
            _http_get(COMICS_URL, timeout=5)
        tick += 1
        time.sleep(18)

# ══════════════════════════════════════════════════════════════════════════
#  AUTO-RESTART + CRASH COUNTER RESET
# ══════════════════════════════════════════════════════════════════════════

def _on_flask_exit(rc):
    global _flask_crashes, _last_stable_t
    if _stopping: return

    # Reset crash counter nếu ổn định > 5 phút
    if time.time() - _last_stable_t > CRASH_RESET_SECS:
        _flask_crashes = 0
        log_info("Crash counter reset (ổn định > 5 phút)")

    _flask_crashes += 1
    log_warn(f"Flask thoát (code={rc}), crash #{_flask_crashes} → restart {RESTART_WAIT}s...")
    if _flask_crashes > MAX_CRASH:
        log_err(f"Flask crash {MAX_CRASH} lần! Kiểm tra app.py. Thử lại sau 30s...")
        time.sleep(30)
        _flask_crashes = 0   # cho thử lại sau khi chờ lâu

    time.sleep(RESTART_WAIT)
    if not _stopping:
        log_heal("Khởi động lại Flask + re-warm cache...")
        _start_flask()
        # Re-warm sau crash: chờ Flask ready rồi warm lại
        def _rewarm_after_crash():
            if _wait_flask_ready(timeout=30):
                log_ok("Flask online lại! Bắt đầu re-warm...")
                _start_prewarm()
        threading.Thread(target=_rewarm_after_crash, daemon=True).start()

def _on_zrok_exit(rc):
    global _zrok_crashes
    if _stopping: return
    _zrok_crashes += 1
    log_warn(f"zrok thoát (code={rc}), crash #{_zrok_crashes} → reconnect {RESTART_WAIT}s...")
    if _zrok_crashes > MAX_CRASH:
        log_err("zrok crash quá nhiều! Chờ 20s rồi thử lại...")
        time.sleep(20)
        _zrok_crashes = 0
    time.sleep(RESTART_WAIT)
    if not _stopping:
        log_heal("Kết nối lại zrok tunnel...")
        _start_zrok()

def _start_flask():
    global _last_stable_t
    _last_stable_t = time.time()
    threading.Thread(target=_run_and_watch,
                     args=(f'"{sys.executable}" "{APP_FILE}"', "Flask", _on_flask_exit),
                     daemon=True).start()

def _start_zrok():
    zrok_bin = _find_zrok() or "zrok"
    threading.Thread(target=_run_and_watch,
                     args=(f'"{zrok_bin}" share reserved {ZROK_NAME}', "zrok", _on_zrok_exit),
                     daemon=True).start()

# ══════════════════════════════════════════════════════════════════════════
#  ZROK SETUP
# ══════════════════════════════════════════════════════════════════════════

def step_enable_zrok():
    env_file = os.path.expanduser("~/.zrok/environment.json")
    if os.path.exists(env_file):
        log_ok("Token zrok đã kích hoạt.")
        return True
    log_info("Đang enable token zrok...")
    ret = subprocess.run(f"zrok enable {ZROK_TOKEN}",
                         shell=True, text=True, capture_output=True)
    if ret.returncode != 0:
        msg = ret.stderr + ret.stdout
        if "already" in msg.lower(): return True
        log_err(f"Enable thất bại:\n{msg}")
        return False
    log_ok("Token zrok kích hoạt thành công.")
    return True

def step_reserve():
    log_info(f"Kiểm tra reserved share '{ZROK_NAME}'...")
    cmd = (f"zrok reserve public --backend-mode proxy "
           f"127.0.0.1:{APP_PORT} --unique-name {ZROK_NAME}")
    ret = subprocess.run(cmd, shell=True, text=True, capture_output=True)
    if ret.returncode != 0:
        msg = ret.stderr + ret.stdout
        if any(w in msg for w in ["409", "already", "exists", "unique"]):
            log_ok(f"Share '{ZROK_NAME}' đã tồn tại — dùng luôn.")
            return True
        log_err(f"Reserve thất bại:\n{msg}")
        return False
    log_ok(f"Đã tạo reserved share: {ZROK_NAME}")
    return True

def _find_zrok():
    """Tìm zrok: check PATH chuẩn + các path phổ biến của Termux."""
    # 1. command -v (dùng được trong bash/sh)
    r = subprocess.run("command -v zrok", shell=True, capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    # 2. Các path cứng Termux
    for p in ["/data/data/com.termux/files/usr/bin/zrok",
              "/data/data/com.termux/files/home/.local/bin/zrok",
              os.path.expanduser("~/.local/bin/zrok"),
              os.path.expanduser("~/bin/zrok")]:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    # 3. which fallback
    r2 = subprocess.run(["which", "zrok"], capture_output=True, text=True)
    if r2.returncode == 0 and r2.stdout.strip():
        return r2.stdout.strip()
    return None

def setup():
    if not _find_zrok():
        log_err("Không tìm thấy 'zrok'. Cài: pkg install zrok")
        return False
    if not step_enable_zrok(): return False
    if not step_reserve():     return False
    return True

# ══════════════════════════════════════════════════════════════════════════
#  BANNER + STATUS
# ══════════════════════════════════════════════════════════════════════════

def print_banner():
    print(f"\n{B}{CYAN}{'═'*58}{R}")
    print(f"{B}{CYAN}   ⚡  WEB TRUYỆN ULTRA GOD — KIRITO2DEV  ⚡{R}")
    print(f"{B}{CYAN}{'═'*58}{R}\n")

def print_running():
    print(f"\n{B}{'═'*58}{R}")
    print(f"{B}{GREEN}  ✔  Web đang chạy — ULTRA GOD MODE!{R}")
    print(f"\n  {B}Link:{R}  {B}{GREEN}{PUBLIC_URL}{R}\n")
    print(f"  {DIM}⚡ Pre-warm 3 phase: metadata → chapters → covers{R}")
    print(f"  {DIM}📂 File Watcher: dir + archive, poll {WATCH_INTERVAL}s{R}")
    print(f"  {DIM}🔄 Auto-restart + re-warm sau crash{R}")
    print(f"  {DIM}⏱ Cache refresh mỗi {CACHE_REFRESH_SEC}s tự động{R}")
    print(f"  {DIM}💓 Health + Internet watchdog mỗi {PING_EVERY}s{R}")
    print(f"  {DIM}🏓 Keep-alive 3 endpoint luân phiên 18s{R}")
    print(f"  {DIM}💡 Crash counter reset sau {CRASH_RESET_SECS//60} phút ổn định{R}")
    print(f"\n  Nhấn {B}Ctrl+C{R} để dừng.\n")
    print(f"{'═'*58}\n", flush=True)

# ══════════════════════════════════════════════════════════════════════════
#  MENU
# ══════════════════════════════════════════════════════════════════════════

def ask_menu():
    print(f"\n{B}{YELLOW}{'─'*44}{R}")
    print(f"{B}{YELLOW}  Bạn muốn làm gì?{R}")
    print(f"  {B}1{R}) ⟳  Khởi động lại toàn bộ")
    print(f"  {B}2{R}) ▶  Tiếp tục (giữ nguyên)")
    print(f"  {B}3{R}) ✖  Thoát hoàn toàn")
    print(f"{B}{YELLOW}{'─'*44}{R}", flush=True)
    while True:
        try:    c = input("  Nhập [1/2/3]: ").strip()
        except (EOFError, KeyboardInterrupt): return 'exit'
        if c == '1': return 'restart'
        if c == '2': return 'continue'
        if c == '3': return 'exit'
        print(f"  {RED}Vui lòng nhập 1, 2 hoặc 3.{R}")

# ══════════════════════════════════════════════════════════════════════════
#  SIGNAL HANDLER
# ══════════════════════════════════════════════════════════════════════════

def signal_handler(sig, frame):
    global _stopping
    print(f"\n{YELLOW}[!] Ctrl+C — Đang tạm dừng...{R}", flush=True)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    kill_all()
    _stopping = True
    action = ask_menu()
    _resume_flag['action'] = action
    signal.signal(signal.SIGINT, signal_handler)
    _pause_event.set()

# ══════════════════════════════════════════════════════════════════════════
#  KHỞI ĐỘNG DỊCH VỤ
# ══════════════════════════════════════════════════════════════════════════

def run_services():
    global _stopping, _flask_crashes, _zrok_crashes
    _stopping      = False
    _flask_crashes = 0
    _zrok_crashes  = 0
    _flask_ready.clear()

    log_info(f"Khởi động Flask (:{APP_PORT}) + zrok SONG SONG...")
    _start_flask()
    _start_zrok()

    log_info("Smart poll — chờ Flask online (poll 200ms)...")
    t0 = time.time()
    if _wait_flask_ready(timeout=25):
        log_ok(f"Flask ONLINE sau {time.time()-t0:.1f}s ⚡")
    else:
        log_warn("Flask chưa phản hồi sau 25s — tiếp tục anyway...")

    # Pre-warm 3 giai đoạn (nền, không block)
    _start_prewarm()
    print_running()

def start_bg_workers():
    threading.Thread(target=_health_monitor,        daemon=True).start()
    threading.Thread(target=_keepalive,             daemon=True).start()
    threading.Thread(target=_file_watcher,          daemon=True).start()
    threading.Thread(target=_cache_refresh_scheduler, daemon=True).start()

# ══════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════

def main():
    print_banner()
    log_info("Kiểm tra môi trường zrok...")
    if not setup(): sys.exit(1)

    signal.signal(signal.SIGINT,  signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    start_bg_workers()
    run_services()

    while True:
        _pause_event.clear()
        try:
            while not _pause_event.is_set():
                time.sleep(0.3)
        except Exception: pass

        action = _resume_flag.get('action', 'exit')
        _resume_flag['action'] = None
        _pause_event.clear()

        if action == 'exit':
            print(f"\n{RED}[✖] Đã thoát. Tạm biệt!{R}\n")
            sys.exit(0)

        elif action == 'restart':
            print(f"\n{CYAN}[⟳] Khởi động lại toàn bộ...{R}\n")
            kill_all()
            time.sleep(1)
            run_services()

        elif action == 'continue':
            print(f"\n{GREEN}[▶] Tiếp tục...{R}")
            st, _ = _http_get(PING_URL, timeout=2)
            if st == 200:
                log_ok("Flask vẫn chạy OK.")
                print_running()
            else:
                log_warn("Flask không phản hồi → restart...")
                kill_all()
                time.sleep(1)
                run_services()


if __name__ == "__main__":
    if not ZROK_NAME or not ZROK_TOKEN:
        raise SystemExit("Cần đặt ZROK_NAME và ZROK_TOKEN trước khi chạy run.py.")
    main()
