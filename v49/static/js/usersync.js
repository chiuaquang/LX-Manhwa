/* usersync.js — Đồng bộ lịch sử đọc / theo dõi giữa localStorage và server
   theo tài khoản (uid), để đổi domain hoặc đổi máy vẫn còn dữ liệu.
   v4: Tự động đăng xuất NGAY KHI LOAD khi tài khoản bị xóa khỏi taikhoan.json.
   Không đụng gì tới mật khẩu / đăng nhập — chỉ mượn USER_KEY đã có sẵn. */
(function (global) {
  const USER_KEY = 'kirito2_user';

  function getLoggedUid() {
    try {
      const raw = localStorage.getItem(USER_KEY);
      if (!raw) return null;
      const u = JSON.parse(raw);
      return u && u.uid ? String(u.uid) : null;
    } catch (e) { return null; }
  }

  function getLoggedUser() {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) { return null; }
  }

  // ── SYNC SET / REMOVE / PULL ─────────────────────────────────────────
  function syncSet(keyValues) {
    Object.keys(keyValues).forEach(k => {
      try { localStorage.setItem(k, keyValues[k]); } catch (e) {}
    });
    const uid = getLoggedUid();
    if (!uid) return;
    const payload = JSON.stringify({ uid, data: keyValues });
    if (navigator.sendBeacon) {
      const ok = navigator.sendBeacon('/api/userdata/save', new Blob([payload], { type: 'application/json' }));
      if (ok) return;
    }
    fetch('/api/userdata/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: payload,
      keepalive: true
    }).catch(() => {});
  }

  function syncRemove(keys) {
    keys.forEach(k => { try { localStorage.removeItem(k); } catch (e) {} });
    const uid = getLoggedUid();
    if (!uid) return;
    const payload = JSON.stringify({ uid, keys });
    if (navigator.sendBeacon) {
      const ok = navigator.sendBeacon('/api/userdata/remove', new Blob([payload], { type: 'application/json' }));
      if (ok) return;
    }
    fetch('/api/userdata/remove', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: payload,
      keepalive: true
    }).catch(() => {});
  }

  const _MERGE_LIST_KEYS = [];  // dex_followed không gộp: gộp sẽ làm bỏ theo dõi bị "hồi sinh"
  function _isReadHistoryKey(k) { return k.startsWith('read_history_'); }

  async function syncPullAll() {
    const uid = getLoggedUid();
    if (!uid) return false;
    try {
      const res = await fetch('/api/userdata/load?uid=' + encodeURIComponent(uid));
      const j = await res.json();
      if (j && j.ok && j.data) {
        Object.keys(j.data).forEach(k => {
          const v = j.data[k];
          try {
            const shouldMerge = _isReadHistoryKey(k) || _MERGE_LIST_KEYS.includes(k);
            if (shouldMerge) {
              const serverArr = typeof v === 'string' ? JSON.parse(v) : v;
              let localArr = [];
              try { localArr = JSON.parse(localStorage.getItem(k) || '[]'); } catch (e) {}
              const merged = Array.from(new Set([
                ...(Array.isArray(localArr) ? localArr : []),
                ...(Array.isArray(serverArr) ? serverArr : [])
              ]));
              localStorage.setItem(k, JSON.stringify(merged));
            } else {
              localStorage.setItem(k, typeof v === 'string' ? v : JSON.stringify(v));
            }
          } catch (e) {}
        });
        return true;
      }
    } catch (e) {}
    return false;
  }

  // ── TỰ ĐỘNG ĐĂNG XUẤT KHI TÀI KHOẢN BỊ XÓA ─────────────────────────
  // Cache trong RAM (không dùng localStorage) để mỗi lần load trang đều check ngay
  let _lastVerifyTs  = 0;
  const _VERIFY_INTERVAL_MS = 30 * 1000; // Check mỗi 30 giây (RAM cache — không tốn I/O)
  let _verifying = false; // Chống gọi song song

  function _forceLogout(msg) {
    try { localStorage.removeItem(USER_KEY); } catch (e) {}
    // Hiển thị alert nhỏ rồi redirect
    const m = msg || 'Tài khoản của bạn đã bị xóa. Vui lòng đăng nhập lại.';
    try { alert('⚠️ ' + m); } catch(e) {}
    try {
      window.location.href = '/dangnhap?reason=deleted';
    } catch (e) { window.location.reload(); }
  }

  /**
   * Gọi /api/verify-user để kiểm tra uid còn tồn tại không.
   * - Nếu exists=false  → đăng xuất ngay lập tức
   * - Nếu lỗi mạng/timeout → giữ nguyên (tránh đăng xuất nhầm khi mạng yếu)
   * - Cache trong RAM 30s — mỗi lần load trang đều check ít nhất 1 lần
   */
  async function checkAndAutoLogout() {
    const uid = getLoggedUid();
    if (!uid) return;           // Chưa đăng nhập → bỏ qua
    if (_verifying) return;     // Đang check → bỏ qua (tránh gọi song song)

    const now = Date.now();
    if (now - _lastVerifyTs < _VERIFY_INTERVAL_MS) return; // Còn trong cache RAM

    _verifying = true;
    try {
      const ctrl = new AbortController();
      // Timeout ngắn hơn: 6s — đủ cho mạng H+, tránh block lâu
      const timer = setTimeout(() => ctrl.abort(), 6000);

      const res = await fetch('/api/verify-user?uid=' + encodeURIComponent(uid), {
        method: 'GET',
        signal: ctrl.signal,
        // Luôn lấy dữ liệu mới từ server, không dùng cache HTTP
        headers: { 'Cache-Control': 'no-cache', 'Pragma': 'no-cache' }
      });
      clearTimeout(timer);

      if (!res.ok) {
        // 5xx server lỗi → không làm gì
        _lastVerifyTs = now; // Đặt timestamp để không spam khi server lỗi
        return;
      }

      const data = await res.json();
      _lastVerifyTs = now; // Cập nhật sau khi nhận response thành công

      if (data.exists === false) {
        // Tài khoản đã bị xóa → buộc đăng xuất
        _forceLogout('Tài khoản của bạn đã bị xóa bởi quản trị viên. Vui lòng đăng ký tài khoản mới.');
        return;
      }
      // exists = true → tài khoản còn sống, không làm gì
    } catch (e) {
      // AbortError (timeout) hoặc lỗi mạng → giữ nguyên trạng thái
      if (e && e.name !== 'AbortError') {
        console.warn('[UserSync] verify-user lỗi:', e.message || e);
      }
      // KHÔNG cập nhật _lastVerifyTs khi lỗi → sẽ thử lại ở lần sau
    } finally {
      _verifying = false;
    }
  }

  // ── KHỞI CHẠY TỰ ĐỘNG ────────────────────────────────────────────────
  if (typeof window !== 'undefined') {
    // 1. Chạy ngay sau khi DOM sẵn sàng (nhanh hơn window.load)
    //    Dùng DOMContentLoaded + setTimeout nhỏ để không block render ảnh đầu tiên
    const _runCheck = function() {
      if (getLoggedUid()) {
        setTimeout(checkAndAutoLogout, 800); // 0.8s — đủ để trang hiện ra trước khi alert
      }
    };

    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', _runCheck);
    } else {
      // DOM đã sẵn sàng (script load async/defer) → chạy ngay
      _runCheck();
    }

    // 2. Kiểm tra lại khi tab được focus (người dùng quay lại từ tab khác)
    //    Không giới hạn thời gian — nếu 30s đã qua sẽ check, nếu chưa thì bỏ qua
    window.addEventListener('focus', function() {
      if (getLoggedUid()) checkAndAutoLogout();
    });

    // 3. Kiểm tra lại khi page visibility thay đổi (bấm Home → quay lại app)
    //    Quan trọng trên mobile: visibilitychange fire khi unlock điện thoại
    document.addEventListener('visibilitychange', function() {
      if (!document.hidden && getLoggedUid()) checkAndAutoLogout();
    });

    // 4. Poll mỗi 60 giây (backup — bắt trường hợp tab luôn mở, không focus change)
    setInterval(function() {
      if (getLoggedUid()) checkAndAutoLogout();
    }, 60 * 1000);
  }

  global.UserSync = { getLoggedUid, getLoggedUser, syncSet, syncRemove, syncPullAll, checkAndAutoLogout };
})(window);
