import os
import time
import re
import unicodedata
import json
import gzip as _gzip
import zipfile
import mimetypes
import shutil
import hmac
import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, quote as _url_quote
from flask import (Flask, render_template, request, abort,
                   send_file, redirect, url_for, jsonify, send_from_directory, session,
                   Response)
from io import BytesIO
from datetime import timedelta

# Flask-Compress: gzip tự động toàn bộ response (pip install flask-compress)
try:
    from flask_compress import Compress as _FlaskCompress
    _HAS_FLASK_COMPRESS = True
except ImportError:
    _HAS_FLASK_COMPRESS = False

# Cố gắng thêm hỗ trợ 7z
try:
    import py7zr
    HAS_7Z = True
except ImportError:
    HAS_7Z = False

app = Flask(__name__)
app.secret_key = os.environ.get("LX_SECRET_KEY") or os.urandom(32)
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=365)  # phiên đăng nhập giữ lâu, hợp với VIP dài hạn
app.permanent_session_lifetime = timedelta(days=7)

# --- TỐI ƯU TỐC ĐỘ CỰC CAO CHO MOBILE H+/4G/5G ---
app.config['SEND_FILE_MAX_AGE_DEFAULT']   = 2592000  # Cache file tĩnh 30 ngày
app.config['TEMPLATES_AUTO_RELOAD']       = False     # Tắt auto reload
app.config['SESSION_COOKIE_HTTPONLY']     = True
app.config['PROPAGATE_EXCEPTIONS']        = False
app.config['JSON_SORT_KEYS']              = False     # Không sort JSON → nhanh hơn
app.config['JSONIFY_PRETTYPRINT_REGULAR'] = False     # JSON compact → payload nhỏ hơn
app.config['MAX_CONTENT_LENGTH']          = 500 * 1024 * 1024  # Upload tối đa 500MB

# Flask-Compress: gzip tự động tất cả response nếu có thư viện
if _HAS_FLASK_COMPRESS:
    _compress = _FlaskCompress()
    app.config['COMPRESS_MIMETYPES'] = [
        'text/html', 'text/css', 'application/json',
        'application/javascript', 'text/javascript',
        'text/plain', 'application/xml',
    ]
    app.config['COMPRESS_LEVEL']    = 1   # Level 1: NHANH NHẤT (tốt cho H+/4G)
    app.config['COMPRESS_MIN_SIZE'] = 200 # Nén response > 200 bytes
    _compress.init_app(app)
# -----------------------------

# ── CẤU HÌNH ĐƯỜNG DẪN ───────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DANGTRUYEN_FOLDER = '/storage/emulated/0/Download/Truyện/static/dangtruyen'

# ── HỒ SƠ NGƯỜI ĐĂNG / THÀNH VIÊN ĐÓNG GÓP ─────────────────────────────────
INFO_FOLDER    = '/storage/emulated/0/Download/Truyện/info'
PROFILES_JSON  = os.path.join(INFO_FOLDER, 'profiles.json')
_PROFILES_LOCK = threading.Lock()
MAX_PROFILES   = 5   # Giới hạn tối đa hồ sơ mỗi người đăng

SOCIAL_PLATFORMS = {
    'facebook':  {'label': 'Facebook',  'icon': 'fa-brands fa-facebook-f',        'color': '#1877F2'},
    'gmail':     {'label': 'Gmail',     'icon': 'fa-solid fa-envelope',           'color': '#EA4335'},
    'telegram':  {'label': 'Telegram',  'icon': 'fa-brands fa-telegram',          'color': '#26A5E4'},
    'messenger': {'label': 'Messenger', 'icon': 'fa-brands fa-facebook-messenger','color': '#00B2FF'},
    'patreon':   {'label': 'Patreon',   'icon': 'fa-brands fa-patreon',           'color': '#FF424D'},
}

def load_profiles():
    """Đọc toàn bộ hồ sơ thành viên đóng góp từ profiles.json."""
    try:
        if os.path.exists(PROFILES_JSON):
            with open(PROFILES_JSON, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}

def save_profiles(data):
    try:
        os.makedirs(INFO_FOLDER, exist_ok=True)
        with open(PROFILES_JSON, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False

def get_profile(name):
    """Lấy hồ sơ 1 người theo tên (uploader / trans / translator)."""
    if not name:
        return None
    profiles = load_profiles()
    p = profiles.get(name)
    if not p:
        return None
    platform = p.get('platform', '')
    p = dict(p)
    p['platform_info'] = SOCIAL_PLATFORMS.get(platform)
    # Thêm avatar_mtime để template dùng ?v=mtime bust browser cache khi thay ảnh
    avatar = p.get('avatar', '')
    if avatar:
        _ap = os.path.join(INFO_FOLDER, avatar)
        try:
            p['avatar_mtime'] = int(os.path.getmtime(_ap))
        except Exception:
            p['avatar_mtime'] = 0
    else:
        p['avatar_mtime'] = 0
    return p

COMIC_FOLDERS = [
    os.path.join(BASE_DIR, 'static', 'comics'),
    '/storage/emulated/0/Download/Truyện/static/comics',
    DANGTRUYEN_FOLDER,
    # ── SD Card (3735-3035) - Kho Truyện ─────────────────────────────────
    # HV2T
    '/storage/3735-3035/Download/Truyện/Kho Truyện/HV2T/Tiến Hành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/HV2T/Hoàn Thành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/HV2T/Dừng Dịch',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/HV2T/Tạm Dừng',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/HV2T/Không Che',
    # Kho Manhwa
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Kho Manhwa/Tiến Hành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Kho Manhwa/Hoàn Thành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Kho Manhwa/Dừng Dịch',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Kho Manhwa/Tạm Dừng',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Kho Manhwa/Không Che',
    # Manga
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Manga/Tiến Hành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Manga/Hoàn Thành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Manga/Dừng Dịch',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Manga/Tạm Dừng',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Manga/Không Che',
    # Sayhentai
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Sayhentai/Tiến Hành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Sayhentai/Hoàn Thành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Sayhentai/Dừng Dịch',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Sayhentai/Tạm Dừng',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Sayhentai/Không Che',
    # Saymanhwa
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Saymanhwa/Tiến Hành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Saymanhwa/Hoàn Thành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Saymanhwa/Tạm Dừng',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Saymanhwa/Dừng Dịch',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Saymanhwa/Không Che',
    # Truyện Thường
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Truyện Thường/Tiến Hành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Truyện Thường/Hoàn Thành',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Truyện Thường/Dừng Dịch',
    '/storage/3735-3035/Download/Truyện/Kho Truyện/Truyện Thường/Tạm Dừng',
    # ── Internal Storage (emulated/0) ─────────────────────────────────────
    '/storage/emulated/0/Download/bi',
    '/storage/emulated/0/Download/truyenqq',
    '/storage/emulated/0/Download/dextruyen',
]

# ── XÁC THỰC KEY ─────────────────────────────────────────────────────────
API_JSON_PATH = os.environ.get('LX_API_FILE', os.path.join(BASE_DIR, 'api.json'))
_KEY_CACHE     = {'keys': set(), 'ts': 0}
_KEY_CACHE_TTL = 30          # reload mỗi 30s (giảm từ 60 → tránh stale)
_KEY_CACHE_LOCK= threading.Lock()

def get_valid_keys():
    """Trả về set key hợp lệ. Thread-safe, cached 30s."""
    now = time.time()
    with _KEY_CACHE_LOCK:
        if now - _KEY_CACHE['ts'] < _KEY_CACHE_TTL and _KEY_CACHE['keys']:
            return _KEY_CACHE['keys']

    default_keys = set()
    loaded = None
    for path in [API_JSON_PATH, os.path.join(BASE_DIR, 'api.json'), 'api.json']:
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    raw = json.load(f).get('keys', [])
                    if isinstance(raw, list):
                        loaded = set(k.strip().upper() for k in raw if k and k.strip())
                    break
            except Exception:
                pass

    if loaded is None:
        # Tạo file mẫu nếu chưa có
        try:
            os.makedirs(os.path.dirname(API_JSON_PATH), exist_ok=True)
            with open(API_JSON_PATH, 'w', encoding='utf-8') as f:
                json.dump({"keys": list(default_keys)}, f, ensure_ascii=False, indent=2)
        except Exception:
            try:
                with open('api.json', 'w', encoding='utf-8') as f:
                    json.dump({"keys": list(default_keys)}, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        loaded = default_keys

    with _KEY_CACHE_LOCK:
        _KEY_CACHE['keys'] = loaded
        _KEY_CACHE['ts']   = now
    return loaded


@app.route('/api-access')
def api_access_page():
    return render_template('api.html')

# ── HELPER: lấy key từ mọi nguồn (JSON body / form / params / header) ──
def _extract_key_from_request():
    key = ''
    # 1. JSON body — dùng force=True để bỏ qua Content-Type (quan trọng!)
    try:
        jd = request.get_json(force=True, silent=True) or {}
        key = jd.get('key', '') or ''
    except Exception:
        pass
    # 2. Form data
    if not key:
        key = request.form.get('key', '') or ''
    # 3. Query string
    if not key:
        key = request.args.get('key', '') or ''
    # 4. Header X-API-Key
    if not key:
        key = request.headers.get('X-API-Key', '') or ''
    return key.strip()

# ── HELPER: detect HTTPS kể cả qua zrok/nginx proxy ──
def _is_secure_request():
    if request.is_secure:
        return True
    host = request.host or ''
    if 'zrok.io' in host or 'ngrok.io' in host or 'ngrok-free.app' in host:
        return True
    fwd_proto = request.headers.get('X-Forwarded-Proto', '')
    if 'https' in fwd_proto.lower():
        return True
    return False

@app.route('/api/verify-key', methods=['POST', 'GET'])
def verify_key():
    key = _extract_key_from_request()

    # Lấy next url an toàn
    try:
        jd = request.get_json(force=True, silent=True) or {}
        redirect_to = jd.get('next', '') or request.args.get('next', '') or '/'
    except Exception:
        redirect_to = request.args.get('next', '/') or '/'
    if not redirect_to.startswith('/') or '//' in redirect_to:
        redirect_to = '/'

    ip = request.headers.get('X-Forwarded-For', request.remote_addr or '?').split(',')[0].strip()

    if key and key.upper() in get_valid_keys():
        print(f"[KEY-OK] key=[hidden] ip={ip}", flush=True)
        is_secure = _is_secure_request()
        cookie_kw = dict(max_age=30*24*60*60, path='/', httponly=True)
        if is_secure:
            cookie_kw['samesite'] = 'None'
            cookie_kw['secure']   = True
        else:
            cookie_kw['samesite'] = 'Lax'

        # Server set cookie rồi redirect 302 luon
        # Browser: nhan 302 -> luu cookie -> moi gui request tiep theo
        # -> Khong bao gio race condition du xoa cookie bao nhieu lan
        from flask import make_response
        resp = make_response(redirect(redirect_to, 302))
        resp.set_cookie('access_key', key, **cookie_kw)
        resp.headers['X-Auth-Status'] = 'ok'
        return resp

    print(f"[KEY-FAIL] key=[hidden] ip={ip}", flush=True)
    return redirect(url_for('api_access_page') + '?err=1')


# ── CHẾ ĐỘ BẢO TRÌ (MAINTENANCE MODE) ─────────────────────────────────────
MAINTENANCE_JSON_PATH  = os.path.join(BASE_DIR, 'maintenance.json')
_MAINTENANCE_CACHE     = {'data': None, 'ts': 0}
_MAINTENANCE_CACHE_TTL = 30          # reload mỗi 30s — giảm file I/O (maintenance ít thay đổi)
_MAINTENANCE_LOCK      = threading.Lock()

def _load_maintenance():
    """Đọc trạng thái bảo trì từ maintenance.json. Thread-safe, cached 10s."""
    now = time.time()
    with _MAINTENANCE_LOCK:
        if now - _MAINTENANCE_CACHE['ts'] < _MAINTENANCE_CACHE_TTL and _MAINTENANCE_CACHE['data'] is not None:
            return _MAINTENANCE_CACHE['data']

    data = {
        "enabled": False,
        "message": "",
        "progress": 0,
        "duration_seconds": 7200,   # thời gian bảo trì mặc định 2 giờ
        "start_time": None,         # timestamp (giây) khi bắt đầu bảo trì
    }
    for path in [MAINTENANCE_JSON_PATH, os.path.join(BASE_DIR, 'maintenance.json'), 'maintenance.json']:
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        data.update(loaded)
            except Exception:
                pass
            break

    with _MAINTENANCE_LOCK:
        _MAINTENANCE_CACHE['data'] = data
        _MAINTENANCE_CACHE['ts']   = now
    return data

def _save_maintenance():
    """Lưu trạng thái bảo trì xuống maintenance.json (an toàn, ghi file tạm rồi đổi tên)."""
    cache = _load_maintenance()
    with _MAINTENANCE_LOCK:
        try:
            tmp = MAINTENANCE_JSON_PATH + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
            os.replace(tmp, MAINTENANCE_JSON_PATH)
        except Exception:
            pass

def is_maintenance_enabled():
    """True nếu chế độ bảo trì đang được BẬT (đọc trực tiếp từ maintenance.json, ~10s trễ)."""
    return bool(_load_maintenance().get('enabled', False))

def set_maintenance(enabled, message=None, duration_seconds=None, progress=None):
    """BẬT/TẮT chế độ bảo trì và lưu xuống disk ngay lập tức.
    Khi BẬT lần đầu sẽ tự động ghi start_time = now.
    Khi TẮT thì xóa start_time để sẵn sàng cho lần bảo trì kế tiếp."""
    cache = dict(_load_maintenance())
    was_enabled = bool(cache.get('enabled', False))
    cache['enabled'] = bool(enabled)
    if message is not None:
        cache['message'] = message
    if duration_seconds is not None:
        cache['duration_seconds'] = int(duration_seconds)
    if progress is not None:
        cache['progress'] = max(0, min(100, int(progress)))
    now_ts = int(time.time())
    if enabled and (not was_enabled or not cache.get('start_time')):
        cache['start_time'] = now_ts
    if not enabled:
        cache['start_time'] = None
    cache['updated_at'] = now_ts
    with _MAINTENANCE_LOCK:
        _MAINTENANCE_CACHE['data'] = cache
        _MAINTENANCE_CACHE['ts']   = time.time()
    _save_maintenance()
    return cache

# Các đường dẫn KHÔNG bị chuyển hướng dù chế độ bảo trì đang BẬT
MAINTENANCE_EXEMPT_PATHS = {
    '/baotri', '/ping', '/api/health',
}

@app.before_request
def check_maintenance():
    """Nếu bảo trì đang BẬT (set "enabled": true trong maintenance.json)
    → chuyển hướng toàn bộ truy cập sang /baotri, giống 100% cơ chế check_key
    chuyển hướng sang /api-access khi chưa có key hợp lệ."""
    if request.method == 'OPTIONS':
        return '', 204
    if not is_maintenance_enabled():
        return
    if request.path in MAINTENANCE_EXEMPT_PATHS or request.path.startswith('/static/'):
        return
    is_api = (
        request.path.startswith('/api/')
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
    )
    if is_api:
        return jsonify({"error": "maintenance", "maintenance": True,
                         "message": _load_maintenance().get('message', '')}), 503
    return redirect(url_for('baotri'))


_LINK_PREVIEW_BOTS = (
    'facebookexternalhit', 'facebot', 'meta-externalagent',
    'twitterbot', 'discordbot', 'telegrambot', 'whatsapp',
    'slackbot', 'linkedinbot', 'zalo', 'skypeuripreview',
    'vkshare', 'redditbot', 'pinterest', 'line-poker'
)

def _is_preview_bot():
    ua = (request.headers.get('User-Agent', '') or '').lower()
    return any(b in ua for b in _LINK_PREVIEW_BOTS)

@app.before_request
def check_key():
    if request.method == 'OPTIONS':
        return '', 204
    # Bỏ qua các route public
    if (request.path in ('/api-access', '/api/verify-key', '/ping', '/api/health',
                          '/dangtruyen', '/api/dang_login', '/api/dang_logout',
                          '/baotri', '/quanly', '/api/maintenance',
                          '/dangnhap', '/hosocanhan',
                          '/api/register', '/api/login', '/api/verify-user',
                          '/api/admin/vip/grant', '/api/admin/vip/revoke',
                          '/api/admin/vip/status', '/api/admin/vip/comics',
                          '/api/admin/vip/comics/add', '/api/admin/vip/comics/remove',
                          '/api/admin/vip/unlocks', '/api/admin/vip/unlocks/add',
                          '/api/admin/vip/unlocks/remove',
                          '/api/admin/vip/comic_chapters',
                          '/api/admin/find_user')
            or request.path.startswith('/static/')
            or request.path.startswith('/image_stream/')):
        return

    # Cho phép bot xem trước link (Zalo, Facebook, Discord, Telegram...) đọc
    # thẻ og:title/og:image/og:description của trang truyện/chương mà KHÔNG
    # cần key — chúng chỉ đọc phần <head>, không xem được nội dung ảnh trong
    # image_stream nên không phải lỗ hổng bảo mật. Người dùng thật (trình
    # duyệt) vẫn phải nhập key như cũ.
    if (request.path.startswith('/truyen/') or request.path.startswith('/doc/')) and _is_preview_bot():
        return

    # Kiểm tra cookie, rồi header X-API-Key
    key = (request.cookies.get('access_key', '') or '').strip()
    if not key:
        key = (request.headers.get('X-API-Key', '') or '').strip()

    if key and key.upper() in get_valid_keys():
        return  # ✅ đã xác thực

    is_api = (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
        or request.path.startswith('/api/')
    )
    if is_api:
        return jsonify({"error": "unauthorized"}), 401
    # Redirect về trang nhập key, kèm next để quay lại sau khi xác thực
    next_url = request.path
    return redirect(url_for('api_access_page') + (f'?next={next_url}' if next_url != '/' else ''))


# ── CACHE HỆ THỐNG ───────────────────────────────────────────────────────
_COMIC_CACHE        = {}
_ARCHIVE_LIST_CACHE = {}
_CHAPTER_REFS_CACHE = {}
_CHAPTER_REFS_LOCK  = threading.Lock()
_IMAGE_BLOB_CACHE   = {}
_IMAGE_BLOB_LOCK    = threading.Lock()   # ← lock tránh race condition khi nhiều người đọc cùng lúc
_IMAGE_BLOB_MAX     = 20 * 1024 * 1024  # 20 MB per ảnh tối đa
_IMAGE_BLOB_LIMIT   = 3000              # cache nhiều ảnh hơn trong RAM → ít đọc disk/zip hơn



CACHE_TIME     = 60    # 60s — watchdog đã lo phát hiện thay đổi, cache lâu hơn giảm I/O
CHAP_REFS_TTL  = 600   # 10 phút — chapter refs hiếm khi thay đổi trong lúc đọc

# ── LƯỢT XEM (VIEW COUNTER) ──────────────────────────────────────────────
# Mỗi tài khoản chỉ tính 1 lượt xem / truyện (vĩnh viễn — đọc lại không tính
# thêm). Khách chưa đăng nhập không được tính vào lượt xem.
VIEWS_JSON_PATH = os.path.join(BASE_DIR, 'views.json')
_VIEWS_LOCK     = threading.Lock()
_VIEWS_CACHE    = None   # dict: real_name -> set(uid đã tính lượt xem)
_VIEWS_DIRTY    = False

def _load_views():
    """Load views.json vào RAM (chỉ 1 lần)."""
    global _VIEWS_CACHE
    if _VIEWS_CACHE is not None:
        return _VIEWS_CACHE
    with _VIEWS_LOCK:
        if _VIEWS_CACHE is not None:
            return _VIEWS_CACHE
        data = {}
        if os.path.exists(VIEWS_JSON_PATH):
            try:
                with open(VIEWS_JSON_PATH, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        # Chỉ nạp định dạng mới (list uid) — dữ liệu cũ (số nguyên,
                        # đếm mọi lượt xem kể cả khách/đọc lại) không tương thích
                        # về mặt ý nghĩa nên bỏ qua, coi như bắt đầu đếm lại từ 0.
                        data = {k: set(v) for k, v in loaded.items() if isinstance(v, list)}
            except Exception:
                pass
        _VIEWS_CACHE = data
        return _VIEWS_CACHE

def _save_views():
    """Lưu views.json xuống disk (gọi từ background thread)."""
    cache = _load_views()
    with _VIEWS_LOCK:
        try:
            serializable = {k: sorted(v) for k, v in cache.items()}
            tmp = VIEWS_JSON_PATH + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(serializable, f, ensure_ascii=False)
            os.replace(tmp, VIEWS_JSON_PATH)
        except Exception:
            pass

def register_view(name, uid):
    """Ghi nhận 1 lượt xem của tài khoản `uid` cho truyện `name`.
    Mỗi uid chỉ tính 1 lần/truyện, vĩnh viễn. Trả về (count, counted_now)."""
    global _VIEWS_DIRTY
    cache = _load_views()
    with _VIEWS_LOCK:
        if name not in cache:
            # Gộp nếu trước đây từng lưu theo tên có đuôi archive (vd 'Truyện A.zip')
            for ext in ARCHIVE_EXTS:
                old_key = name + ext
                if old_key in cache:
                    cache[name] = cache.pop(old_key)
                    break
        viewers = cache.setdefault(name, set())
        counted_now = uid not in viewers
        if counted_now:
            viewers.add(uid)
            _VIEWS_DIRTY = True
        return len(viewers), counted_now

def get_view_count(name):
    cache = _load_views()
    with _VIEWS_LOCK:
        if name in cache:
            return len(cache[name])
        # Tên truyền vào có thể là tên gốc kèm đuôi archive (.zip...) trong khi
        # lượt xem đã được gộp về key gọn (không đuôi) — thử cả 2 chiều
        clean = ARCHIVE_EXT_RE.sub('', name).strip()
        if clean != name and clean in cache:
            return len(cache[clean])
        return 0

def _views_save_loop():
    """Lưu views.json mỗi 20s nếu có thay đổi → giảm I/O khi nhiều người xem cùng lúc."""
    global _VIEWS_DIRTY
    while True:
        time.sleep(20)
        if _VIEWS_DIRTY:
            _VIEWS_DIRTY = False
            _save_views()

if not os.path.exists(COMIC_FOLDERS[0]):
    os.makedirs(COMIC_FOLDERS[0])

# ThreadPool dùng chung — 24 workers: đủ xử lý ảnh song song, không GIL contention nặng
_EXECUTOR = ThreadPoolExecutor(max_workers=24)

# ── BACKGROUND CACHE (trái tim của tốc độ) ───────────────────────────────
# _ALL_COMICS_CACHE luôn sẵn trong RAM, refresh ở background
# → request user KHÔNG BAO GIỜ phải chờ đọc file
_ALL_COMICS_CACHE   = []
_ALL_COMICS_TS      = 0.0
_ALL_COMICS_LOCK    = threading.Lock()
_ALL_COMICS_TTL     = 120        # refresh background mỗi 120s — giảm tần suất rebuild tốn CPU
_ALL_COMICS_LOADING = False
_ALL_COMICS_ETAG    = '0'        # ETag cho JSON API — cập nhật mỗi khi cache thay đổi

# ── LIVE VERSION: tăng mỗi khi danh sách truyện thay đổi → đánh thức SSE client
_COMICS_VERSION      = 0
_COMICS_VERSION_COND = threading.Condition(threading.Lock())

def _bump_comics_version():
    """Báo cho mọi client đang mở index: danh sách truyện vừa đổi → fetch ngay (<1s)."""
    global _COMICS_VERSION
    with _COMICS_VERSION_COND:
        _COMICS_VERSION += 1
        _COMICS_VERSION_COND.notify_all()

def _rebuild_all_comics():
    """Đọc toàn bộ thư viện, trả về list đã sort. Chạy ở background thread."""
    # Tập hợp các đường dẫn COMIC_FOLDERS đã chuẩn hóa để phát hiện subfolder tổ chức
    _known_folders = set(os.path.normpath(f) for f in COMIC_FOLDERS)

    # Dùng dict {name: full_path} để:
    #   - Tránh trùng tên khi cùng truyện xuất hiện ở nhiều folder
    #   - Mỗi truyện luôn có đúng full_path → get_actual_path không bị nhầm folder
    name_to_path = {}
    for folder in COMIC_FOLDERS:
        if not os.path.exists(folder):
            continue
        try:
            for entry in os.listdir(folder):
                if not is_valid_comic_entry(entry):
                    continue
                full_path = os.path.join(folder, entry)
                norm_full = os.path.normpath(full_path)

                if os.path.isdir(full_path):
                    # Nếu thư mục con này đã được khai báo trực tiếp trong COMIC_FOLDERS
                    # thì đây là thư mục tổ chức (vd: Không che) → BỎ QUA, để lần lặp
                    # tương ứng trong COMIC_FOLDERS tự quét trực tiếp bên trong nó.
                    if norm_full in _known_folders:
                        continue

                    # Bỏ qua thư mục tổ chức rỗng (không có cover, info.txt, chương)
                    has_cover = any(
                        os.path.exists(os.path.join(full_path, c))
                        for c in ('cover.jpg', 'cover.png', 'cover.webp', 'cover.avif')
                    )
                    has_info  = os.path.exists(os.path.join(full_path, 'info.txt'))
                    has_chap  = False
                    try:
                        for d in os.listdir(full_path):
                            if is_valid_comic_entry(d) and (
                                os.path.isdir(os.path.join(full_path, d)) or is_archive(d)
                            ):
                                has_chap = True
                                break
                    except Exception:
                        pass
                    if not has_cover and not has_info and not has_chap:
                        continue  # Bỏ qua thư mục tổ chức rỗng

                # Ưu tiên path đầu tiên tìm thấy (giữ nguyên thứ tự COMIC_FOLDERS)
                if entry not in name_to_path:
                    name_to_path[entry] = full_path
        except Exception:
            pass

    if not name_to_path:
        return []

    data = []
    futs = {_EXECUTOR.submit(get_comic_data, name): name for name in name_to_path}
    for f in as_completed(futs, timeout=180):
        try:
            r = f.result()
            if r: data.append(r)
        except Exception:
            pass
    data.sort(key=lambda x: x['timestamp'], reverse=True)
    return data

def _schedule_refresh():
    """Chạy rebuild ở background, cập nhật cache sau khi xong."""
    global _ALL_COMICS_LOADING, _ALL_COMICS_CACHE, _ALL_COMICS_TS, _ALL_COMICS_ETAG
    try:
        data = _rebuild_all_comics()
        with _ALL_COMICS_LOCK:
            _ALL_COMICS_CACHE = data
            _ALL_COMICS_TS    = time.time()
            _ALL_COMICS_ETAG  = str(time.time_ns())
        _bump_comics_version()
    finally:
        _ALL_COMICS_LOADING = False

def _instant_remove_comic(name):
    """Xóa 1 truyện khỏi _ALL_COMICS_CACHE NGAY LẬP TỨC (0ms).
    Dùng khi xóa truyện — không cần rebuild toàn bộ."""
    global _ALL_COMICS_ETAG
    display = ARCHIVE_EXT_RE.sub('', name)
    with _ALL_COMICS_LOCK:
        _ALL_COMICS_CACHE[:] = [
            c for c in _ALL_COMICS_CACHE
            if c.get('real_name') != name and c.get('name') != display
        ]
        _ALL_COMICS_ETAG = str(time.time_ns())
    _bump_comics_version()


def _instant_update_comic(name):
    """Rebuild DUY NHẤT 1 truyện rồi cập nhật vào _ALL_COMICS_CACHE (0ms sau khi đọc disk).
    Xóa TOÀN BỘ cache liên quan trước → get_comic_data luôn đọc disk mới nhất."""
    global _ALL_COMICS_ETAG
    # Xóa cache path trước — tránh lookup âm (folder chưa tồn tại lúc tra trước đó)
    # bị giữ 30s khiến truyện mới đăng không vào được index
    invalidate_path_cache(name)
    # Xóa sạch tất cả cache cũ của truyện này TRƯỚC KHI rebuild
    _COMIC_CACHE.pop(name, None)
    for k in list(_ARCHIVE_LIST_CACHE.keys()):
        if name in k: _ARCHIVE_LIST_CACHE.pop(k, None)
    with _CHAPTER_REFS_LOCK:
        stale = [k for k in list(_CHAPTER_REFS_CACHE.keys()) if k.startswith(name + '\0')]
        for k in stale: del _CHAPTER_REFS_CACHE[k]
    for k in list(_IMAGE_BLOB_CACHE.keys()):
        if k.startswith(name + '\0'): _IMAGE_BLOB_CACHE.pop(k, None)
    # Giờ đọc disk → chắc chắn lấy dữ liệu mới nhất
    data    = get_comic_data(name)
    display = ARCHIVE_EXT_RE.sub('', name)
    with _ALL_COMICS_LOCK:
        new_cache = [
            c for c in _ALL_COMICS_CACHE
            if c.get('real_name') != name and c.get('name') != display
        ]
        if data:
            new_cache.append(data)
            new_cache.sort(key=lambda x: x['timestamp'], reverse=True)
        _ALL_COMICS_CACHE[:] = new_cache
        _ALL_COMICS_ETAG = str(time.time_ns())
    _bump_comics_version()


def get_all_comics_cached():
    """Trả về cache ngay lập tức. Nếu stale thì kích hoạt refresh background."""
    global _ALL_COMICS_LOADING
    now = time.time()
    with _ALL_COMICS_LOCK:
        age   = now - _ALL_COMICS_TS
        cache = list(_ALL_COMICS_CACHE)
        stale = age > _ALL_COMICS_TTL
        empty = len(cache) == 0

    if (stale or empty) and not _ALL_COMICS_LOADING:
        _ALL_COMICS_LOADING = True
        threading.Thread(target=_schedule_refresh, daemon=True).start()

    # Lần đầu tiên (empty): block tối đa 1.0s chờ warmup (giảm từ 1.5s)
    if empty:
        for _ in range(4):      # 4 × 250ms = 1s tối đa
            time.sleep(0.25)
            with _ALL_COMICS_LOCK:
                cache = list(_ALL_COMICS_CACHE)
            if cache:
                break

    return cache


# ── GLOBAL HEADERS ───────────────────────────────────────────────────────
@app.after_request
def add_header(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    # Keep-alive giúp tái dụng kết nối TCP → tải nhanh hơn
    response.headers['Connection'] = 'keep-alive'
    response.headers['Keep-Alive'] = 'timeout=60, max=200'
    # Cho phép browser biết response có thể nén
    response.headers.setdefault('Vary', 'Accept-Encoding')
    # Không buffer qua zrok/nginx → stream ngay lập tức
    response.headers['X-Accel-Buffering'] = 'no'

    p = request.path
    if p.startswith('/image_stream'):
        low_p = p.lower()
        qs    = request.query_string.decode('utf-8', errors='replace')
        if 'cover' in low_p:
            # Cover: cache 1 ngày, revalidate khi có ?v= bust
            response.headers['Cache-Control'] = 'public, max-age=86400, must-revalidate'
            response.headers.pop('Pragma', None)
        elif 'v=' in qs:
            # Ảnh chương có ?v=mtime → URL đã unique → cache dài, immutable an toàn
            response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        else:
            # Ảnh chương không có ?v= → must-revalidate để không dùng ảnh cũ
            response.headers['Cache-Control'] = 'public, max-age=3600, must-revalidate'
    elif 'application/json' in response.content_type:
        response.headers['Cache-Control'] = 'private, max-age=30, stale-while-revalidate=120'
        # Gzip thủ công cho JSON nếu không có flask-compress
        if (not _HAS_FLASK_COMPRESS
                and response.status_code == 200
                and not response.is_streamed
                and 'gzip' in request.headers.get('Accept-Encoding', '')):
            data = response.get_data()
            if len(data) > 300:
                cdata = _gzip.compress(data, compresslevel=1)  # level 1: cực nhanh
                if len(cdata) < len(data):
                    response.set_data(cdata)
                    response.headers['Content-Encoding'] = 'gzip'
                    response.headers['Content-Length']   = len(cdata)
    elif 'text/html' in response.content_type:
        # max-age=90: cache 90s; stale-while-revalidate=600: dùng stale ngay, refresh ngầm tới 10 phút
        response.headers['Cache-Control'] = 'private, max-age=90, stale-while-revalidate=600'
    elif 'image' in response.content_type:
        response.cache_control.max_age = 2592000
        response.cache_control.public  = True
    return response


# ── HELPERS ──────────────────────────────────────────────────────────────
ARCHIVE_EXTS    = ('.zip', '.cbz', '.7z')
ARCHIVE_EXT_RE  = re.compile(r'\.(zip|cbz|rar|cbr|7z)$', re.IGNORECASE)

_SLUG_STRIP_RE = re.compile(r'[^a-z0-9]+')
_SLUG_DASH_RE  = re.compile(r'-+')

def slugify(text):
    """Chuyển tên có dấu/khoảng trắng thành slug ASCII gọn cho URL.
    Vd: 'Chương 1' -> 'chuong-1', 'Giáo Hội Tin Là Được' -> 'giao-hoi-tin-la-duoc'."""
    if not text:
        return ''
    text = str(text).replace('Đ', 'D').replace('đ', 'd')
    text = unicodedata.normalize('NFD', text)
    text = ''.join(ch for ch in text if unicodedata.category(ch) != 'Mn')
    text = text.lower()
    text = _SLUG_STRIP_RE.sub('-', text)
    text = _SLUG_DASH_RE.sub('-', text).strip('-')
    return text or 'x'
IMAGE_EXTS      = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif')

_IGNORE_NAMES = {
    '.baka', '.nomedia', '.gitignore', '.git', '.ds_store',
    'thumbs.db', 'desktop.ini', 'cover.jpg', 'cover.png', 'cover.webp', 'cover.avif', 'info.txt',
    'banner.jpg', 'banner.png', 'banner.webp', 'banner.avif'
}

# Phần mở rộng bị bỏ qua (không phải truyện): script, backup, tool, config
_IGNORE_EXTS = (
    '.py', '.pyc', '.js', '.ts', '.html', '.htm', '.css',
    '.bak', '.tmp', '.log', '.json', '.txt', '.xml', '.csv',
    '.sh', '.bat', '.cmd', '.db', '.sqlite',
)

# Tên file cụ thể bị bỏ qua dù có đuôi .zip (tool/script đóng gói)
_IGNORE_ZIP_NAMES = {
    'manga_browser.zip', 'ui.zip', 'tool.zip', 'update.zip',
    'static.zip', 'template.zip', 'assets.zip',
}

def is_valid_comic_entry(name):
    if not name: return False
    if name.startswith('.'): return False
    low = name.lower()
    if low in _IGNORE_NAMES: return False
    # Bỏ qua file script/backup/config (không phải truyện)
    if low.endswith(_IGNORE_EXTS): return False
    # Bỏ qua zip tool/browser đặc biệt theo tên
    if low in _IGNORE_ZIP_NAMES: return False
    return True

def is_archive(filename):
    return str(filename).lower().endswith(ARCHIVE_EXTS)

def is_image_file(filename):
    return str(filename).lower().endswith(IMAGE_EXTS)

_PATH_CACHE      = {}          # {name: (path|None, expires_ts)}
_PATH_CACHE_TTL  = 30          # cache 30s, tránh gọi os.path.exists liên tục
_PATH_CACHE_LOCK = threading.Lock()

def get_actual_path(name):
    """Tìm đường dẫn thực của truyện. Cache 30s để giảm disk I/O."""
    now = time.time()
    with _PATH_CACHE_LOCK:
        if name in _PATH_CACHE:
            cached_path, exp = _PATH_CACHE[name]
            if now < exp:
                return cached_path

    result = None
    for folder in COMIC_FOLDERS:
        if not os.path.exists(folder): continue
        path = os.path.join(folder, name)
        if os.path.exists(path):
            result = path
            break
        for ext in ARCHIVE_EXTS:
            p = path + ext
            if os.path.exists(p):
                result = p
                break
        if result:
            break

    with _PATH_CACHE_LOCK:
        _PATH_CACHE[name] = (result, now + _PATH_CACHE_TTL)
    return result

def invalidate_path_cache(name=None):
    """Xóa cache path khi truyện thay đổi."""
    with _PATH_CACHE_LOCK:
        if name:
            _PATH_CACHE.pop(name, None)
        else:
            _PATH_CACHE.clear()

def resolve_comic_slug(incoming):
    """Nhận vào tên truyện đến từ URL — có thể là tên gốc (còn dấu/khoảng trắng,
    tương thích link cũ) hoặc slug ASCII gọn (vd 'giao-hoi-tin-la-duoc').
    Trả về (real_display_name, is_canonical) — real_display_name dùng để tra
    file thật trên đĩa; is_canonical=True nếu incoming đã đúng là slug chuẩn
    (không cần redirect)."""
    with _ALL_COMICS_LOCK:
        snapshot = list(_ALL_COMICS_CACHE)
    found = None
    for c in snapshot:
        if c.get('name') == incoming or c.get('real_name') == incoming:
            found = c.get('name'); break
    if not found:
        for c in snapshot:
            if slugify(c.get('name', '')) == incoming:
                found = c.get('name'); break
    if not found:
        return None, False
    canonical = slugify(found)
    return found, (incoming == canonical)

def open_archive(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in ['.zip', '.cbz']:   return zipfile.ZipFile(path, 'r')
    if ext == '.7z' and HAS_7Z:   return py7zr.SevenZipFile(path, 'r')
    return None

def list_archive_contents(path):
    """Lấy danh sách file trong archive (có cache theo mtime)."""
    try:
        mtime     = os.path.getmtime(path)
        cache_key = f"{path}_{mtime}"
        if cache_key in _ARCHIVE_LIST_CACHE:
            return _ARCHIVE_LIST_CACHE[cache_key]
        files = []
        ext = path.lower()
        if ext.endswith(('.zip', '.cbz')):
            with zipfile.ZipFile(path, 'r') as z: files = z.namelist()
        elif ext.endswith('.7z') and HAS_7Z:
            with py7zr.SevenZipFile(path, 'r') as s: files = s.getnames()
        _ARCHIVE_LIST_CACHE[cache_key] = files
        return files
    except Exception:
        return []

def get_archive_member_times(path):
    times = {}
    try:
        if path.lower().endswith(('.zip', '.cbz')):
            with zipfile.ZipFile(path, 'r') as z:
                for info in z.infolist():
                    try: times[info.filename] = time.mktime(info.date_time + (0, 0, -1))
                    except Exception: pass
    except Exception: pass
    return times


# ── SẮP XẾP CHƯƠNG ───────────────────────────────────────────────────────
def _parse_chap_num(s):
    m = re.match(r'^(\d+)(?:\.(\d+))?$', s.strip())
    if not m: return (1, 0, 0, 0, 0)
    maj_s = m.group(1); min_s = m.group(2)
    maj_val = int(maj_s)
    maj_lz  = len(maj_s) - len(str(maj_val)) if maj_val > 0 else len(maj_s) - 1
    if min_s is not None:
        min_val = int(min_s)
        min_lz  = len(min_s) - len(str(min_val)) if min_val > 0 else len(min_s) - 1
    else:
        min_val = -1; min_lz = 0
    if maj_val == 0 and maj_lz == 0 and min_s is None: group = -1
    elif maj_lz > 0: group = 0
    else: group = 1
    return (group, maj_val, maj_lz, min_val, min_lz)

def natural_sort_key(text):
    low = str(text).lower()
    low = re.sub(r'\.(zip|cbz|rar|cbr|7z)$', '', low)
    low = re.sub(r'^(?:chương|chuong|chapter|chap)[\s._-]*', '', low).strip()
    tokens = re.split(r'(\d+(?:\.\d+)?|\d+)', low)
    result = []
    for tok in tokens:
        if re.fullmatch(r'\d+(?:\.\d+)?', tok): result.append(_parse_chap_num(tok))
        else: result.append(tok)
    return result

def get_chap_sort_value(filename):
    low = str(filename).lower()
    if 'gallery' in low: return (3, 0, [])
    if 'oneshot' in low: return (2, 0, [])
    # Side Story: nhóm -1 (trên cùng), số đảo ngược để SS5 > SS4 > SS1
    m_ss = re.search(r'side\s*story\s*(\d+)', low)
    if m_ss: return (-1, -int(m_ss.group(1)), [])
    key = natural_sort_key(filename)
    def invert(p):
        if isinstance(p, tuple): return (-p[0], -p[1], -p[2], -p[3], -p[4])
        return p
    return (0, 0, [invert(x) for x in key])

def natural_keys(text):
    return [int(c) if c.isdigit() else c.lower() for c in re.split(r'(\d+)', str(text))]

# Thứ tự ưu tiên định dạng ảnh — số càng cao càng ưu tiên khi trùng tên stem
_IMG_EXT_PRIORITY = {'.avif': 5, '.webp': 4, '.png': 3, '.jpg': 2, '.jpeg': 1, '.gif': 0}

def dedup_image_files(file_list, get_mtime_fn=None):
    """
    Loại bỏ ảnh trùng tên stem (vd: 001.jpg và 001.webp cùng tồn tại).
    Ưu tiên: mtime mới hơn → nếu bằng nhau thì ưu tiên định dạng tốt hơn (webp > jpg).
    """
    best = {}
    for f in file_list:
        stem = os.path.splitext(f)[0].lower()
        ext  = os.path.splitext(f)[1].lower()
        mtime = (get_mtime_fn(f) if get_mtime_fn else None) or 0
        pri   = _IMG_EXT_PRIORITY.get(ext, -1)
        if stem not in best:
            best[stem] = (f, mtime, pri)
        else:
            cur_f, cur_mtime, cur_pri = best[stem]
            if mtime > cur_mtime or (mtime == cur_mtime and pri > cur_pri):
                best[stem] = (f, mtime, pri)
    kept = set(v[0] for v in best.values())
    return [f for f in file_list if f in kept]

CHAPTER_PREFIX_RE = re.compile(r'^(?:chương|chuong|chapter|chap)(?:[\s._-]+|$)', re.IGNORECASE)

def strip_chapter_ext(filename):
    return ARCHIVE_EXT_RE.sub('', str(filename or '')).strip()

def chapter_label_tail(filename):
    clean = strip_chapter_ext(filename)
    clean = re.sub(r'\s+', ' ', clean).strip(' -_')
    clean = CHAPTER_PREFIX_RE.sub('', clean, count=1).strip(' -_')
    return clean or "0"

def format_chapter_name(filename):
    clean = strip_chapter_ext(filename)
    clean = re.sub(r'\s+', ' ', clean).strip(' -_')
    # Side Story: giữ nguyên, KHÔNG thêm "Chương" phía trước
    if re.match(r'^side\s*story', clean, re.IGNORECASE):
        return clean
    # Oneshot / Gallery
    if clean.lower() in ["oneshot", "gallery"]: return clean.capitalize()
    # Nếu đã có prefix "Chương/Chapter/..." thì strip rồi thêm lại
    tail = CHAPTER_PREFIX_RE.sub('', clean, count=1).strip(' -_') or "0"
    if tail.lower() in ["oneshot", "gallery"]: return tail.capitalize()
    if re.match(r'^side\s*story', tail, re.IGNORECASE): return tail
    return f"Chương {tail}"

def public_chapter_id(chap):
    return strip_chapter_ext(chap)


# ── TEMPLATE FILTERS ─────────────────────────────────────────────────────
@app.template_filter('get_num')
def get_num_filter(s):
    if s is None: return "0"
    nums = re.findall(r'\d+(?:\.\d+)?', str(s))
    return nums[-1] if nums else s

@app.template_filter('chapter_name')
def chapter_name_filter(s): return format_chapter_name(s)

@app.template_filter('display_name')
def display_name_filter(s): return ARCHIVE_EXT_RE.sub('', str(s)).strip()

@app.template_filter('chapter_url_id')
def chapter_url_id_filter(s): return public_chapter_id(s)

@app.template_filter('slug')
def slug_filter(s): return slugify(s)

def format_compact_number(n):
    """9000 -> '9k', 1250 -> '1.3k', 1500000 -> '1.5M' (dạng gọn như các web truyện)."""
    try: n = int(n or 0)
    except Exception: return '0'
    if n < 1000: return str(n)
    if n < 1_000_000:
        v = n / 1000
        return (f"{v:.1f}".rstrip('0').rstrip('.') if v < 100 else f"{int(v)}") + 'k'
    v = n / 1_000_000
    return f"{v:.1f}".rstrip('0').rstrip('.') + 'M'

@app.template_filter('compact_num')
def compact_num_filter(n): return format_compact_number(n)

# ── SỐ NGƯỜI THEO DÕI (tim) — đếm từ danh sách theo dõi của các tài khoản ──
_FOLLOW_COUNT_CACHE = {'ts': 0, 'map': {}}
_FOLLOW_COUNT_LOCK  = threading.Lock()

def _rebuild_follow_map():
    counts = {}
    try:
        with _TAIKHOAN_LOCK:
            valid = {str(a.get('uid')) for a in _load_taikhoan()}
    except Exception:
        valid = None
    with _USERDATA_LOCK:
        all_data = _load_userdata()
    for uid, bucket in all_data.items():
        if valid is not None and str(uid) not in valid:
            continue
        raw = (bucket or {}).get('dex_followed')
        if isinstance(raw, str):
            try: raw = json.loads(raw)
            except Exception: raw = []
        if not isinstance(raw, list):
            continue
        for n in {str(x) for x in raw}:
            counts[n] = counts.get(n, 0) + 1
    return counts

def get_follow_count(name):
    now = time.time()
    with _FOLLOW_COUNT_LOCK:
        if now - _FOLLOW_COUNT_CACHE['ts'] > 20:
            _FOLLOW_COUNT_CACHE['map'] = _rebuild_follow_map()
            _FOLLOW_COUNT_CACHE['ts']  = now
        m = _FOLLOW_COUNT_CACHE['map']
    clean = ARCHIVE_EXT_RE.sub('', name).strip()
    return m.get(clean, 0) or m.get(name, 0)

def _invalidate_follow_count():
    with _FOLLOW_COUNT_LOCK:
        _FOLLOW_COUNT_CACHE['ts'] = 0



# ── CHAPTER ENTRIES ───────────────────────────────────────────────────────
def get_chapter_entries(name, comic_path=None):
    comic_path = comic_path or get_actual_path(name)
    if not comic_path: return []

    if os.path.isdir(comic_path):
        try:
            entries = [d for d in os.listdir(comic_path)
                       if (os.path.isdir(os.path.join(comic_path, d)) or is_archive(d))
                       and is_valid_comic_entry(d)]
            entries.sort(key=natural_sort_key)
            return entries
        except Exception: return []

    raw_list    = list_archive_contents(comic_path)
    display_name= ARCHIVE_EXT_RE.sub('', name).strip()
    root_folder = display_name + "/"
    has_root    = any(f.startswith(root_folder) for f in raw_list)
    prefix      = root_folder if has_root else ""
    entries     = set()
    for f in raw_list:
        if prefix:
            if f.startswith(prefix) and f != prefix:
                rel = f[len(prefix):]
                if '/' in rel: entries.add(rel.split('/')[0])
                elif is_archive(rel): entries.add(rel)
        else:
            if '/' in f: entries.add(f.split('/')[0])
            elif is_archive(f): entries.add(f)
    result = [e for e in entries if is_valid_comic_entry(e)]
    result.sort(key=natural_sort_key)
    return result


def resolve_chapter_id(name, requested_chap, comic_path=None, all_chaps=None):
    comic_path = comic_path or get_actual_path(name)
    all_chaps  = all_chaps  or get_chapter_entries(name, comic_path)
    req        = str(requested_chap or '').strip().strip('/')
    req_clean  = public_chapter_id(req).lower()

    for c in all_chaps:
        if c == req: return c
    for c in all_chaps:
        if c.lower() == req.lower(): return c
    for c in all_chaps:
        if public_chapter_id(c).lower() == req_clean: return c
    if not is_archive(req):
        for ext in ARCHIVE_EXTS:
            target = (req + ext).lower()
            for c in all_chaps:
                if c.lower() == target: return c
    # Khớp theo slug (URL gọn dạng 'chuong-1') — cho chương có dấu/khoảng trắng
    req_slug = slugify(req_clean)
    for c in all_chaps:
        if slugify(public_chapter_id(c)) == req_slug: return c
    try:
        for c in all_chaps:
            if natural_sort_key(c) == natural_sort_key(req): return c
    except Exception: pass
    return None


# ── IMAGE REFS ───────────────────────────────────────────────────────────
def list_chapter_image_refs(name, requested_chap):
    comic_path = get_actual_path(name)
    if not comic_path: return None

    all_chaps   = get_chapter_entries(name, comic_path)
    actual_chap = resolve_chapter_id(name, requested_chap, comic_path, all_chaps)
    if not actual_chap: return None

    refs         = []
    display_name = ARCHIVE_EXT_RE.sub('', name).strip()

    if os.path.isdir(comic_path):
        chap_path = os.path.join(comic_path, actual_chap)
        if not os.path.exists(chap_path): return None
        if os.path.isdir(chap_path):
            raw_imgs = sorted([f for f in os.listdir(chap_path) if is_image_file(f)], key=natural_keys)
            def _disk_mtime(fn):
                try: return os.path.getmtime(os.path.join(chap_path, fn))
                except: return 0
            img_files = dedup_image_files(raw_imgs, _disk_mtime)
            refs = [f"{actual_chap}/{f}" for f in img_files]
        elif is_archive(actual_chap):
            ext = os.path.splitext(actual_chap)[1].lower()
            try:
                if ext in ['.zip', '.cbz']:
                    with zipfile.ZipFile(chap_path, 'r') as z:
                        def _zip_mtime(fn, _z=z):
                            try:
                                import time as _time
                                return _time.mktime(_z.getinfo(fn).date_time + (0, 0, -1))
                            except: return 0
                        raw_imgs  = sorted([f for f in z.namelist() if is_image_file(f)], key=natural_keys)
                        img_files = dedup_image_files(raw_imgs, _zip_mtime)
                else:
                    img_files = []
                refs = [f"{actual_chap}/{f}" for f in img_files]
            except Exception: refs = []
    else:
        raw_list    = list_archive_contents(comic_path)
        root_folder = display_name + "/"
        has_root    = any(f.startswith(root_folder) for f in raw_list)
        prefix      = root_folder if has_root else ""
        actual_entry= prefix + actual_chap

        if actual_entry in raw_list and is_archive(actual_chap):
            try:
                data_outer = None
                if comic_path.lower().endswith(('.zip', '.cbz')):
                    with zipfile.ZipFile(comic_path, 'r') as z: data_outer = z.read(actual_entry)
                img_files = []
                if data_outer:
                    buf = BytesIO(data_outer)
                    ext = os.path.splitext(actual_chap)[1].lower()
                    if ext in ['.zip', '.cbz']:
                        with zipfile.ZipFile(buf) as iz:
                            def _iz_mtime(fn, _iz=iz):
                                try:
                                    import time as _time
                                    return _time.mktime(_iz.getinfo(fn).date_time + (0, 0, -1))
                                except: return 0
                            raw_imgs  = sorted([f for f in iz.namelist() if is_image_file(f)], key=natural_keys)
                            img_files = dedup_image_files(raw_imgs, _iz_mtime)
                refs = [f"{actual_chap}/{f}" for f in img_files]
            except Exception: refs = []
        else:
            chap_prefix = actual_entry + '/'
            raw_imgs = sorted([f for f in raw_list if f.startswith(chap_prefix) and is_image_file(f)], key=natural_keys)
            refs = dedup_image_files(raw_imgs)

    return {"comic_path": comic_path, "all_chaps": all_chaps,
            "actual_chap": actual_chap, "refs": refs}


def list_chapter_image_refs_cached(name, requested_chap):
    now = time.time()

    # FIX: Cache key bao gồm mtime nguồn → tự invalidate ngay khi thay file/zip
    def _get_chap_source_mtime(name, requested_chap):
        try:
            comic_path = get_actual_path(name)
            if not comic_path: return 0
            if os.path.isdir(comic_path):
                chap_path = os.path.join(comic_path, requested_chap)
                if os.path.isdir(chap_path):
                    files = [os.path.join(chap_path, f) for f in os.listdir(chap_path) if is_image_file(f)]
                    return int(max((os.path.getmtime(f) for f in files), default=0))
                elif os.path.isfile(chap_path):
                    return int(os.path.getmtime(chap_path))
            else:
                return int(os.path.getmtime(comic_path))
        except Exception:
            return 0

    src_mtime = _get_chap_source_mtime(name, requested_chap)
    cache_key = f"{name}\0{requested_chap}\0{src_mtime}"

    with _CHAPTER_REFS_LOCK:
        if cache_key in _CHAPTER_REFS_CACHE:
            data, ts = _CHAPTER_REFS_CACHE[cache_key]
            if now - ts < CHAP_REFS_TTL: return data

    result = list_chapter_image_refs(name, requested_chap)

    with _CHAPTER_REFS_LOCK:
        if len(_CHAPTER_REFS_CACHE) > 500:
            oldest = sorted(_CHAPTER_REFS_CACHE.items(), key=lambda x: x[1][1])[:100]
            for k, _ in oldest: del _CHAPTER_REFS_CACHE[k]
        if result:
            _CHAPTER_REFS_CACHE[cache_key] = (result, now)
    return result


# ── ĐỌC ẢNH ─────────────────────────────────────────────────────────────
def safe_read_file(base, rel_path):
    full     = os.path.abspath(os.path.join(base, rel_path))
    base_abs = os.path.abspath(base)
    if not full.startswith(base_abs + os.sep): abort(403)
    with open(full, 'rb') as f: return f.read()


def read_image_ref(name, img_ref):
    comic_path = get_actual_path(name)
    if not comic_path: abort(404)

    parts      = img_ref.split('/')
    chap       = parts[0]
    inner_img  = "/".join(parts[1:])
    display_name = ARCHIVE_EXT_RE.sub('', name).strip()
    data = None

    if os.path.isdir(comic_path):
        chap_path = os.path.join(comic_path, chap)
        if os.path.isdir(chap_path):
            data = safe_read_file(chap_path, inner_img)
            mimetype, _ = mimetypes.guess_type(inner_img)
            return data, mimetype or 'image/jpeg'
        if is_archive(chap):
            ext = os.path.splitext(chap)[1].lower()
            if ext in ['.zip', '.cbz']:
                with zipfile.ZipFile(chap_path, 'r') as z: data = z.read(inner_img)
            mimetype, _ = mimetypes.guess_type(inner_img)
            return data, mimetype or 'image/jpeg'
        # Cover nằm thẳng trong folder (cover.jpg/png/webp/avif)
        if is_image_file(chap) and os.path.isfile(chap_path) and not inner_img:
            with open(chap_path, 'rb') as _f: data = _f.read()
            mimetype, _ = mimetypes.guess_type(chap)
            return data, mimetype or 'image/jpeg'
    else:
        raw_list    = list_archive_contents(comic_path)
        if is_archive(chap):
            root_folder = display_name + "/"
            has_root    = any(f.startswith(root_folder) for f in raw_list)
            actual_entry= (root_folder + chap) if has_root else chap
            data_outer  = None
            if comic_path.lower().endswith(('.zip', '.cbz')):
                with zipfile.ZipFile(comic_path, 'r') as z: data_outer = z.read(actual_entry)
            if data_outer:
                buf = BytesIO(data_outer)
                ext = os.path.splitext(chap)[1].lower()
                if ext in ['.zip', '.cbz']:
                    with zipfile.ZipFile(buf) as iz: data = iz.read(inner_img)
                mimetype, _ = mimetypes.guess_type(inner_img)
                return data, mimetype or 'image/jpeg'
        else:
            if comic_path.lower().endswith(('.zip', '.cbz')):
                with zipfile.ZipFile(comic_path, 'r') as z: data = z.read(img_ref)
            mimetype, _ = mimetypes.guess_type(img_ref)
            return data, mimetype or 'image/jpeg'
    abort(404)


def read_image_ref_cached(name, img_ref):
    # FIX TRIỆT ĐỂ: Dùng mtime file ảnh THỰC TẾ cho MỌI ảnh (không chỉ cover).
    # Android không update mtime thư mục khi thay file bên trong → PHẢI dùng mtime file cụ thể.
    # Khi thay ảnh chương: mtime file đổi → cache_key đổi → RAM cache tự vô hiệu ngay.
    mtime_tag = ''
    comic_path = get_actual_path(name)
    if comic_path:
        if os.path.isdir(comic_path):
            # Thư mục truyện: tìm đúng file ảnh trên disk và lấy mtime của nó
            _parts = img_ref.split('/')
            if len(_parts) >= 2:
                # Ảnh trong sub-folder chương: chap/img.jpg
                _full = os.path.join(comic_path, *_parts)
            else:
                # File nằm thẳng trong thư mục truyện (cover, v.v.)
                _full = os.path.join(comic_path, img_ref)
            if os.path.isfile(_full):
                try: mtime_tag = str(int(os.path.getmtime(_full)))
                except: pass
            elif 'cover' in img_ref.lower():
                # Fallback: thử các đuôi cover phổ biến
                for _cn in ('cover.jpg', 'cover.png', 'cover.webp', 'cover.avif'):
                    _cp = os.path.join(comic_path, _cn)
                    if os.path.exists(_cp):
                        try: mtime_tag = str(int(os.path.getmtime(_cp)))
                        except: pass
                        break
        else:
            # Archive (zip/rar): dùng mtime file archive — thay archive = mtime đổi
            try: mtime_tag = str(int(os.path.getmtime(comic_path)))
            except: pass
    cache_key = f"{name}\0{img_ref}\0{mtime_tag}"
    with _IMAGE_BLOB_LOCK:
        if cache_key in _IMAGE_BLOB_CACHE:
            return _IMAGE_BLOB_CACHE[cache_key]
    result = read_image_ref(name, img_ref)
    blob, mime = result
    if blob and len(blob) <= _IMAGE_BLOB_MAX:
        with _IMAGE_BLOB_LOCK:
            # LRU: xóa 80 entry cũ nhất khi đầy
            if len(_IMAGE_BLOB_CACHE) >= _IMAGE_BLOB_LIMIT:
                for k in list(_IMAGE_BLOB_CACHE.keys())[:80]:
                    _IMAGE_BLOB_CACHE.pop(k, None)
            _IMAGE_BLOB_CACHE[cache_key] = result
    return result


# ── DỮ LIỆU TRUYỆN ───────────────────────────────────────────────────────
def get_time_ago(timestamp):
    diff = time.time() - timestamp
    if diff < 60:        return "Vừa xong"
    if diff < 3600:      return f"{int(diff/60)} phút trước"
    if diff < 86400:     return f"{int(diff/3600)} giờ trước"
    if diff < 2592000:   return f"{int(diff/86400)} ngày trước"
    if diff < 31536000:  return f"{int(diff/2592000)} tháng trước"
    return f"{int(diff/31536000)} năm trước"


def get_comic_data(name, fast=False):
    """fast=True: bỏ qua bước đếm lại số chương trên disk khi cache còn hạn —
    dùng cho các trang liệt kê nhiều truyện cùng lúc (lịch sử, theo dõi) nơi
    lệch vài chục giây là chấp nhận được, đổi lại nhanh hơn nhiều lần."""
    now  = time.time()
    path = get_actual_path(name)
    if not path: return None

    is_file = os.path.isfile(path)
    mtime   = os.path.getmtime(path)

    if name in _COMIC_CACHE:
        cached_data, ts, old_mtime = _COMIC_CACHE[name]
        # Với folder truyện: Android KHÔNG update mtime folder khi thêm/xóa chương
        # → phải kiểm tra bằng số chương thực tế trên disk
        if now - ts < CACHE_TIME and old_mtime == mtime:
            if not is_file and not fast:
                # Đếm số chương thực tế trên disk, so với cache
                try:
                    disk_chaps = len([
                        d for d in os.listdir(path)
                        if is_valid_comic_entry(d) and
                        (os.path.isdir(os.path.join(path, d)) or is_archive(d))
                    ])
                    cached_chaps = len(cached_data.get('chaps', []))
                    if disk_chaps == cached_chaps:
                        return cached_data
                    # Số chương khác → bỏ cache, đọc lại
                except Exception:
                    return cached_data
            else:
                return cached_data

    items = []
    info  = {
        "tags": [], "desc": None, "status": None, "uploader": "Dex",
        "trans": None, "author": None, "translator": None,
        "update_status": None, "other_name": None
    }
    has_cover    = False
    display_name = ARCHIVE_EXT_RE.sub('', name).strip()

    def parse_info_content(content):
        # Known single-line keys (không phải description)
        SINGLE_KEYS = {"tags", "status", "trạng thái", "uploader", "trans", "nhóm dịch",
                       "author", "translator", "update", "cập nhật",
                       "othername", "other name", "tên khác"}
        lines = content.split('\n')
        i = 0
        while i < len(lines):
            l = lines[i]
            if ":" not in l:
                i += 1
                continue
            parts_l = l.split(":", 1)
            key = parts_l[0].strip().lower()
            val = parts_l[1].strip()
            i += 1

            if key == "description":
                # Hỗ trợ \n literal (format ghi tự động)
                if '\\n' in val:
                    info['desc'] = val.replace('\\n', '\n')
                else:
                    # Hỗ trợ xuống dòng thật: gộp các dòng tiếp theo
                    # cho đến khi gặp key khác hoặc hết file
                    desc_lines = [val] if val else []
                    while i < len(lines):
                        next_l = lines[i]
                        # Dừng nếu dòng này là một key hợp lệ khác
                        if ":" in next_l:
                            maybe_key = next_l.split(":", 1)[0].strip().lower()
                            if maybe_key in SINGLE_KEYS or maybe_key == "description":
                                break
                        desc_lines.append(next_l)
                        i += 1
                    # Bỏ dòng trắng thừa ở cuối
                    while desc_lines and not desc_lines[-1].strip():
                        desc_lines.pop()
                    info['desc'] = '\n'.join(desc_lines)
            elif key == "tags":                         info['tags']          = [t.strip() for t in val.split(",")]
            elif key in ["status", "trạng thái"]:       info['status']        = val
            elif key == "uploader":                     info['uploader']      = val
            elif key in ["trans", "nhóm dịch"]:         info['trans']         = val
            elif key == "author":                       info['author']        = val
            elif key == "translator":                   info['translator']    = val
            elif key in ["update", "cập nhật"]:         info['update_status'] = val
            elif key in ["othername", "other name", "tên khác"]: info['other_name'] = val

    if is_file:
        raw_list    = list_archive_contents(path)
        info_file   = None
        cover_file  = None
        for f in raw_list:
            low_f = f.lower()
            _base = low_f.rsplit('/', 1)[-1]
            if _base in ('cover.jpg','cover.png','cover.webp','cover.avif') and low_f.count('/') <= 1:
                if cover_file is None:
                    cover_file = f; has_cover = True
            if low_f == 'info.txt' or (low_f.endswith('/info.txt') and low_f.count('/') == 1):
                info_file = f

        if info_file:
            try:
                content = ""
                if path.lower().endswith(('.zip', '.cbz')):
                    with zipfile.ZipFile(path, 'r') as z: content = z.read(info_file).decode('utf-8')
                parse_info_content(content)
            except Exception: pass

        root_folder = display_name + "/"
        has_root    = any(f.startswith(root_folder) for f in raw_list)
        prefix      = root_folder if has_root else ""
        entries     = set()
        for f in raw_list:
            if prefix:
                if f.startswith(prefix) and f != prefix:
                    rel = f[len(prefix):]
                    if '/' in rel:       entries.add(rel.split('/')[0])
                    elif is_archive(rel):entries.add(rel)
            else:
                if '/' in f:        entries.add(f.split('/')[0])
                elif is_archive(f): entries.add(f)
        items = [e for e in entries if is_valid_comic_entry(e)]
    else:
        try:   raw_list = os.listdir(path)
        except: return None

        info_path = os.path.join(path, 'info.txt')
        if os.path.exists(info_path):
            try:
                with open(info_path, 'r', encoding='utf-8') as f:
                    parse_info_content(f.read())
            except Exception: pass

        items     = [d for d in raw_list if (os.path.isdir(os.path.join(path, d)) or is_archive(d)) and is_valid_comic_entry(d)]
        has_cover = any(os.path.exists(os.path.join(path, f)) for f in ('cover.jpg','cover.png','cover.webp','cover.avif'))

        # Thư mục tổ chức (organizational folder) không phải truyện:
        # không có chương nào, không có ảnh bìa, không có info.txt → bỏ qua
        if not items and not has_cover and not os.path.exists(info_path):
            return None

    items.sort(key=get_chap_sort_value)

    if items:
        if is_file:
            latest_time = mtime
        else:
            all_times   = [os.path.getmtime(os.path.join(path, i)) for i in items]
            latest_time = max(all_times) if all_times else mtime

        numeric_items = [i for i in items if get_chap_sort_value(i)[0] == 0]
        latest_chap_id= numeric_items[0] if numeric_items else items[0]
        first_chap    = items[-1]
    else:
        latest_time    = mtime
        first_chap     = None
        latest_chap_id = None

    chaps_list_display = []
    archive_times      = get_archive_member_times(path) if is_file else {}
    prefix             = (display_name + "/") if (is_file and any(
        f.startswith(display_name + "/") for f in list_archive_contents(path)
    )) else ""

    for d in items:
        chap_time = mtime
        if not is_file:
            try: chap_time = os.path.getmtime(os.path.join(path, d))
            except: pass
        else:
            actual_entry = prefix + d if prefix else d
            if actual_entry in archive_times:              chap_time = archive_times[actual_entry]
            elif (actual_entry + '/') in archive_times:    chap_time = archive_times[actual_entry + '/']
            else:
                folder_prefix = actual_entry + '/'
                sub_times = [v for k, v in archive_times.items() if k.startswith(folder_prefix)]
                if sub_times: chap_time = max(sub_times)

        chaps_list_display.append({
            "id": public_chapter_id(d), "real_id": d,
            "name": format_chapter_name(d),
            "time": get_time_ago(chap_time), "timestamp": chap_time
        })

    if chaps_list_display:
        latest_time = max(c['timestamp'] for c in chaps_list_display)

    cover_mtime = 0
    cover_ext   = '.jpg'  # default fallback
    if not is_file:
        for _cn in ('cover.avif','cover.webp','cover.png','cover.jpg'):
            _cp = os.path.join(path, _cn)
            if os.path.exists(_cp):
                try: cover_mtime = int(os.path.getmtime(_cp))
                except: pass
                cover_ext = os.path.splitext(_cn)[1]
                break
    else:
        # Với archive: dùng mtime file zip/rar làm version
        try: cover_mtime = int(mtime)
        except: pass
        # Xác định ext từ cover_file tìm được trong archive
        if cover_file:
            cover_ext = os.path.splitext(cover_file)[1].lower() or '.jpg'

    # ── Banner (ảnh ngang đầu trang chi tiết): banner.jpg/png/webp/avif ──
    has_banner   = False
    banner_ext   = '.jpg'
    banner_mtime = 0
    _BANNER_NAMES = ('banner.avif', 'banner.webp', 'banner.png', 'banner.jpg')
    try:
        if not is_file:
            for _bn in _BANNER_NAMES:
                _bp = os.path.join(path, _bn)
                if os.path.exists(_bp):
                    has_banner = True
                    banner_ext = os.path.splitext(_bn)[1]
                    try: banner_mtime = int(os.path.getmtime(_bp))
                    except Exception: pass
                    break
        else:
            for _f in list_archive_contents(path):
                _low = _f.lower()
                if _low.rsplit('/', 1)[-1] in _BANNER_NAMES and _low.count('/') <= 1:
                    has_banner   = True
                    banner_ext   = os.path.splitext(_low)[1] or '.jpg'
                    banner_mtime = int(mtime)
                    break
    except Exception:
        pass

    result = {
        "name": ARCHIVE_EXT_RE.sub('', name), "real_name": name,
        "has_banner": has_banner, "banner_ext": banner_ext, "banner_mtime": banner_mtime,
        "chaps": chaps_list_display, "tags": info['tags'], "desc": info['desc'],
        "status": info['status'], "uploader": info['uploader'], "trans": info['trans'],
        "author": info['author'], "translator": info['translator'],
        "update_status": info['update_status'], "other_name": info['other_name'],
        "time": get_time_ago(latest_time), "timestamp": latest_time,
        "first": public_chapter_id(first_chap) if first_chap else None,
        "latest_chap": chapter_label_tail(latest_chap_id) if latest_chap_id else "0",
        "has_cover": has_cover, "cover_mtime": cover_mtime, "cover_ext": cover_ext,
        "views": get_view_count(name)
    }
    _COMIC_CACHE[name] = (result, now, mtime)
    return result


# ── ROUTES ───────────────────────────────────────────────────────────────
@app.route('/api/delete_chapter/<name>/<chap>', methods=['DELETE', 'GET'])
def api_delete_chapter(name, chap):
    path = get_actual_path(name)
    if not path or os.path.isfile(path): abort(403)
    all_chaps   = get_chapter_entries(name, path)
    actual_chap = resolve_chapter_id(name, chap, path, all_chaps) or chap
    full_chap   = os.path.join(path, actual_chap)
    if os.path.exists(full_chap):
        try:
            # Bước 1: xóa file trên disk
            if os.path.isdir(full_chap): shutil.rmtree(full_chap)
            else: os.remove(full_chap)
            # Bước 2: xóa TOÀN BỘ cache → _instant_update_comic đọc disk sạch
            _COMIC_CACHE.pop(name, None)
            for k in list(_ARCHIVE_LIST_CACHE.keys()):
                if name in k: _ARCHIVE_LIST_CACHE.pop(k, None)
            with _CHAPTER_REFS_LOCK:
                stale = [k for k in list(_CHAPTER_REFS_CACHE.keys()) if k.startswith(name + '\0')]
                for k in stale: del _CHAPTER_REFS_CACHE[k]
            for k in list(_IMAGE_BLOB_CACHE.keys()):
                if k.startswith(name + '\0'): _IMAGE_BLOB_CACHE.pop(k, None)
            # Bước 3: rebuild cache ngay → xong trước khi response trả về
            _instant_update_comic(name)
            if request.method == 'GET':
                if request.args.get('ref') == 'dangtruyen':
                    return redirect(url_for('dangtruyen') + '?ok=chap_deleted')
                return redirect(url_for('detail', name=name))
            return jsonify({"status": "success"})
        except Exception as e:
            if request.method == 'GET':
                if request.args.get('ref') == 'dangtruyen':
                    return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Lỗi xóa chương: ' + str(e)))
                return redirect(url_for('detail', name=name))
            return jsonify({"status": "error", "message": str(e)}), 500
    return abort(404)


_PUBLIC_PREVIEW_NAMES = ('cover.jpg','cover.png','cover.webp','cover.avif',
                          'banner.jpg','banner.png','banner.webp','banner.avif')

@app.route('/static/comics/<name>/<path:filename>')
def serve_static_outside(name, filename):
    # FIX: Strip ?v=... khỏi filename nếu có
    if '?' in filename:
        filename = filename.split('?')[0]
    # Ảnh bìa/banner vẫn công khai để làm preview; còn lại (ảnh trang trong
    # chương) thì chặn theo đúng chương đó nếu bị khóa VIP với người xem này.
    if filename.lower() not in _PUBLIC_PREVIEW_NAMES:
        _chap_part = filename.split('/', 1)[0]
        if is_chapter_vip_locked(name, public_chapter_id(_chap_part)):
            abort(403)
    base_path = get_actual_path(name)
    if not base_path: abort(404)
    if os.path.isdir(base_path):
        full_path = os.path.join(base_path, filename)
        if not os.path.exists(full_path):
            # Fallback: template request cover.jpg nhưng file thực là png/webp/avif
            _low  = filename.lower()
            _stem = _low.rsplit('.', 1)[0]
            if _low in ('cover.jpg','cover.png','cover.webp','cover.avif',
                        'banner.jpg','banner.png','banner.webp','banner.avif'):
                for _alt in tuple(_stem + _e for _e in ('.jpg','.png','.webp','.avif')):
                    if _alt == _low: continue
                    _ap = os.path.join(base_path, _alt)
                    if os.path.exists(_ap):
                        mimetype, _ = mimetypes.guess_type(_alt)
                        return send_from_directory(base_path, _alt, mimetype=mimetype, conditional=True)
            abort(404)
        # FIX: Thêm ETag theo mtime file thực tế + Cache-Control phù hợp với ?v= bustting
        mimetype, _ = mimetypes.guess_type(filename)
        qs = request.query_string.decode('utf-8', errors='replace')
        if 'v=' in qs:
            # URL có ?v=mtime → unique → cache dài, immutable an toàn
            resp = send_from_directory(base_path, filename, mimetype=mimetype, conditional=True)
            resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            return resp
        else:
            # Không có ?v= → must-revalidate, thêm ETag theo mtime để 304 hiệu quả
            resp = send_from_directory(base_path, filename, mimetype=mimetype, conditional=True)
            try:
                _mtime = int(os.path.getmtime(full_path))
                resp.headers['ETag'] = f'"{_mtime}"'
                resp.headers['Cache-Control'] = 'public, max-age=3600, must-revalidate'
            except Exception:
                pass
            return resp
    else:
        try:
            raw_list     = list_archive_contents(base_path)
            actual_entry = filename
            low_filename = filename.lower()
            if filename not in raw_list:
                for f in raw_list:
                    if f.lower() == low_filename or f.lower().endswith('/' + low_filename):
                        actual_entry = f; break
                # Fallback cover trong archive
                if actual_entry == filename and low_filename in ('cover.jpg','cover.png','cover.webp','cover.avif',
                                                                   'banner.jpg','banner.png','banner.webp','banner.avif'):
                    _stem2 = low_filename.rsplit('.', 1)[0]
                    for _alt in tuple(_stem2 + _e for _e in ('.jpg','.png','.webp','.avif')):
                        if _alt == low_filename: continue
                        for f in raw_list:
                            if f.lower() == _alt or f.lower().endswith('/' + _alt):
                                actual_entry = f; low_filename = _alt; break
                        if actual_entry != filename: break
            data = None
            if base_path.lower().endswith(('.zip', '.cbz')):
                with zipfile.ZipFile(base_path, 'r') as z: data = z.read(actual_entry)
            if data:
                mimetype, _ = mimetypes.guess_type(low_filename)
                return send_file(BytesIO(data), mimetype=mimetype or 'image/jpeg', conditional=True)
        except Exception: pass
    abort(404)


@app.route('/api/search')
def api_search():
    q = request.args.get('q', '').lower()
    if not q: return jsonify([])
    # Tìm từ cache — không đọc disk
    all_comics = get_all_comics_cached()
    results = []
    for data in all_comics:
        name_clean = data['name'].lower()
        other = (data.get('other_name') or '').lower()
        if q not in name_clean and q not in other:
            continue
        sv = str(data.get('status', '')).strip()
        ds = sv if sv in ["Hoàn thành", "Tạm dừng", "Dừng dịch"] else "Đang tiến hành"
        results.append({
            "name": data['name'], "real_name": data['real_name'],
            "latest_chap": data['latest_chap'], "status": ds
        })
        if len(results) >= 8: break
    return jsonify(results)


@app.route('/api/list_comics')
def api_list_comics():
    limit  = 20
    page   = request.args.get('page', 1, type=int)
    if page < 1: page = 1
    data   = get_all_comics_cached()
    total  = len(data)
    start  = (page - 1) * limit

    # ETag: client đã có bản mới nhất → 304 Not Modified, tiết kiệm bandwidth + CPU
    etag = f'"{_ALL_COMICS_ETAG}-p{page}"'
    if request.headers.get('If-None-Match') == etag:
        from flask import make_response as _mr
        return _mr('', 304)

    from flask import make_response as _mr
    resp = _mr(jsonify({
        "comics": _attach_vip_flags(data[start:start+limit]),
        "total_pages": max(1, (total + limit - 1) // limit),
        "page": page,
        "total": total
    }))
    resp.headers['ETag'] = etag
    return resp


@app.route('/api/events')
def api_events():
    """Server-Sent Events: đẩy tín hiệu cho tab index đang mở NGAY khi danh sách
    truyện thay đổi (đăng truyện / upload chương / watchdog phát hiện file mới).
    Client nhận → fetch /api/list_comics liền → hiện < 1s, không chờ poll."""
    def gen():
        with _COMICS_VERSION_COND:
            last = _COMICS_VERSION
        yield f"data: {{\"v\": {last}}}\n\n"
        while True:
            with _COMICS_VERSION_COND:
                _COMICS_VERSION_COND.wait(timeout=25)
                cur = _COMICS_VERSION
            if cur != last:
                last = cur
                yield f"data: {{\"v\": {cur}}}\n\n"
    return Response(gen(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


# ── PROMO IMAGES — phục vụ ảnh header/footer từ Kho Truyện ──────────────────
_KHO_TRUYEN_DIR = os.path.join(BASE_DIR, 'Kho Truyện')

@app.route('/promo/<path:filename>')
def serve_promo(filename):
    """Phục vụ ảnh promo_headerm.webp / promo_footerm.webp từ thư mục Kho Truyện."""
    return send_from_directory(_KHO_TRUYEN_DIR, filename,
                               max_age=86400, conditional=True)


def _attach_vip_flags(comics):
    """Gắn cờ is_vip_comic + vip_marked cho từng chương lên BẢN COPY của
    các item truyện (không đụng vào background cache) để template/API
    hiển thị logo VIP. Chỉ gọi trên slice của trang hiện tại cho nhẹ."""
    out = []
    for c in comics:
        c2 = dict(c)
        nm = c.get('name') or c.get('real_name')
        c2['is_vip_comic'] = is_vip_comic(nm)
        new_chaps = []
        for ch in (c.get('chaps') or [])[:2]:
            ch2 = dict(ch)
            ch2['vip_marked'] = is_chapter_vip_marked(nm, ch.get('id'))
            new_chaps.append(ch2)
        rest = list((c.get('chaps') or [])[2:])
        c2['chaps'] = new_chaps + rest
        out.append(c2)
    return out


@app.route('/')
def index():
    q          = request.args.get('search', '').lower()
    tag        = request.args.get('tag', '')
    status     = request.args.get('status', '')
    author_f   = request.args.get('author', '').strip()
    trans_f    = request.args.get('trans', '').strip()
    translator_f = request.args.get('translator', '').strip()
    p      = request.args.get('page', 1, type=int)
    limit  = 20
    # Lấy từ background cache — không bao giờ block I/O ở đây
    data   = get_all_comics_cached()
    if q:      data = [i for i in data if q in i['name'].lower() or (i['other_name'] and q in i['other_name'].lower())]
    if tag:
        if tag == 'VIP':
            # Tag đặc biệt: lọc truyện VIP (có khóa truyện hoặc khóa chương)
            data = [i for i in data if is_vip_comic(i.get('name') or i.get('real_name'))]
        else:
            data = [i for i in data if tag in i['tags']]
    if author_f:
        data = [i for i in data if i.get('author') and author_f.lower() in i['author'].lower()]
    if trans_f:
        data = [i for i in data if i.get('trans') and
                trans_f.lower() in [g.strip().lower() for g in i['trans'].split(',')]]
    if translator_f:
        data = [i for i in data if i.get('translator') and
                translator_f.lower() in [g.strip().lower() for g in i['translator'].split(',')]]
    if status:
        if status == "Đang tiến hành":
            data = [i for i in data if
                    str(i.get('status', '') or '').strip() not in ['Hoàn thành', 'Tạm dừng', 'Dừng dịch']
                    and not any(t.strip().lower() == 'oneshot' for t in i.get('tags', []))]
        else:
            data = [i for i in data if i['status'] and status.lower() in i['status'].lower()]
    total  = len(data)
    pages  = max(1, (total + limit - 1) // limit)
    start  = (p - 1) * limit
    page_items = _attach_vip_flags(data[start:start+limit])
    return render_template('index.html', comics=page_items,
                           page=p, total=pages, q=q, cur_tag=tag, cur_status=status,
                           cur_author=author_f, cur_trans=trans_f, cur_translator=translator_f)


@app.route('/truyen/<name>')
def detail(name):
    # Chuẩn hóa URL: đưa về slug ASCII gọn (không dấu, không khoảng trắng)
    real_name, is_canonical = resolve_comic_slug(name)
    if real_name is None:
        abort(404)
    if not is_canonical:
        return redirect(url_for('detail', name=slugify(real_name)), code=301)
    name = real_name

    # Bot xem trước link (Zalo/WhatsApp/Discord...) luôn được ép sang bản có
    # ?v=<timestamp> — tránh bị nền tảng cache lại preview cũ vĩnh viễn.
    # Người dùng thật không bị redirect này, không ảnh hưởng tốc độ đọc.
    if 'v' not in request.args and _is_preview_bot():
        return redirect(f"{request.path}?v={int(time.time())}", code=302)

    _vip_entry    = _vip_entry_for(name)
    _user_is_vip  = current_user_is_vip()
    vip_comic_flag = _vip_entry is not None          # để hiện logo, không liên quan khóa/mở
    vip_from_val   = _vip_entry['vip_from'] if _vip_entry else None  # None = khóa cả truyện

    views = get_view_count(name)
    # Ưu tiên background cache — 0ms, không đụng disk
    with _ALL_COMICS_LOCK:
        for c in _ALL_COMICS_CACHE:
            if c.get('name') == name or c.get('real_name') == name:
                c2 = dict(c)
                c2['views'] = views
                c2['follow_count'] = get_follow_count(name)
                uploader = c2.get('uploader') or ''
                c2['uploader_profiles'] = [
                    get_profile(uploader if i == 1 else (uploader + '_' + str(i)))
                    for i in range(1, MAX_PROFILES + 1)
                ]
                # backward compat
                c2['uploader_profile']  = c2['uploader_profiles'][0]
                c2['uploader_profile2'] = c2['uploader_profiles'][1] if len(c2['uploader_profiles']) > 1 else None
                c2['is_vip_comic'] = vip_comic_flag
                c2['vip_from']     = vip_from_val
                c2['user_is_vip']  = _user_is_vip
                c2['vip_unlocked'] = _vip_unlocked_numbers(name)
                return render_template('detail.html', c=c2)
    # Fallback: đọc disk (truyện mới chưa kịp vào cache)
    item = get_comic_data(name)
    if not item: abort(404)
    item = dict(item)
    item['views'] = views
    item['follow_count'] = get_follow_count(name)
    uploader = item.get('uploader') or ''
    item['uploader_profiles'] = [
        get_profile(uploader if i == 1 else (uploader + '_' + str(i)))
        for i in range(1, MAX_PROFILES + 1)
    ]
    item['uploader_profile']  = item['uploader_profiles'][0]
    item['uploader_profile2'] = item['uploader_profiles'][1] if len(item['uploader_profiles']) > 1 else None
    item['is_vip_comic'] = vip_comic_flag
    item['vip_from']     = vip_from_val
    item['user_is_vip']  = _user_is_vip
    item['vip_unlocked'] = _vip_unlocked_numbers(name)
    return render_template('detail.html', c=item)


@app.route('/doc/<name>/<path:chap>')
def reader(name, chap):
    # Chuẩn hóa tên truyện: đưa về slug ASCII gọn (không đụng phần chương —
    # chương giữ nguyên định dạng cũ để không phá lịch sử đọc đã lưu)
    real_name, is_canonical = resolve_comic_slug(name)
    if real_name is None:
        abort(404)
    if not is_canonical:
        return redirect(url_for('reader', name=slugify(real_name), chap=chap), code=301)
    name = real_name

    # Bot xem trước link (Zalo/WhatsApp/Discord...) luôn được ép sang bản có
    # ?v=<timestamp> — tránh bị nền tảng cache lại preview cũ vĩnh viễn.
    # Người dùng thật không bị redirect này, không ảnh hưởng tốc độ đọc.
    if 'v' not in request.args and _is_preview_bot():
        return redirect(f"{request.path}?v={int(time.time())}", code=302)

    data = list_chapter_image_refs_cached(name, chap)
    if not data: return redirect(url_for('detail', name=slugify(name)))

    actual_chap = data['actual_chap']
    chap_public = public_chapter_id(actual_chap)
    chap_slug   = slugify(chap_public)
    if chap != chap_slug:
        return redirect(url_for('reader', name=slugify(name), chap=chap_slug), code=301)

    # Chương này VIP mà tài khoản chưa đủ điều kiện → chặn hẳn, không trả
    # ảnh. Chặn THẬT ở server (dựa vào session, không phải localStorage),
    # nên không có cách nào vòng qua bằng cách gõ thẳng URL. Kiểm tra theo
    # ĐÚNG chương đang mở — truyện có thể free vài chương đầu, VIP từ sau.
    if is_chapter_vip_locked(name, chap_public):
        return redirect(url_for('detail', name=slugify(name)) + '?vip_locked=1')

    all_chaps   = data['all_chaps']
    public_chaps= [public_chapter_id(c) for c in all_chaps]
    # Fix v24: Dùng image_stream / static thay vì protected_image
    comic_path  = data['comic_path']
    refs        = data['refs']
    actual_chap = data['actual_chap']

    # FIX TRIỆT ĐỂ: Tính mtime của thư mục chương (hoặc file archive) để làm ?v=
    # → URL ảnh thay đổi khi file được thay → browser BUỘC phải fetch lại, không dùng cache cũ.
    def _get_chap_mtime(comic_path, actual_chap):
        try:
            if os.path.isdir(comic_path):
                chap_path = os.path.join(comic_path, actual_chap)
                if os.path.isdir(chap_path):
                    # Lấy mtime file mới nhất trong thư mục chương
                    files = [os.path.join(chap_path, f) for f in os.listdir(chap_path) if is_image_file(f)]
                    if files:
                        return str(int(max(os.path.getmtime(f) for f in files)))
                elif os.path.isfile(chap_path):
                    return str(int(os.path.getmtime(chap_path)))
            else:
                return str(int(os.path.getmtime(comic_path)))
        except Exception:
            pass
        return str(int(time.time()))  # fallback: timestamp hiện tại

    chap_ver = _get_chap_mtime(comic_path, actual_chap)

    if os.path.isdir(comic_path) and not is_archive(actual_chap):
        # Thư mục truyện + chapter cũng là thư mục → phục vụ static trực tiếp
        imgs = [f"/static/comics/{name}/{ref}?v={chap_ver}" for ref in refs]
    else:
        # Thư mục truyện nhưng chapter là zip/rar, hoặc truyện là file archive
        # → phải đi qua image_stream để giải nén đúng
        imgs = [f"/image_stream/{name}/{ref}?v={chap_ver}" for ref in refs]

    try:
        curr      = all_chaps.index(actual_chap)
        prev_chap = public_chapter_id(all_chaps[curr-1]) if curr > 0 else None
        next_chap = public_chapter_id(all_chaps[curr+1]) if curr < len(all_chaps)-1 else None
        # ── Prefetch chương trước/sau + 10 ảnh đầu chương hiện tại vào blob cache ──
        def _bg_reader_prefetch():
            # Nạp 15 ảnh đầu chương hiện tại ngay lập tức
            cur_refs = data.get('refs', [])
            futs = []
            for i in range(min(15, len(cur_refs))):
                ck = f"{name}\0{cur_refs[i]}\0"
                if ck not in _IMAGE_BLOB_CACHE:
                    futs.append(_EXECUTOR.submit(read_image_ref_cached, name, cur_refs[i]))
            # Prefetch chapter refs trước/sau song song
            if next_chap: _EXECUTOR.submit(_prefetch_chapter, name, next_chap)
            if prev_chap: _EXECUTOR.submit(_prefetch_chapter, name, prev_chap)
        threading.Thread(target=_bg_reader_prefetch, daemon=True).start()
    except Exception:
        prev_chap = next_chap = None

    # Lấy đúng đuôi file ảnh bìa (jpg/png/webp...) để link preview hiện đúng ảnh
    cover_ext = '.jpg'
    has_cover = False
    with _ALL_COMICS_LOCK:
        for c in _ALL_COMICS_CACHE:
            if c.get('name') == name:
                cover_ext = c.get('cover_ext') or '.jpg'
                has_cover = bool(c.get('has_cover'))
                break

    return render_template('viewer.html', name=name, chap=chap_public,
                           actual_chap=actual_chap, imgs=imgs, cover_ext=cover_ext,
                           has_cover=has_cover,
                           all_c=public_chaps, prev=prev_chap, next=next_chap)


def _prefetch_chapter(name, chap):
    """Prefetch chapter refs vào cache background để chương kế tải ngay lập tức."""
    try:
        list_chapter_image_refs_cached(name, chap)
    except Exception:
        pass

def _prewarm_covers():
    """
    Nạp tất cả cover ảnh vào _IMAGE_BLOB_CACHE.
    Chạy background sau warmup → trang chủ hiện ảnh bìa NGAY LẬP TỨC.
    """
    try:
        comics = get_all_comics_cached()
        loaded = 0
        for c in comics:
            name = c.get('real_name', '')
            if not name or not c.get('has_cover'): continue
            # Dùng read_image_ref_cached (có mtime) để key khớp với các request thực tế
            for cover_ref in ['cover.jpg', 'cover.png', 'cover.webp', 'cover.avif']:
                try:
                    blob, mime = read_image_ref_cached(name, cover_ref)
                    if blob:
                        loaded += 1
                        break
                except Exception:
                    pass
        if loaded:
            print(f"[Cover pre-warm] ⚡ {loaded} cover đã nạp vào RAM", flush=True)
    except Exception:
        pass


@app.route('/image_stream/<name>/<path:img_path>')
def image_stream(name, img_path):
    # FIX: Strip ?v=... khỏi img_path nếu có
    if '?' in img_path:
        img_path = img_path.split('?')[0]
    # Chặn ảnh chương của truyện VIP nếu CHƯƠNG NÀY đang bị khóa với tài
    # khoản đang xem — kiểm tra dựa trên session do server tự ký, không thể
    # né bằng cách gõ URL trực tiếp (khác hẳn chỉ ẩn ở giao diện).
    _chap_part = img_path.split('/', 1)[0]
    if is_chapter_vip_locked(name, public_chapter_id(_chap_part)):
        abort(403)
    # Thử blob cache trước — tránh mở zip lại mỗi request (cache hit = trả về ngay từ RAM)
    # FIX: KHÔNG set Cache-Control cứng immutable ở đây — để after_request xử lý
    # dựa trên ?v= trong URL, đảm bảo ảnh mới luôn được fetch khi thay file.
    try:
        blob, mime = read_image_ref_cached(name, img_path)
        if blob:
            from flask import make_response as _mr
            resp = _mr(blob)
            resp.headers['Content-Type'] = mime or 'image/jpeg'
            return resp
    except Exception:
        pass

    comic_path = get_actual_path(name)
    if not comic_path: abort(404)
    parts = img_path.split('/')
    chap  = parts[0]
    display_name = ARCHIVE_EXT_RE.sub('', name).strip()

    if os.path.isdir(comic_path):
        full_chap_path = os.path.join(comic_path, chap)
        inner_img = "/".join(parts[1:])
        # Cover nằm thẳng trong folder — phục vụ trực tiếp, có fallback định dạng
        if is_image_file(chap) and not inner_img:
            if not os.path.isfile(full_chap_path) and chap.lower() in ('cover.jpg','cover.png','cover.webp','cover.avif'):
                for _alt in ('cover.jpg','cover.png','cover.webp','cover.avif'):
                    _ap = os.path.join(comic_path, _alt)
                    if os.path.exists(_ap):
                        full_chap_path = _ap; chap = _alt; break
            if os.path.isfile(full_chap_path):
                mimetype, _ = mimetypes.guess_type(chap)
                return send_file(full_chap_path, mimetype=mimetype or 'image/jpeg', conditional=True)
            abort(404)
        try:
            data = None
            if chap.lower().endswith(('.zip', '.cbz')):
                with zipfile.ZipFile(full_chap_path, 'r') as z: data = z.read(inner_img)
            if data:
                mimetype, _ = mimetypes.guess_type(inner_img)
                return send_file(BytesIO(data), mimetype=mimetype or 'image/jpeg', conditional=True)
        except Exception as _e:
            print(f"[image_stream] ERR folder+zip: chap={chap!r} inner={inner_img!r} err={_e}", flush=True)
            abort(404)
    else:
        try:
            if is_archive(chap):
                inner_img    = "/".join(parts[1:])
                raw_list     = list_archive_contents(comic_path)
                root_folder  = display_name + "/"
                has_root     = any(f.startswith(root_folder) for f in raw_list)
                actual_entry = (root_folder + chap) if has_root else chap
                data_outer   = None
                if comic_path.lower().endswith(('.zip', '.cbz')):
                    with zipfile.ZipFile(comic_path, 'r') as z: data_outer = z.read(actual_entry)
                if data_outer:
                    buf = BytesIO(data_outer)
                    data_inner = None
                    ext = os.path.splitext(chap)[1].lower()
                    if ext in ['.zip', '.cbz']:
                        with zipfile.ZipFile(buf) as iz: data_inner = iz.read(inner_img)
                    if data_inner:
                        mimetype, _ = mimetypes.guess_type(inner_img)
                        return send_file(BytesIO(data_inner), mimetype=mimetype or 'image/jpeg', conditional=True)
            else:
                data = None
                if comic_path.lower().endswith(('.zip', '.cbz')):
                    with zipfile.ZipFile(comic_path, 'r') as z: data = z.read(img_path)
                if data:
                    mimetype, _ = mimetypes.guess_type(img_path)
                    return send_file(BytesIO(data), mimetype=mimetype or 'image/jpeg', conditional=True)
        except: abort(404)
    return abort(404)


@app.route('/thongbao')
def thongbao(): return render_template('thongbao.html')

@app.route('/api/get_followed_data', methods=['POST'])
def api_followed():
    try:
        names   = request.json.get('names', [])
        # Đọc song song thay vì tuần tự — mỗi truyện phải kiểm tra disk (mtime,
        # đếm số chương...) nên với nhiều truyện trong lịch sử/theo dõi, tuần tự
        # sẽ cộng dồn thời gian chờ rất chậm trên storage Android (FUSE).
        results = list(_EXECUTOR.map(lambda n: get_comic_data(n, fast=True), names))
        result  = [r for r in results if r]
        result.sort(key=lambda x: x['timestamp'], reverse=True)
        return jsonify(result)
    except: return jsonify([]), 400

@app.route('/api/check_notifications', methods=['POST'])
def api_check_notifications():
    try:
        items  = request.json.get('items', [])
        result = []
        for item in items:
            name             = item.get('name')
            baseline_ts      = item.get('baseline_ts', 0)
            seen_chap_ids    = set(item.get('seen_chap_ids', []))   # IDs chương đã biết lúc follow
            data             = get_comic_data(name)
            if not data or not data.get('chaps'): continue

            chaps = data['chaps']

            if seen_chap_ids:
                # So sánh bằng chapter ID: chương mới = chương CHƯA CÓ lúc follow
                new_chaps = [ch for ch in chaps if ch.get('id', '') not in seen_chap_ids]
            else:
                # Fallback: so sánh timestamp (backward compat)
                new_chaps = [ch for ch in chaps if ch.get('timestamp', 0) > baseline_ts]

            if new_chaps:
                latest = new_chaps[0]   # chương mới nhất (chaps đã sort theo số chương)
                result.append({
                    'name': data['name'], 'real_name': data['real_name'],
                    'latest_chap': chapter_label_tail(latest['id']),
                    'latest_chap_id': latest['id'],
                    'latest_chap_name': latest['name'],
                    'time': latest['time'], 'timestamp': latest['timestamp'],
                    'new_count': len(new_chaps)
                })
        result.sort(key=lambda x: x['timestamp'], reverse=True)
        return jsonify(result)
    except Exception as e:
        print(f"[api_check_notifications] Lỗi: {e}", flush=True)
        return jsonify([]), 400

@app.route('/lichsu')
def lichsu(): return render_template('lichsu.html')
@app.route('/theodoi')
def theodoi(): return render_template('theodoi.html')
@app.route('/theloai')
def theloai(): return render_template('theloai.html')

def _get_public_chapter_ids(name):
    """Trả về list public chapter id của truyện (đã sort), None nếu không
    tìm thấy truyện, [] nếu truyện chưa có chương nào."""
    try:
        comic_path = get_actual_path(name)
        if not comic_path: return None
        is_file    = os.path.isfile(comic_path)
        if is_file:
            raw_list     = list_archive_contents(comic_path)
            display_name = os.path.splitext(os.path.basename(comic_path))[0]
            root_folder  = display_name + "/"
            has_root     = any(f.startswith(root_folder) for f in raw_list)
            prefix       = root_folder if has_root else ""
            entries      = set()
            for f in raw_list:
                if prefix:
                    if f.startswith(prefix) and f != prefix:
                        rel = f[len(prefix):]
                        if '/' in rel: entries.add(rel.split('/')[0])
                        elif is_archive(rel): entries.add(rel)
                else:
                    if '/' in f: entries.add(f.split('/')[0])
                    elif is_archive(f): entries.add(f)
            chaps = [e for e in entries if is_valid_comic_entry(e)]
        else:
            items = os.listdir(comic_path)
            chaps = [d for d in items if (os.path.isdir(os.path.join(comic_path, d)) or is_archive(d)) and is_valid_comic_entry(d)]
        chaps.sort(key=natural_sort_key)
        return [public_chapter_id(c) for c in chaps]
    except Exception:
        return []

@app.route('/api/chapters/<name>')
def api_chapters(name):
    ids = _get_public_chapter_ids(name)
    return jsonify(ids if ids is not None else [])

@app.route('/api/all_groups')
def api_all_groups():
    """Trả về toàn bộ nhóm dịch (trans) và người dịch (translator) từ tất cả truyện."""
    group_set = set()
    translator_set = set()
    for c in get_all_comics_cached():
        trans = c.get('trans') or ''
        for g in trans.split(','):
            t = g.strip()
            if t:
                group_set.add(t)
        translator = c.get('translator') or ''
        for g in translator.split(','):
            t = g.strip()
            if t:
                translator_set.add(t)
    all_combined = group_set | translator_set
    return jsonify({
        "groups": sorted(group_set, key=lambda x: x.lower()),
        "translators": sorted(translator_set, key=lambda x: x.lower()),
        "all": sorted(all_combined, key=lambda x: x.lower()),
        "total": len(all_combined)
    })

@app.route('/api/tags')
def api_tags():
    tag_count = {}
    for data in get_all_comics_cached():
        for tag in data.get('tags', []):
            tag = tag.strip()
            if tag: tag_count[tag] = tag_count.get(tag, 0) + 1
    result = [{"tag": k, "count": v} for k, v in sorted(tag_count.items(), key=lambda x: -x[1])]
    # Tag đặc biệt "VIP": đếm số truyện đang trong danh sách VIP để trang
    # Thể loại hiển thị được số lượng (lọc bằng /?tag=VIP).
    vip_n = sum(1 for d in get_all_comics_cached()
                if is_vip_comic(d.get('name') or d.get('real_name')))
    if vip_n:
        result.insert(0, {"tag": "VIP", "count": vip_n})
    return jsonify(result)

@app.route('/api/delete_comic/<name>', methods=['GET', 'DELETE'])
def api_delete_comic(name):
    path = get_actual_path(name)
    if not path: abort(404)
    try:
        if os.path.isdir(path): shutil.rmtree(path)
        else: os.remove(path)
        # ── Xóa tất cả cache liên quan ──
        _COMIC_CACHE.pop(name, None)
        for k in list(_ARCHIVE_LIST_CACHE.keys()):
            if name in k: del _ARCHIVE_LIST_CACHE[k]
        with _CHAPTER_REFS_LOCK:
            stale = [k for k in list(_CHAPTER_REFS_CACHE.keys()) if k.startswith(name + '\0')]
            for k in stale: del _CHAPTER_REFS_CACHE[k]
        for k in list(_IMAGE_BLOB_CACHE.keys()):
            if k.startswith(name + '\0'): del _IMAGE_BLOB_CACHE[k]
        # ── INSTANT: xóa khỏi _ALL_COMICS_CACHE ngay → index phản ánh ngay (0s) ──
        _instant_remove_comic(name)
        if request.method == 'DELETE':
            return jsonify({"status": "success"})
        return redirect(url_for('dangtruyen') + '?ok=deleted')
    except Exception as e:
        if request.method == 'DELETE':
            return jsonify({"status": "error", "message": str(e)}), 500
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Loi xoa: ' + str(e)))

TAIKHOAN_JSON = '/storage/emulated/0/Download/Truyện/đăng ký/taikhoan.json'
_TAIKHOAN_LOCK = threading.Lock()

# ── TRUYỆN VIP: danh sách riêng, không đụng vào info.txt từng truyện ──────
VIP_LIST_JSON  = os.path.join(os.path.dirname(TAIKHOAN_JSON), 'vip_comics.json')
_VIP_LIST_LOCK = threading.Lock()
_VIP_LIST_CACHE = None

def _load_vip_list():
    global _VIP_LIST_CACHE
    with _VIP_LIST_LOCK:
        if _VIP_LIST_CACHE is not None:
            return _VIP_LIST_CACHE
        data = []
        if os.path.exists(VIP_LIST_JSON):
            try:
                with open(VIP_LIST_JSON, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                    if isinstance(loaded, list):
                        data = loaded
            except Exception:
                pass
        _VIP_LIST_CACHE = data
        return data

def _save_vip_list(lst):
    global _VIP_LIST_CACHE
    try:
        os.makedirs(os.path.dirname(VIP_LIST_JSON), exist_ok=True)
        tmp = VIP_LIST_JSON + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(lst, f, ensure_ascii=False, indent=2)
        os.replace(tmp, VIP_LIST_JSON)
        with _VIP_LIST_LOCK:
            _VIP_LIST_CACHE = lst
        return True
    except Exception:
        return False

def _vip_entry_for(name):
    """Trả {'name':.., 'vip_from': N|None} nếu truyện nằm trong danh sách VIP,
    None nếu không. vip_from=None nghĩa là khóa toàn bộ truyện (không có
    chương free); vip_from=N nghĩa là chương >= N mới bị khóa, chương < N
    đọc tự do. Hỗ trợ cả định dạng cũ (chuỗi tên thuần, coi như vip_from=None)."""
    if not name: return None
    clean = ARCHIVE_EXT_RE.sub('', name).strip()
    for e in _load_vip_list():
        if isinstance(e, str):
            if e == name or e == clean:
                return {'name': e, 'vip_from': None}
        elif isinstance(e, dict):
            en = e.get('name', '')
            if en == name or en == clean:
                vf = e.get('vip_from')
                try: vf = float(vf) if vf not in (None, '') else None
                except (TypeError, ValueError): vf = None
                return {'name': en, 'vip_from': vf}
    return None

def is_vip_comic(name):
    """True nếu truyện có trong danh sách VIP (dù có thể vẫn còn chương free
    ở đầu) — dùng để hiện logo VIP, KHÔNG dùng để quyết định khóa/mở."""
    return _vip_entry_for(name) is not None

def _chapter_numeric_value(chap_id):
    m = re.findall(r'\d+(?:\.\d+)?', str(chap_id or ''))
    return float(m[-1]) if m else None

def is_chapter_vip_marked(name, chap_id):
    """True nếu CHƯƠNG CỤ THỂ này thuộc diện VIP (để hiện logo) — bất kể
    người xem là ai, kể cả chính tài khoản VIP vẫn thấy logo này.
    Chương đã được admin 'mở khóa lẻ' (vip_unlocks.json) luôn trả False."""
    entry = _vip_entry_for(name)
    if not entry: return False
    if is_chapter_vip_unlocked(name, chap_id): return False
    if entry['vip_from'] is None: return True
    num = _chapter_numeric_value(chap_id)
    if num is None: return True  # không rõ số chương -> coi là VIP cho an toàn
    return num >= entry['vip_from']


# ── MỞ KHÓA CHƯƠNG LẺ: cho phép admin mở khóa riêng từng chương của truyện
# VIP để người free vẫn đọc được, mà không cần gỡ cả truyện khỏi VIP ──────
# Định dạng vip_unlocks.json: {"Tên Truyện": ["Chương 52", "Chương 53"], ...}
VIP_UNLOCKS_JSON  = os.path.join(os.path.dirname(TAIKHOAN_JSON), 'vip_unlocks.json')
_VIP_UNLOCKS_LOCK = threading.Lock()
_VIP_UNLOCKS_CACHE = None

def _load_vip_unlocks():
    global _VIP_UNLOCKS_CACHE
    with _VIP_UNLOCKS_LOCK:
        if _VIP_UNLOCKS_CACHE is not None:
            return _VIP_UNLOCKS_CACHE
        data = {}
        if os.path.exists(VIP_UNLOCKS_JSON):
            try:
                with open(VIP_UNLOCKS_JSON, 'r', encoding='utf-8') as f:
                    data = json.load(f) or {}
                if not isinstance(data, dict):
                    data = {}
            except Exception:
                data = {}
        _VIP_UNLOCKS_CACHE = data
        return data

def _save_vip_unlocks(data):
    global _VIP_UNLOCKS_CACHE
    try:
        os.makedirs(os.path.dirname(VIP_UNLOCKS_JSON), exist_ok=True)
        tmp = VIP_UNLOCKS_JSON + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, VIP_UNLOCKS_JSON)
        with _VIP_UNLOCKS_LOCK:
            _VIP_UNLOCKS_CACHE = data
        return True
    except Exception:
        return False

def _vip_unlocked_numbers(name):
    """Danh sách SỐ chương đã mở khóa lẻ của 1 truyện (dạng float).
    So khớp tên theo chuẩn hóa (_norm_vip_key) nên không sợ lệch hoa/thường
    hay khoảng trắng do gõ tay."""
    if not name: return []
    want = _norm_vip_key(name)
    data = _load_vip_unlocks()
    for k, v in data.items():
        if _norm_vip_key(k) == want:
            nums = []
            for x in (v or []):
                try:
                    nums.append(float(x))
                except (TypeError, ValueError):
                    # Tương thích bản cũ lưu tên chương ("Chương 52"): tách số ra
                    n = _chapter_numeric_value(x)
                    if n is not None:
                        nums.append(n)
            return nums
    return []

def is_chapter_vip_unlocked(name, chap_id):
    """True nếu chương này đã được admin mở khóa lẻ — ai cũng đọc được,
    không hiện logo VIP, không bị chặn. So sánh theo SỐ chương."""
    if not name or chap_id is None: return False
    n = _chapter_numeric_value(chap_id)
    return n is not None and n in _vip_unlocked_numbers(name)

def is_chapter_vip_locked(name, chap_id):
    """True nếu CHƯƠNG CỤ THỂ này đang bị khóa với người xem HIỆN TẠI (đã
    tính luôn việc tài khoản đang xem có phải VIP hay không)."""
    if current_user_is_vip(): return False
    return is_chapter_vip_marked(name, chap_id)

# ── HẠN VIP TÀI KHOẢN: lưu field 'vip_until' ngay trong taikhoan.json ─────
# vip_until: không có/None -> thường; số (unix timestamp) -> hết hạn lúc đó;
# chuỗi 'forever' -> VIP vĩnh viễn.
VIP_DURATIONS = {
    '1d': 86400, '1w': 7*86400, '1m': 30*86400, '3m': 90*86400,
    '6m': 180*86400, '9m': 270*86400, '1y': 365*86400,
}

def is_account_vip(uid):
    if not uid: return False
    with _TAIKHOAN_LOCK:
        accounts = _load_taikhoan()
    for a in accounts:
        if str(a.get('uid')) == str(uid):
            v = a.get('vip_until')
            if v == 'forever': return True
            try:
                return float(v) > time.time()
            except (TypeError, ValueError):
                return False
    return False

def get_vip_until(uid):
    with _TAIKHOAN_LOCK:
        accounts = _load_taikhoan()
    for a in accounts:
        if str(a.get('uid')) == str(uid):
            return a.get('vip_until')
    return None

def grant_vip(uid, tier):
    """tier: 1 trong VIP_DURATIONS hoặc 'forever'. Cộng dồn nếu đang còn hạn."""
    with _TAIKHOAN_LOCK:
        accounts = _load_taikhoan()
        found = None
        for a in accounts:
            if str(a.get('uid')) == str(uid):
                found = a; break
        if not found:
            return False, 'Không tìm thấy tài khoản'
        if tier == 'forever':
            found['vip_until'] = 'forever'
        else:
            secs = VIP_DURATIONS.get(tier)
            if secs is None:
                return False, 'Gói VIP không hợp lệ'
            cur  = found.get('vip_until')
            base = time.time()
            try:
                if cur not in (None, 'forever') and float(cur) > base:
                    base = float(cur)
            except (TypeError, ValueError):
                pass
            found['vip_until'] = base + secs
        ok = _save_taikhoan(accounts)
        return ok, found.get('vip_until')

def revoke_vip(uid):
    with _TAIKHOAN_LOCK:
        accounts = _load_taikhoan()
        found = None
        for a in accounts:
            if str(a.get('uid')) == str(uid):
                found = a; break
        if not found:
            return False
        found.pop('vip_until', None)
        return _save_taikhoan(accounts)

def current_reader_uid():
    """uid người đang đọc, lấy từ session (cookie server ký, KHÔNG thể giả mạo
    từ phía client) — khác với localStorage chỉ trình duyệt biết."""
    return session.get('reader_uid')

def current_user_is_vip():
    return is_account_vip(current_reader_uid())

def _require_admin():
    """Trả None nếu đúng là tài khoản Quản lý đã đăng nhập; ngược lại trả về
    1 response 403 để route gọi `return`."""
    user = session.get('dex_mgmt_user')
    if not user or user.get('role') != 'Quản lý':
        return jsonify({'ok': False, 'msg': 'Cần đăng nhập tài khoản Quản lý'}), 403
    return None

_TAIKHOAN_CACHE     = {'data': None, 'ts': 0.0}
_TAIKHOAN_CACHE_TTL = 30   # Cache 30s — giảm đọc file trên Termux (I/O chậm)

# Khai báo trước để _save_taikhoan có thể dùng (định nghĩa đầy đủ ở phần api/verify-user bên dưới)
_VERIFY_USER_CACHE     = {}   # uid -> (exists: bool, ts: float)
_VERIFY_USER_CACHE_TTL = 60   # 60s

def _load_taikhoan():
    """Đọc taikhoan.json, có cache 30s trong RAM để giảm I/O trên Termux."""
    now = time.time()
    cached = _TAIKHOAN_CACHE
    if cached['data'] is not None and now - cached['ts'] < _TAIKHOAN_CACHE_TTL:
        return cached['data']
    for path in [TAIKHOAN_JSON]:
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    result = data if isinstance(data, list) else []
                    _TAIKHOAN_CACHE['data'] = result
                    _TAIKHOAN_CACHE['ts']   = now
                    return result
            except Exception:
                pass
    _TAIKHOAN_CACHE['data'] = []
    _TAIKHOAN_CACHE['ts']   = now
    return []

def _save_taikhoan(data):
    try:
        os.makedirs(os.path.dirname(TAIKHOAN_JSON), exist_ok=True)
        tmp = TAIKHOAN_JSON + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TAIKHOAN_JSON)
        # Cập nhật cache ngay sau khi ghi để tránh đọc lại file vừa viết
        _TAIKHOAN_CACHE['data'] = data
        _TAIKHOAN_CACHE['ts']   = time.time()
        # Xóa cache uid-exists để verify-user phản ánh thay đổi ngay lập tức
        _VERIFY_USER_CACHE.clear()
        return True
    except Exception:
        return False

@app.route('/api/register', methods=['POST'])
def api_register():
    try:
        jd       = request.get_json(force=True, silent=True) or {}
        username = (jd.get('username') or '').strip()
        password = (jd.get('password') or '').strip()
        if not username or not password:
            return jsonify({'ok': False, 'msg': 'Thiếu thông tin!'}), 400
        if len(username) < 3:
            return jsonify({'ok': False, 'msg': 'Tên đăng nhập phải ít nhất 3 ký tự!'}), 400
        if len(password) < 4:
            return jsonify({'ok': False, 'msg': 'Mật khẩu phải ít nhất 4 ký tự!'}), 400
        with _TAIKHOAN_LOCK:
            accounts = _load_taikhoan()
            if any(a.get('username') == username for a in accounts):
                return jsonify({'ok': False, 'msg': 'Tên đăng nhập đã tồn tại!'}), 409
            import random
            uid = str(random.randint(1000, 9999))
            # Tránh trùng UID
            existing_uids = {a.get('uid') for a in accounts}
            while uid in existing_uids:
                uid = str(random.randint(1000, 9999))
            new_user = {
                'username':  username,
                'password':  password,
                'uid':       uid,
                'createdAt': int(time.time())
            }
            accounts.append(new_user)
            ok = _save_taikhoan(accounts)
        if not ok:
            return jsonify({'ok': False, 'msg': 'Lỗi ghi file taikhoan.json!'}), 500
        session.permanent   = True
        session['reader_uid'] = uid
        return jsonify({'ok': True, 'uid': uid, 'username': username})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500

@app.route('/api/login', methods=['POST'])
def api_login():
    try:
        jd       = request.get_json(force=True, silent=True) or {}
        username = (jd.get('username') or '').strip()
        password = (jd.get('password') or '').strip()
        if not username or not password:
            return jsonify({'ok': False, 'msg': 'Thiếu thông tin!'}), 400
        with _TAIKHOAN_LOCK:
            accounts = _load_taikhoan()
        found = next((a for a in accounts if a.get('username') == username and a.get('password') == password), None)
        if not found:
            return jsonify({'ok': False, 'msg': 'Sai tên đăng nhập hoặc mật khẩu!'}), 401
        session.permanent     = True
        session['reader_uid'] = found.get('uid', '')
        return jsonify({'ok': True, 'uid': found.get('uid', ''), 'username': found['username']})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500

# ── KIỂM TRA TÀI KHOẢN CÒN TỒN TẠI (dùng để tự động đăng xuất khi bị xóa) ──

# ── QUẢN TRỊ VIP — các route này KHÔNG nằm trong danh sách public của
# check_key(), nên vẫn đòi access_key như mọi route quản trị khác của site.
@app.route('/api/admin/vip/grant', methods=['POST'])
def api_admin_vip_grant():
    _g = _require_admin()
    if _g: return _g
    jd   = request.get_json(force=True, silent=True) or {}
    uid  = str(jd.get('uid') or '').strip()
    tier = str(jd.get('tier') or '').strip()
    if not uid or (tier != 'forever' and tier not in VIP_DURATIONS):
        return jsonify({'ok': False, 'msg': 'uid hoặc tier không hợp lệ. tier: ' +
                         ', '.join(list(VIP_DURATIONS) + ['forever'])}), 400
    ok, result = grant_vip(uid, tier)
    if not ok:
        return jsonify({'ok': False, 'msg': result}), 404
    return jsonify({'ok': True, 'vip_until': result})

@app.route('/api/admin/vip/revoke', methods=['POST'])
def api_admin_vip_revoke():
    _g = _require_admin()
    if _g: return _g
    jd  = request.get_json(force=True, silent=True) or {}
    uid = str(jd.get('uid') or '').strip()
    if not uid:
        return jsonify({'ok': False, 'msg': 'Thiếu uid'}), 400
    ok = revoke_vip(uid)
    return jsonify({'ok': ok})

@app.route('/api/admin/vip/status')
def api_admin_vip_status():
    _g = _require_admin()
    if _g: return _g
    uid = str(request.args.get('uid') or '').strip()
    if not uid:
        return jsonify({'ok': False, 'msg': 'Thiếu uid'}), 400
    v = get_vip_until(uid)
    return jsonify({'ok': True, 'uid': uid, 'vip_until': v, 'is_vip': is_account_vip(uid)})

@app.route('/api/admin/vip/comics', methods=['GET'])
def api_admin_vip_comics_list():
    _g = _require_admin()
    if _g: return _g
    return jsonify({'ok': True, 'comics': _load_vip_list()})

@app.route('/api/admin/vip/comics/add', methods=['POST'])
def api_admin_vip_comics_add():
    # Thêm truyện vào danh sách VIP, hoặc cập nhật vip_from nếu đã có sẵn.
    # vip_from bỏ trống/0/null -> khóa cả truyện; là số N -> chương >= N mới
    # khóa, chương < N vẫn đọc tự do (free vài chương đầu).
    _g = _require_admin()
    if _g: return _g
    jd   = request.get_json(force=True, silent=True) or {}
    name = (jd.get('name') or '').strip()
    if not name:
        return jsonify({'ok': False, 'msg': 'Thiếu tên truyện'}), 400
    clean = ARCHIVE_EXT_RE.sub('', name).strip()
    vip_from_raw = jd.get('vip_from')
    vip_from = None
    if vip_from_raw not in (None, '', 0, '0'):
        try: vip_from = float(vip_from_raw)
        except (TypeError, ValueError): vip_from = None

    lst = _load_vip_list()
    found = False
    for i, e in enumerate(lst):
        en = e if isinstance(e, str) else e.get('name', '')
        if en == clean or en == name:
            lst[i] = {'name': clean, 'vip_from': vip_from}
            found = True
            break
    if not found:
        lst.append({'name': clean, 'vip_from': vip_from})
    ok = _save_vip_list(lst)
    return jsonify({'ok': ok, 'comics': lst})

@app.route('/api/admin/vip/comics/remove', methods=['POST'])
def api_admin_vip_comics_remove():
    _g = _require_admin()
    if _g: return _g
    jd   = request.get_json(force=True, silent=True) or {}
    name = (jd.get('name') or '').strip()
    clean = ARCHIVE_EXT_RE.sub('', name).strip()
    lst = _load_vip_list()
    lst = [e for e in lst if (e if isinstance(e, str) else e.get('name','')) not in (name, clean)]
    ok = _save_vip_list(lst)
    return jsonify({'ok': ok, 'comics': lst})

def _norm_vip_key(s):
    """Chuẩn hóa tên truyện để so sánh key VIP: bỏ đuôi archive, gộp khoảng
    trắng, không phân biệt hoa/thường. Chống lệch tên do gõ tay."""
    s = ARCHIVE_EXT_RE.sub('', str(s or ''))
    s = re.sub(r'\s+', ' ', s).strip().casefold()
    return s

def _resolve_unlock_key(name):
    """Resolve tên admin gõ -> tên chuẩn của truyện (khớp với cache/site).
    Trả về tên chuẩn nếu tìm thấy, ngược lại tên đã dọn dẹp."""
    clean = ARCHIVE_EXT_RE.sub('', str(name or '')).strip()
    if not clean:
        return ''
    try:
        real, _ = resolve_comic_slug(name)
        if real:
            return real
        real2, _ = resolve_comic_slug(clean)
        if real2:
            return real2
    except Exception:
        pass
    return clean

def _parse_range_token(token):
    """'30' -> [30.0]; '30-40' -> [30.0..40.0]; '30,5' -> [30.5]."""
    s = str(token or '').strip().replace(',', '.')
    if not s:
        return None
    parts = [p.strip() for p in s.split('-')]
    if len(parts) > 2 or not parts[0]:
        return None
    def _to_num(p):
        try:
            return float(p)
        except ValueError:
            return _chapter_numeric_value(p)  # phòng khi gõ kèm chữ
    a = _to_num(parts[0])
    if a is None:
        return None
    if len(parts) == 1:
        return [a]
    if not parts[1]:
        return None
    b = _to_num(parts[1])
    if b is None or b < a:
        return None
    step = 1.0 if (float(a).is_integer() and float(b).is_integer()) else 0.5
    out, x = [], float(a)
    while x <= float(b) + 1e-9 and len(out) < 500:
        out.append(round(x, 2))
        x = round(x + step, 2)
    return out or None

def _parse_chapter_spec(raw):
    """Phân tích ô nhập chương của admin, hỗ trợ danh sách + khoảng:
    '30'          -> [30.0]
    '30-40'       -> [30.0, 31.0, ..., 40.0]
    '30; 32; 35'  -> [30.0, 32.0, 35.0]   (chọn nhiều, cách nhau ; hoặc space)
    '28-30; 35'   -> [28.0, 29.0, 30.0, 35.0]
    Trả None nếu không hợp lệ. Tối đa 500 chương/lần."""
    s = str(raw or '').strip()
    if not s:
        return None
    out = []
    for token in re.split(r'[;\s]+', s):
        token = token.strip()
        if not token:
            continue
        nums = _parse_range_token(token)
        if nums is None:
            return None
        out.extend(nums)
    seen = []
    for n in out:
        if n not in seen:
            seen.append(n)
    return sorted(seen)[:500] or None


# ── MỞ KHÓA CHƯƠNG LẺ (cho người free đọc) ──────────────────────────────
@app.route('/api/admin/vip/unlocks', methods=['GET'])
def api_admin_vip_unlocks_list():
    _g = _require_admin()
    if _g: return _g
    return jsonify({'ok': True, 'unlocks': _load_vip_unlocks()})

@app.route('/api/admin/vip/unlocks/add', methods=['POST'])
def api_admin_vip_unlocks_add():
    # Mở khóa 1 chương cụ thể của truyện VIP: chương này ai cũng đọc được,
    # không hiện logo VIP, không bị chặn. Không ảnh hưởng các chương khác.
    _g = _require_admin()
    if _g: return _g
    jd   = request.get_json(force=True, silent=True) or {}
    name = (jd.get('name') or '').strip()
    nums = _parse_chapter_spec(jd.get('chap'))  # '52' -> [52]; '30-40' -> 30..40
    if not name or not nums:
        return jsonify({'ok': False, 'msg': 'Nhập tên truyện và số chương/khoảng chương hợp lệ (vd: 52 hoặc 30-40)'}), 400
    data = _load_vip_unlocks()
    # Resolve về tên chuẩn để key lưu khớp với tên site dùng khi kiểm tra khóa
    resolved = _resolve_unlock_key(name)
    key = None
    for k in data.keys():
        if _norm_vip_key(k) == _norm_vip_key(resolved):
            key = k
            break
    if key is None:
        key = resolved
        data[key] = []
    cur = []
    for x in data[key]:
        try: cur.append(float(x))
        except (TypeError, ValueError):
            n2 = _chapter_numeric_value(x)
            if n2 is not None: cur.append(n2)
    added = 0
    for num in nums:
        if num not in cur:
            data[key].append(num)
            cur.append(num)
            added += 1
    ok = _save_vip_unlocks(data)
    return jsonify({'ok': ok, 'unlocks': data, 'added': added, 'resolved_name': key})

@app.route('/api/admin/vip/unlocks/remove', methods=['POST'])
def api_admin_vip_unlocks_remove():
    # Khóa lại 1 chương đã mở khóa lẻ (đưa về trạng thái VIP như cũ).
    _g = _require_admin()
    if _g: return _g
    jd   = request.get_json(force=True, silent=True) or {}
    name = (jd.get('name') or '').strip()
    nums = _parse_chapter_spec(jd.get('chap'))
    if not name or not nums:
        return jsonify({'ok': False, 'msg': 'Nhập tên truyện và số chương/khoảng chương hợp lệ (vd: 52 hoặc 30-40)'}), 400
    data = _load_vip_unlocks()
    want = _norm_vip_key(_resolve_unlock_key(name))
    for k in list(data.keys()):
        if _norm_vip_key(k) == want:
            kept = []
            for x in data[k]:
                try: xn = float(x)
                except (TypeError, ValueError): xn = _chapter_numeric_value(x)
                if xn not in nums:
                    kept.append(x)
            data[k] = kept
            if not data[k]:
                del data[k]
    ok = _save_vip_unlocks(data)
    return jsonify({'ok': ok, 'unlocks': data})

@app.route('/api/admin/vip/comic_chapters')
def api_admin_vip_comic_chapters():
    # Cho admin gõ tên truyện -> xem ngay truyện có những chương nào (kèm số),
    # để bấm chọn mở khóa lẻ cho nhanh.
    _g = _require_admin()
    if _g: return _g
    name = (request.args.get('name') or '').strip()
    if not name:
        return jsonify({'ok': False, 'msg': 'Thiếu tên truyện'}), 400
    real_name, _canonical = resolve_comic_slug(name)
    target = real_name or name
    ids = _get_public_chapter_ids(target)
    if ids is None:
        return jsonify({'ok': False, 'msg': 'Không tìm thấy truyện này. Kiểm tra lại tên.'}), 404
    out = [{'id': cid, 'num': _chapter_numeric_value(cid)} for cid in ids]
    return jsonify({'ok': True, 'name': target, 'chapters': out})

@app.route('/api/admin/find_user')
def api_admin_find_user():
    # Tìm UID theo username — để khỏi phải tự tra UID thủ công.
    _g = _require_admin()
    if _g: return _g
    uname = (request.args.get('username') or '').strip().lower()
    if not uname:
        return jsonify({'ok': False, 'msg': 'Thiếu username'}), 400
    with _TAIKHOAN_LOCK:
        accounts = _load_taikhoan()
    matches = [
        {'uid': a.get('uid',''), 'username': a.get('username',''),
         'is_vip': (a.get('vip_until') == 'forever') or
                   (isinstance(a.get('vip_until'), (int, float)) and a.get('vip_until') > time.time()),
         'vip_until': a.get('vip_until')}
        for a in accounts if uname in (a.get('username','') or '').lower()
    ]
    return jsonify({'ok': True, 'matches': matches[:20]})

@app.route('/api/my_vip_status')
def api_my_vip_status():
    # Cho CHÍNH người dùng tự xem hạn VIP của mình — không cần quyền admin,
    # chỉ dựa vào session đăng nhập của họ (không xem được của người khác).
    uid = current_reader_uid()
    if not uid:
        return jsonify({'ok': True, 'logged_in': False, 'is_vip': False, 'vip_until': None})
    return jsonify({'ok': True, 'logged_in': True, 'uid': uid,
                     'is_vip': is_account_vip(uid), 'vip_until': get_vip_until(uid)})


@app.route('/api/verify-user', methods=['GET', 'POST'])
def api_verify_user():
    """Kiểm tra uid còn tồn tại trong taikhoan.json không.
    Trả về {'exists': True/False}.
    Client dùng để tự động đăng xuất khi tài khoản bị admin xóa.
    Cache 60s để không đọc file liên tục khi nhiều tab mở cùng lúc."""
    try:
        # Lấy uid từ query string hoặc JSON body
        uid = ''
        try:
            jd = request.get_json(force=True, silent=True) or {}
            uid = str(jd.get('uid') or '').strip()
        except Exception:
            pass
        if not uid:
            uid = str(request.args.get('uid') or '').strip()
        if not uid:
            return jsonify({'exists': False, 'msg': 'Thiếu uid'}), 400

        now = time.time()
        # Kiểm tra cache trước
        cached = _VERIFY_USER_CACHE.get(uid)
        if cached and now - cached[1] < _VERIFY_USER_CACHE_TTL:
            return jsonify({'exists': cached[0]})

        # Đọc file taikhoan.json
        with _TAIKHOAN_LOCK:
            accounts = _load_taikhoan()
        exists = any(str(a.get('uid')) == uid for a in accounts)

        # Lưu vào cache, dọn cache cũ nếu quá 500 entry
        _VERIFY_USER_CACHE[uid] = (exists, now)
        if len(_VERIFY_USER_CACHE) > 500:
            cutoff = now - _VERIFY_USER_CACHE_TTL
            for k in list(_VERIFY_USER_CACHE):
                if _VERIFY_USER_CACHE[k][1] < cutoff:
                    del _VERIFY_USER_CACHE[k]

        resp = jsonify({'exists': exists})
        resp.headers['Cache-Control'] = 'private, max-age=55'
        return resp
    except Exception as e:
        return jsonify({'exists': True, 'msg': str(e)}), 500  # Lỗi → coi như còn tồn tại, tránh đăng xuất nhầm

# ── DỮ LIỆU RIÊNG THEO TÀI KHOẢN: lịch sử đọc + theo dõi ─────────────────
# Lưu server-side theo uid để đổi domain / đổi máy vẫn còn dữ liệu,
# thay vì chỉ nằm trong localStorage (mất khi đổi domain vì localStorage
# bị khoá theo từng origin).
USERDATA_JSON  = '/storage/emulated/0/Download/Truyện/đăng ký/userdata.json'
_USERDATA_LOCK = threading.Lock()

def _load_userdata():
    if os.path.exists(USERDATA_JSON):
        try:
            with open(USERDATA_JSON, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}

def _save_userdata(data):
    try:
        os.makedirs(os.path.dirname(USERDATA_JSON), exist_ok=True)
        tmp = USERDATA_JSON + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, USERDATA_JSON)
        return True
    except Exception:
        return False

def _valid_uid(uid):
    """Chỉ chấp nhận uid có thật trong taikhoan.json — chống ghi rác vô danh."""
    if not uid:
        return False
    with _TAIKHOAN_LOCK:
        accounts = _load_taikhoan()
    return any(str(a.get('uid')) == uid for a in accounts)

_MERGE_ARRAY_KEY_PREFIXES = ('read_history_',)
_MERGE_ARRAY_KEY_EXACT    = ()  # dex_followed KHÔNG gộp: gộp sẽ làm bỏ theo dõi không bao giờ có hiệu lực

def _merge_json_array_values(old_val, new_val):
    """Gộp (union, giữ thứ tự) nếu cả giá trị cũ và mới đều là mảng JSON hợp lệ.
    Bảo vệ khỏi trường hợp client gửi lên dữ liệu THIẾU (do điều hướng quá
    nhanh trước khi đồng bộ xong) làm ghi đè mất bớt lịch sử đã lưu trước đó."""
    try:
        old_list = json.loads(old_val) if isinstance(old_val, str) else old_val
        new_list = json.loads(new_val) if isinstance(new_val, str) else new_val
        if isinstance(old_list, list) and isinstance(new_list, list):
            merged = list(dict.fromkeys(old_list + new_list))  # union, giữ thứ tự, bỏ trùng
            return json.dumps(merged, ensure_ascii=False)
    except Exception:
        pass
    return new_val

@app.route('/api/userdata/save', methods=['POST'])
def api_userdata_save():
    try:
        jd  = request.get_json(force=True, silent=True) or {}
        uid = str(jd.get('uid') or '').strip()
        kv  = jd.get('data') or {}
        if not _valid_uid(uid) or not isinstance(kv, dict):
            return jsonify({'ok': False, 'msg': 'uid không hợp lệ'}), 400
        with _USERDATA_LOCK:
            all_data = _load_userdata()
            bucket = all_data.get(uid, {})
            for k, v in kv.items():
                if k in bucket and (k.startswith(_MERGE_ARRAY_KEY_PREFIXES) or k in _MERGE_ARRAY_KEY_EXACT):
                    v = _merge_json_array_values(bucket[k], v)
                bucket[k] = v
            all_data[uid] = bucket
            ok = _save_userdata(all_data)
        if 'dex_followed' in kv:
            _invalidate_follow_count()
        return jsonify({'ok': ok})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500

@app.route('/api/userdata/remove', methods=['POST'])
def api_userdata_remove():
    try:
        jd   = request.get_json(force=True, silent=True) or {}
        uid  = str(jd.get('uid') or '').strip()
        keys = jd.get('keys') or []
        if not _valid_uid(uid) or not isinstance(keys, list):
            return jsonify({'ok': False, 'msg': 'uid không hợp lệ'}), 400
        with _USERDATA_LOCK:
            all_data = _load_userdata()
            bucket = all_data.get(uid, {})
            for k in keys:
                bucket.pop(k, None)
            all_data[uid] = bucket
            ok = _save_userdata(all_data)
        if 'dex_followed' in keys:
            _invalidate_follow_count()
        return jsonify({'ok': ok})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500

@app.route('/api/userdata/load')
def api_userdata_load():
    uid = str(request.args.get('uid') or '').strip()
    if not _valid_uid(uid):
        return jsonify({'ok': False, 'data': {}}), 400
    with _USERDATA_LOCK:
        all_data = _load_userdata()
    return jsonify({'ok': True, 'data': all_data.get(uid, {})})

@app.route('/api/register_view', methods=['POST'])
def api_register_view():
    """Ghi nhận 1 lượt xem cho tài khoản đang đăng nhập — mỗi tài khoản chỉ
    tính 1 lần/truyện, khách (không uid hợp lệ) không được tính."""
    try:
        jd   = request.get_json(force=True, silent=True) or {}
        uid  = str(jd.get('uid') or '').strip()
        name = str(jd.get('name') or '').strip()
        if not uid or not name or not _valid_uid(uid):
            return jsonify({'ok': False}), 400
        real_name, _ = resolve_comic_slug(name)
        if not real_name:
            real_name = name  # fallback: có thể client gửi sẵn tên gốc chuẩn
        count, counted = register_view(real_name, uid)
        if counted:
            # Cập nhật ngay vào cache danh sách truyện để trang chủ hiện view mới
            # mà không phải chờ chu kỳ làm mới cache tiếp theo.
            with _ALL_COMICS_LOCK:
                for c in _ALL_COMICS_CACHE:
                    if c.get('name') == real_name or c.get('real_name') == real_name:
                        c['views'] = count
                        break
        return jsonify({'ok': True, 'views': count, 'counted': counted})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)}), 500


@app.route('/dangnhap')
def dangnhap(): return render_template('dangnhap.html')

@app.route('/hosocanhan')
def hosocanhan(): return render_template('hosocanhan.html')

@app.route('/tim-kiem-nang-cao')
def timkiemnangcao(): return render_template('timkiemnangcao.html')

@app.route('/request')
def request_page(): return render_template('request.html')
@app.route('/contact')
def contact(): return render_template('contact.html')
@app.route('/soucode')
def soucode(): return render_template('soucode.html')
@app.route('/cache')
def cache(): return render_template('cache.html')

# ── CHẾ ĐỘ BẢO TRÌ (MAINTENANCE MODE) ────────────────────────────────────
@app.route('/quanly')
def quanly():
    """Trang quản lý — BẬT/TẮT chế độ bảo trì. Chỉ role 'Quản lý' mới truy cập được."""
    user = session.get('dex_mgmt_user')
    if not user or user.get('role') != 'Quản lý':
        return redirect(url_for('dangtruyen'))
    data = _load_maintenance()
    return render_template('quanly.html',
                            user=user,
                            maintenance_enabled=bool(data.get('enabled', False)),
                            maintenance_message=data.get('message', ''))

@app.route('/baotri')
def baotri():
    """Trang hiển thị khi website đang ở chế độ bảo trì."""
    data = _load_maintenance()
    return render_template('baotri.html', maintenance_message=data.get('message', ''))

@app.route('/static/baotri/<path:filename>')
def serve_baotri_static(filename):
    """Phục vụ ảnh và nhạc trong thư mục static/baotri/."""
    baotri_dir = os.path.join(BASE_DIR, 'static', 'baotri')
    return send_from_directory(baotri_dir, filename)

@app.route('/api/maintenance', methods=['GET', 'POST'])
def api_maintenance():
    """GET: lấy trạng thái bảo trì hiện tại (dùng cho mọi trang kiểm tra & chuyển hướng).
       POST: BẬT/TẮT bảo trì — chỉ role 'Quản lý' mới được phép."""
    if request.method == 'GET':
        data = _load_maintenance()
        from flask import make_response as _mr
        resp = _mr(jsonify({
            "enabled":          bool(data.get('enabled', False)),
            "message":          data.get('message', ''),
            "progress":         int(data.get('progress', 57)),
            "duration_seconds": int(data.get('duration_seconds', 7200)),
            "start_time":       data.get('start_time'),
        }))
        # Cache 15s ở browser — tránh mỗi tab gọi mỗi 5s gây nhiều file read cùng lúc
        resp.headers['Cache-Control'] = 'public, max-age=15, stale-while-revalidate=30'
        return resp

    user = session.get('dex_mgmt_user')
    if not user or user.get('role') != 'Quản lý':
        return jsonify({"status": "error", "message": "unauthorized"}), 403

    try:
        jd = request.get_json(force=True, silent=True) or {}
        enabled = jd.get('enabled', request.form.get('enabled'))
        if isinstance(enabled, str):
            enabled = enabled.strip().lower() in ('1', 'true', 'on', 'yes')
        message          = jd.get('message', request.form.get('message'))
        duration_seconds = jd.get('duration_seconds', request.form.get('duration_seconds'))
        progress         = jd.get('progress', request.form.get('progress'))
        if duration_seconds is not None:
            try: duration_seconds = int(duration_seconds)
            except Exception: duration_seconds = None
        if progress is not None:
            try: progress = int(progress)
            except Exception: progress = None
        data = set_maintenance(bool(enabled), message, duration_seconds, progress)
        return jsonify({
            "status":           "success",
            "enabled":          data['enabled'],
            "message":          data.get('message', ''),
            "progress":         int(data.get('progress', 0)),
            "duration_seconds": int(data.get('duration_seconds', 7200)),
            "start_time":       data.get('start_time'),
        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# ── PING / HEALTH (giúp zrok giữ kết nối, không sleep) ──────────────────
@app.route('/ping')
def ping():
    from flask import make_response
    resp = make_response('ok', 200)
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['Content-Type']  = 'text/plain'
    return resp

@app.route('/api/health')
def api_health():
    with _ALL_COMICS_LOCK:
        n = len(_ALL_COMICS_CACHE)
    return jsonify({"status": "ok", "comics": n, "ts": int(time.time())})

# ── /api/comics — danh sách đầy đủ KHÔNG phân trang (cho run.py pre-warmer) ──
@app.route('/api/comics')
def api_comics_full():
    """Trả về toàn bộ danh sách truyện — dùng bởi run.py pre-warmer."""
    data = get_all_comics_cached()
    # Chỉ trả về fields cần thiết để payload nhỏ hơn
    slim = [{"name": c["name"], "real_name": c["real_name"],
             "latest_chap": c.get("latest_chap", ""),
             "has_cover": c.get("has_cover", False),
             "status": c.get("status", ""),
             "timestamp": c.get("timestamp", 0)} for c in data]
    return jsonify(slim)

# ── /api/comic/<name> — chi tiết 1 truyện (cho pre-warmer từng truyện) ──
@app.route('/api/comic/<name>')
def api_comic_detail(name):
    """Chi tiết 1 truyện — pre-warmer gọi để nạp vào RAM cache."""
    item = get_comic_data(name)
    if not item: return jsonify({"error": "not found"}), 404
    return jsonify(item)


# ── CACHE INVALIDATION API ───────────────────────────────────────────────
@app.route('/api/refresh_cache', methods=['POST'])
def api_refresh_cache():
    """Gọi khi upload truyện mới → chỉ thêm truyện MỚI vào cache, không rebuild toàn bộ."""
    # Quét tất cả folder tìm tên truyện hiện tại trên disk
    # Bỏ qua thư mục tổ chức (vd: 'Không che') đã khai báo riêng trong COMIC_FOLDERS
    _kf = set(os.path.normpath(f) for f in COMIC_FOLDERS)
    valid_on_disk = set()
    for folder in COMIC_FOLDERS:
        if os.path.exists(folder):
            try:
                for d in os.listdir(folder):
                    if not is_valid_comic_entry(d):
                        continue
                    fp = os.path.join(folder, d)
                    if os.path.isdir(fp) and os.path.normpath(fp) in _kf:
                        continue
                    valid_on_disk.add(d)
            except:
                pass

    with _ALL_COMICS_LOCK:
        cached_names = set(c.get('real_name', '') for c in _ALL_COMICS_CACHE)

    # Truyện mới chưa có trong cache → thêm ngay lập tức
    new_names = valid_on_disk - cached_names
    # Truyện đã bị xóa nhưng vẫn còn cache → xóa khỏi cache ngay
    deleted_names = cached_names - valid_on_disk

    for name in deleted_names:
        _instant_remove_comic(name)

    def _add_new_comics(names):
        for name in names:
            try:
                _instant_update_comic(name)   # thêm từng truyện mới ngay lập tức
            except Exception:
                pass
        # Sau khi thêm xong, chạy full rebuild ở background để sync hoàn toàn
        _schedule_refresh()

    if new_names or deleted_names:
        threading.Thread(target=_add_new_comics, args=(new_names,), daemon=True).start()
    else:
        # Không có gì thay đổi → chạy full rebuild background bình thường
        threading.Thread(target=_schedule_refresh, daemon=True).start()

    return jsonify({"status": "refreshing", "new": len(new_names), "deleted": len(deleted_names)})


@app.route('/api/update_comic/<name>', methods=['POST', 'GET'])
def api_update_comic(name):
    """Cập nhật NGAY LẬP TỨC 1 truyện vào cache (dùng sau khi thêm chương / sửa info).
    Gọi: POST /api/update_comic/<tên_truyện>"""
    path = get_actual_path(name)
    if not path: abort(404)
    # Xóa chapter refs cache của truyện này
    with _CHAPTER_REFS_LOCK:
        stale = [k for k in list(_CHAPTER_REFS_CACHE.keys()) if k.startswith(name + '\0')]
        for k in stale: del _CHAPTER_REFS_CACHE[k]
    # Xóa blob cover cache
    for k in list(_IMAGE_BLOB_CACHE.keys()):
        if k.startswith(name + '\0'): del _IMAGE_BLOB_CACHE[k]
    # Rebuild 1 truyện và cập nhật ngay
    _instant_update_comic(name)
    if request.method == 'GET': return redirect(url_for('detail', name=name))
    return jsonify({"status": "success", "name": name})

# ── KHỞI ĐỘNG ────────────────────────────────────────────────────────────
def _warmup():
    """Warm-up: load toàn bộ thư viện vào background cache trước khi nhận request."""
    print("[Warmup] Đang khởi động background cache...", flush=True)
    global _ALL_COMICS_LOADING
    _ALL_COMICS_LOADING = True
    threading.Thread(target=_schedule_refresh, daemon=True).start()
    # Sau 3s (cache đã warm xong) → nạp cover vào blob cache
    def _deferred_cover_warm():
        time.sleep(3)
        threading.Thread(target=_prewarm_covers, daemon=True).start()
    threading.Thread(target=_deferred_cover_warm, daemon=True).start()

def _keepalive_loop():
    """Ping server mỗi 25s để zrok không sleep → web vào ngay không chờ wakeup."""
    import urllib.request
    time.sleep(15)   # Chờ server khởi động xong
    while True:
        try:
            urllib.request.urlopen('http://127.0.0.1:3000/ping', timeout=5)
        except Exception:
            pass
        time.sleep(25)   # 25s: đủ giữ zrok sống (timeout ~30s), giảm 1 request/phút


# ── WATCHDOG: tự động phát hiện file bị xóa/thêm ngoài API ─────────────
def _fs_watchdog_loop():
    """
    Quét COMIC_FOLDERS mỗi 5s.
    - Truyện bị xóa/thêm tay → cập nhật cache NGAY (< 5s trễ).
    - Chương bị xóa/thêm tay trong folder → rebuild cache truyện đó NGAY.
    Không dùng inotify/watchdog lib → chạy được trên mọi Android Termux.
    """
    time.sleep(8)  # Chờ warmup xong

    def _scan_disk():
        """Quét tất cả tên truyện hiện có trên disk.
        Bỏ qua thư mục tổ chức (vd: 'Không che') đã khai báo trong COMIC_FOLDERS."""
        _kf = set(os.path.normpath(f) for f in COMIC_FOLDERS)
        names = set()
        for folder in COMIC_FOLDERS:
            if os.path.exists(folder):
                try:
                    for n in os.listdir(folder):
                        if not is_valid_comic_entry(n):
                            continue
                        fp = os.path.join(folder, n)
                        # Bỏ qua thư mục tổ chức đã được khai báo riêng
                        if os.path.isdir(fp) and os.path.normpath(fp) in _kf:
                            continue
                        names.add(n)
                except Exception:
                    pass
        return names

    def _scan_chapters(comic_name):
        """Quét danh sách chương của 1 truyện folder (không dùng cho archive)."""
        chaps = set()
        for folder in COMIC_FOLDERS:
            p = os.path.join(folder, comic_name)
            if os.path.isdir(p):
                try:
                    for c in os.listdir(p):
                        if is_valid_comic_entry(c):
                            chaps.add(c)
                except Exception:
                    pass
        return chaps

    def _clear_comic_caches(name):
        """Xóa sạch tất cả cache liên quan đến 1 truyện."""
        _COMIC_CACHE.pop(name, None)
        for k in list(_ARCHIVE_LIST_CACHE.keys()):
            if name in k:
                _ARCHIVE_LIST_CACHE.pop(k, None)
        with _CHAPTER_REFS_LOCK:
            stale = [k for k in list(_CHAPTER_REFS_CACHE.keys()) if k.startswith(name + '\0')]
            for k in stale:
                del _CHAPTER_REFS_CACHE[k]
        for k in list(_IMAGE_BLOB_CACHE.keys()):
            if k.startswith(name + '\0'):
                _IMAGE_BLOB_CACHE.pop(k, None)

    prev_disk  = _scan_disk()
    prev_chaps = {}  # {comic_name: set(chapter_names)}

    while True:
        time.sleep(5)    # 5s — phát hiện file chép tay nhanh hơn (mỗi vòng chỉ listdir, nhẹ)
        try:
            curr_disk = _scan_disk()

            # ── 1. Phát hiện truyện bị xóa / thêm mới ──────────────────────
            with _ALL_COMICS_LOCK:
                cached_names = set(c.get('real_name', '') for c in _ALL_COMICS_CACHE)

            deleted_comics = cached_names - curr_disk
            added_comics   = curr_disk - prev_disk

            for name in deleted_comics:
                print(f"[Watchdog] Xóa truyện: {name}", flush=True)
                _clear_comic_caches(name)
                _instant_remove_comic(name)
                prev_chaps.pop(name, None)

            for name in added_comics:
                print(f"[Watchdog] Thêm truyện mới: {name}", flush=True)
                threading.Thread(target=_instant_update_comic, args=(name,), daemon=True).start()

            # ── 2. Phát hiện chương bị xóa / thêm trong folder truyện ──────
            for name in curr_disk:
                # Chỉ theo dõi folder (archive không scan từng chương)
                is_dir = any(
                    os.path.isdir(os.path.join(f, name))
                    for f in COMIC_FOLDERS if os.path.exists(f)
                )
                if not is_dir:
                    continue

                curr_c = _scan_chapters(name)
                old_c  = prev_chaps.get(name)

                if old_c is None:
                    # Lần đầu gặp truyện này → chỉ lưu snapshot
                    prev_chaps[name] = curr_c
                    continue

                if curr_c != old_c:
                    added_chaps   = curr_c - old_c
                    deleted_chaps = old_c - curr_c
                    for ch in added_chaps:
                        print(f"[Watchdog] Thêm chương [{name}]: {ch}", flush=True)
                    for ch in deleted_chaps:
                        print(f"[Watchdog] Xóa chương [{name}]: {ch}", flush=True)
                    _clear_comic_caches(name)
                    threading.Thread(target=_instant_update_comic, args=(name,), daemon=True).start()
                    prev_chaps[name] = curr_c

            prev_disk = curr_disk

        except Exception as e:
            print(f"[Watchdog] Lỗi: {e}", flush=True)


# ══════════════════════════════════════════════════════════════════════════
# ── QUẢN LÝ TRUYỆN (ĐĂNG TRUYỆN) ─────────────────────────────────────────
# ══════════════════════════════════════════════════════════════════════════

LOG_JSON_PATH = os.path.join(BASE_DIR, 'log.json')

def get_mgmt_users():
    """Đọc tài khoản quản trị từ log.json cục bộ."""
    try:
        for path in [LOG_JSON_PATH, os.path.join(BASE_DIR, 'log.json'), 'log.json']:
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    return json.load(f).get('users', [])
    except Exception:
        pass
    return []


@app.route('/dangtruyen')
def dangtruyen():
    user = session.get('dex_mgmt_user')
    if not user:
        return render_template('dangtruyen.html', user=None, my_comics=[])
    all_comics = get_all_comics_cached()
    if user.get('role') == 'Quản lý':
        my_comics = all_comics
    else:
        my_comics = [c for c in all_comics if c.get('uploader') == user.get('name')]
    uname = user.get('name', '')
    my_profiles = []
    for i in range(1, MAX_PROFILES + 1):
        key = uname if i == 1 else (uname + '_' + str(i))
        my_profiles.append(get_profile(key))
    # Lấy danh sách user (chỉ truyền nếu là Quản lý)
    all_users = get_mgmt_users() if user.get('role') == 'Quản lý' else []
    # ── Bổ sung những "người đăng" lấy từ uploader trong info.txt
    #    nhưng chưa có tài khoản trong log.json → vẫn hiện ở Quản lý tài khoản ──
    if user.get('role') == 'Quản lý':
        known_names = {(u.get('name') or '').strip() for u in all_users if u.get('name')}
        seen_extra  = set()
        for c in all_comics:
            up = (c.get('uploader') or '').strip()
            if up and up not in known_names and up not in seen_extra:
                seen_extra.add(up)
                all_users.append({
                    "username": "",
                    "name": up,
                    "role": "Người đăng",
                    "virtual": True
                })
    # Lấy user Quản lý đầu tiên để hiện cho truyện không có uploader
    first_admin = next((u for u in get_mgmt_users() if u.get('role') == 'Quản lý'), None)
    return render_template('dangtruyen.html', user=user, my_comics=my_comics,
                           my_profiles=my_profiles,
                           max_profiles=MAX_PROFILES,
                           social_platforms=SOCIAL_PLATFORMS,
                           all_users=all_users,
                           first_admin=first_admin)


@app.route('/api/dang_login', methods=['POST'])
def api_dang_login():
    username = (request.form.get('username', '') or '').strip()
    password = (request.form.get('password', '') or '').strip()
    for u in get_mgmt_users():
        if u.get('username') == username and u.get('password') == password:
            session.permanent = True
            uname = u.get('name', username)
            urole = u.get('role', 'Nhân viên')
            # dex_mgmt_user: cho trang /dangtruyen
            session['dex_mgmt_user'] = {
                'username': u['username'],
                'name':     uname,
                'role':     urole
            }
            # 'user' + 'role': cho detail.html IS_ADMIN và admin button
            session['user'] = uname
            session['role'] = 'admin' if urole.lower() in ('quản lý', 'admin', 'administrator') else urole.lower()
            return redirect(url_for('dangtruyen'))
    return redirect(url_for('dangtruyen') + '?err=1')


@app.route('/api/dang_logout')
def api_dang_logout():
    session.pop('dex_mgmt_user', None)
    session.pop('user', None)
    session.pop('role', None)
    return redirect(url_for('dangtruyen'))


# ── Phục vụ ảnh đại diện thành viên đóng góp (info/) ──────────────────────
@app.route('/info/<path:filename>')
def serve_info_file(filename):
    if not os.path.isdir(INFO_FOLDER): abort(404)
    full_path = os.path.join(INFO_FOLDER, filename)
    if not os.path.exists(full_path): abort(404)
    mimetype, _ = mimetypes.guess_type(filename)
    # Ảnh avatar/profile: KHÔNG cache dài hạn → thay ảnh mới phải hiện ngay
    # must-revalidate + ETag theo mtime → browser luôn kiểm tra bản mới
    resp = send_from_directory(INFO_FOLDER, filename, mimetype=mimetype, conditional=True)
    try:
        mtime_val = int(os.path.getmtime(full_path))
        resp.headers['ETag'] = f'"{mtime_val}"'
        resp.headers['Cache-Control'] = 'no-cache, must-revalidate'
        resp.headers.pop('Expires', None)
    except Exception:
        pass
    return resp


@app.route('/api/save_profile', methods=['POST'])
@app.route('/api/save_profile/<int:idx>', methods=['POST'])
def api_save_profile(idx=1):
    user = session.get('dex_mgmt_user')
    if not user:
        return redirect(url_for('dangtruyen'))

    # Giới hạn idx trong khoảng 1..MAX_PROFILES
    idx = max(1, min(idx, MAX_PROFILES))

    display_name = (request.form.get('profile_name', '') or '').strip() or user.get('name', '')
    platform      = (request.form.get('social_platform', '') or '').strip().lower()
    social_link   = (request.form.get('social_link', '') or '').strip()
    target_name   = (request.form.get('target_name', '') or '').strip()

    if platform not in SOCIAL_PLATFORMS:
        platform = ''

    uname = user.get('name', '')
    # Key hồ sơ: idx=1 → tên user, idx>1 → tên user + '_' + idx
    if target_name:
        profile_key = target_name
    elif idx == 1:
        profile_key = uname
    else:
        profile_key = uname + '_' + str(idx)

    if not display_name:
        display_name = profile_key

    try:
        os.makedirs(INFO_FOLDER, exist_ok=True)
    except Exception as e:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Không tạo được thư mục info: ' + str(e)))

    with _PROFILES_LOCK:
        profiles = load_profiles()
        existing = profiles.get(profile_key, {})

        avatar_name = existing.get('avatar')
        avatar_file = request.files.get('avatar_file')
        if avatar_file and avatar_file.filename:
            ext = os.path.splitext(avatar_file.filename)[1].lower()
            if ext in ('.jpg', '.jpeg', '.png', '.webp', '.avif', '.gif'):
                safe_key = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', profile_key).strip() or ('avatar' + str(idx))
                new_avatar_name = safe_key + ext
                try:
                    avatar_file.save(os.path.join(INFO_FOLDER, new_avatar_name))
                    if avatar_name and avatar_name != new_avatar_name:
                        old_ap = os.path.join(INFO_FOLDER, avatar_name)
                        if os.path.exists(old_ap):
                            try: os.remove(old_ap)
                            except: pass
                    avatar_name = new_avatar_name
                except Exception:
                    pass

        profiles[profile_key] = {
            "name":     display_name,
            "avatar":   avatar_name,
            "platform": platform,
            "link":     social_link,
        }
        ok = save_profiles(profiles)

    if not ok:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Lỗi lưu hồ sơ!'))

    return redirect(url_for('dangtruyen') + '?ok=profile_saved')


@app.route('/api/delete_profile')
@app.route('/api/delete_profile/<int:idx>')
def api_delete_profile(idx=1):
    user = session.get('dex_mgmt_user')
    if not user:
        return redirect(url_for('dangtruyen'))
    idx = max(1, min(idx, MAX_PROFILES))
    uname = user.get('name', '')
    profile_key = uname if idx == 1 else (uname + '_' + str(idx))
    with _PROFILES_LOCK:
        profiles = load_profiles()
        p = profiles.pop(profile_key, None)
        if p and p.get('avatar'):
            old_ap = os.path.join(INFO_FOLDER, p['avatar'])
            if os.path.exists(old_ap):
                try: os.remove(old_ap)
                except: pass
        save_profiles(profiles)
    return redirect(url_for('dangtruyen') + '?ok=profile_deleted')


@app.route('/api/delete_user/<username>', methods=['GET', 'POST', 'DELETE'])
def api_delete_user(username):
    """Xóa user khỏi log.json — chỉ Quản lý mới được dùng."""
    user = session.get('dex_mgmt_user')
    if not user or user.get('role') != 'Quản lý':
        return redirect(url_for('dangtruyen'))
    # Không cho tự xóa chính mình
    if user.get('username') == username:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Không thể tự xóa tài khoản đang đăng nhập!'))
    try:
        log_path = None
        for path in [LOG_JSON_PATH, os.path.join(BASE_DIR, 'log.json'), 'log.json']:
            if os.path.exists(path):
                log_path = path
                break
        if not log_path:
            return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Không tìm thấy file log.json'))
        with open(log_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        users = data.get('users', [])
        deleted = [u for u in users if u.get('username') == username]
        users = [u for u in users if u.get('username') != username]
        data['users'] = users
        # Xóa toàn bộ hồ sơ profiles của user đó
        if deleted:
            del_name = deleted[0].get('name', username)
            with _PROFILES_LOCK:
                profiles = load_profiles()
                keys_to_del = [k for k in list(profiles.keys())
                               if k == del_name or k.startswith(del_name + '_')]
                for k in keys_to_del:
                    p = profiles.pop(k, None)
                    if p and p.get('avatar'):
                        old_ap = os.path.join(INFO_FOLDER, p['avatar'])
                        if os.path.exists(old_ap):
                            try: os.remove(old_ap)
                            except: pass
                if keys_to_del:
                    save_profiles(profiles)
        with open(log_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Lỗi: ' + str(e)))
    return redirect(url_for('dangtruyen') + '?ok=user_deleted')


@app.route('/api/save_comic', methods=['POST'])
def api_save_comic():
    user = session.get('dex_mgmt_user')
    if not user:
        return redirect(url_for('dangtruyen'))

    name_main     = (request.form.get('name_main',     '') or '').strip()
    old_name      = (request.form.get('old_name',      '') or '').strip()
    othername     = (request.form.get('othername',     '') or '').strip()
    author        = (request.form.get('author',        '') or '').strip()
    update_status = (request.form.get('update_status', '') or '').strip()
    tags          = (request.form.get('tags',          '') or '').strip()
    status_val    = (request.form.get('status', 'Đang tiến hành') or 'Đang tiến hành').strip()
    trans_val     = (request.form.get('trans',         '') or '').strip()
    translator    = (request.form.get('translator',    '') or '').strip()
    desc          = (request.form.get('desc',          '') or '').strip()

    if not name_main:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Tên truyện không được để trống!'))

    # Làm sạch tên – xóa ký tự không hợp lệ cho thư mục
    name_main = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', name_main).strip()
    if not name_main:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Tên truyện không hợp lệ!'))

    # Thư mục đích: lưu vào DANGTRUYEN_FOLDER
    target_folder = DANGTRUYEN_FOLDER
    try:
        os.makedirs(target_folder, exist_ok=True)
    except Exception as e:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Không tạo được thư mục gốc: ' + str(e)))

    # Xử lý đổi tên / tạo mới
    comic_path = None
    if old_name and old_name != name_main:
        old_path = get_actual_path(old_name)
        if old_path and os.path.isdir(old_path):
            new_path = os.path.join(os.path.dirname(old_path), name_main)
            try:
                os.rename(old_path, new_path)
                comic_path = new_path
                _COMIC_CACHE.pop(old_name, None)
            except Exception as e:
                return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Lỗi đổi tên: ' + str(e)))
    elif old_name:
        old_path = get_actual_path(old_name)
        if old_path and os.path.isdir(old_path):
            comic_path = old_path

    if comic_path is None:
        comic_path = os.path.join(target_folder, name_main)

    try:
        os.makedirs(comic_path, exist_ok=True)
    except Exception as e:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Không tạo được thư mục truyện: ' + str(e)))

    # Ghi info.txt
    lines = []
    if othername:     lines.append(f"othername: {othername}")
    if author:        lines.append(f"author: {author}")
    if update_status: lines.append(f"update: {update_status}")
    if tags:          lines.append(f"tags: {tags}")
    if status_val:    lines.append(f"status: {status_val}")
    if trans_val:     lines.append(f"trans: {trans_val}")
    if translator:    lines.append(f"translator: {translator}")
    if desc:          lines.append("description: " + desc.replace('\n', '\\n'))
    lines.append(f"uploader: {user['name']}")

    info_path = os.path.join(comic_path, 'info.txt')
    try:
        with open(info_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
    except Exception as e:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Lỗi ghi info.txt: ' + str(e)))

    # Lưu ảnh bìa nếu có
    cover_file = request.files.get('cover_file')
    if cover_file and cover_file.filename:
        ext = os.path.splitext(cover_file.filename)[1].lower()
        if ext in ('.jpg', '.jpeg', '.png', '.webp', '.avif'):
            cover_name = 'cover.jpg' if ext in ('.jpg', '.jpeg') else ('cover' + ext)
            # Xóa cover cũ định dạng khác để tránh duplicate
            for old_cn in ('cover.jpg', 'cover.png', 'cover.webp', 'cover.avif'):
                old_cp = os.path.join(comic_path, old_cn)
                if old_cp != os.path.join(comic_path, cover_name) and os.path.exists(old_cp):
                    try: os.remove(old_cp)
                    except: pass
            try:
                cover_file.save(os.path.join(comic_path, cover_name))
            except Exception:
                pass  # Lỗi cover không block tạo truyện

    # Cập nhật cache ĐỒNG BỘ — truyện mới/sửa hiện ngay tức thì ở index,
    # không còn race với background thread (đăng truyện → mở index là thấy)
    if old_name and old_name != name_main:
        _instant_remove_comic(old_name)   # đổi tên: xóa entry tên cũ khỏi index ngay
    _instant_update_comic(name_main)

    ok_type = 'updated' if old_name else 'created'
    return redirect(url_for('dangtruyen') + '?ok=' + ok_type)


@app.route('/api/upload_chapter', methods=['POST'])
def api_upload_chapter():
    user = session.get('dex_mgmt_user')
    if not user:
        return redirect(url_for('dangtruyen'))

    comic_name = (request.form.get('comic_target', '') or '').strip()
    if not comic_name:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Chưa chọn truyện!'))

    comic_path = get_actual_path(comic_name)
    if not comic_path or not os.path.isdir(comic_path):
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Truyện không tồn tại!'))

    files  = request.files.getlist('files')
    saved  = 0
    errors = []
    for f in files:
        if not f.filename: continue
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in ('.zip', '.cbz', '.7z'):
            errors.append(f.filename + ' (sai định dạng)')
            continue
        save_path = os.path.join(comic_path, f.filename)
        try:
            f.save(save_path)
            saved += 1
        except Exception as e:
            errors.append(f.filename + ': ' + str(e))

    if saved:
        # Cập nhật cache ĐỒNG BỘ — chương mới upload xong là index bump truyện
        # lên đầu NGAY, khớp thời điểm thông báo hiện (không còn lệch cache)
        _instant_update_comic(comic_name)

    if errors and not saved:
        return redirect(url_for('dangtruyen') + '?err=' + _url_quote('Lỗi: ' + ', '.join(errors)))
    return redirect(url_for('dangtruyen') + '?ok=uploaded&n=' + str(saved))


@app.route('/api/delete_all_chapters/<name>', methods=['GET', 'DELETE'])
def api_delete_all_chapters(name):
    user = session.get('dex_mgmt_user')
    if not user:
        return redirect(url_for('dangtruyen'))

    comic_path = get_actual_path(name)
    if not comic_path or not os.path.isdir(comic_path): abort(404)

    _IGNORE_FOR_DELETE = {'cover.jpg','cover.png','cover.webp','cover.avif','info.txt','banner.jpg','banner.png','banner.webp','banner.avif'}
    deleted = 0
    for item in os.listdir(comic_path):
        if item.lower() in _IGNORE_FOR_DELETE: continue
        if not is_valid_comic_entry(item): continue
        item_path = os.path.join(comic_path, item)
        try:
            if os.path.isdir(item_path):   shutil.rmtree(item_path)
            elif is_archive(item):          os.remove(item_path)
            deleted += 1
        except Exception: pass

    _COMIC_CACHE.pop(name, None)
    with _CHAPTER_REFS_LOCK:
        stale = [k for k in list(_CHAPTER_REFS_CACHE.keys()) if k.startswith(name + '\0')]
        for k in stale: del _CHAPTER_REFS_CACHE[k]
    # Đồng bộ — index phản ánh ngay sau khi xóa hết chương
    _instant_update_comic(name)

    if request.method == 'DELETE':
        return jsonify({"status": "ok", "deleted": deleted})
    return redirect(url_for('dangtruyen') + '?ok=deleted_all')


# ═══════════════════════════════════════════════════════════════════════════

if __name__ == '__main__':
    _warmup()
    # ── Watchdog: theo dõi file system → xóa/thêm tay cũng phản ánh ngay ──
    threading.Thread(target=_fs_watchdog_loop, daemon=True).start()
    # ── Lưu lượt xem (views.json) mỗi 20s nếu có thay đổi ──
    threading.Thread(target=_views_save_loop, daemon=True).start()
    # ── Keep-alive: ping mỗi 20s → zrok không sleep → vào web ngay lập tức ──
    threading.Thread(target=_keepalive_loop, daemon=True).start()
    print("[Server] Khởi động tại http://0.0.0.0:3000 | TCP_NODELAY ON | Threads: 16", flush=True)

    # Tối ưu socket cho mạng di động H+/4G/5G
    import socket
    _orig_socket = socket.socket
    def _fast_socket(*args, **kwargs):
        s = _orig_socket(*args, **kwargs)
        try:
            # TCP_NODELAY: gửi packet ngay, không gom buffer → giảm latency H+/4G
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            # SO_KEEPALIVE: giữ kết nối sống → không reconnect mỗi request
            s.setsockopt(socket.SOL_SOCKET,  socket.SO_KEEPALIVE, 1)
            # Buffer lớn hơn → throughput cao hơn trên 4G/5G
            s.setsockopt(socket.SOL_SOCKET,  socket.SO_RCVBUF, 524288)  # 512KB
            s.setsockopt(socket.SOL_SOCKET,  socket.SO_SNDBUF, 524288)  # 512KB
        except Exception: pass
        return s
    socket.socket = _fast_socket

    # threaded=True: xử lý nhiều request cùng lúc (ảnh load song song)
    # use_reloader=False: tắt reloader → tiết kiệm RAM Termux
    app.run(
        host='0.0.0.0', port=3000,
        debug=False, threaded=True,
        use_reloader=False,
        processes=1
    )