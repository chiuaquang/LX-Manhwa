/* slug.js — Tạo slug ASCII gọn cho URL (không dấu, không khoảng trắng).
   Dùng riêng khi build href, KHÔNG dùng cho lịch sử đọc / định danh nội bộ. */
function toSlug(text) {
    if (!text) return '';
    text = String(text).replace(/Đ/g, 'D').replace(/đ/g, 'd');
    text = text.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
    text = text.toLowerCase();
    text = text.replace(/[^a-z0-9]+/g, '-');
    text = text.replace(/-+/g, '-').replace(/^-|-$/g, '');
    return text || 'x';
}
