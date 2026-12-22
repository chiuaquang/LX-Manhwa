# LX MANHWA trên GitHub Pages

[Mở trình đọc](https://chiuaquang.github.io/lxmanhwa/)

Web đọc thư mục comics từ nhánh main của chiuaquang/LX-Manhwa. Chỉ đưa nội dung được phép công khai lên đây. Không tải lên key, tài khoản, log hay file cấu hình máy chủ.

## Đăng truyện

Trong [thư mục comics](https://github.com/chiuaquang/LX-Manhwa/tree/main/comics), chọn Add file → Upload files để thêm thư mục. Cũng có thể tạo thư mục bằng cách tạo tệp với tên như TenTruyen/README.md, rồi mở thư mục đó để tải tệp lên.

Mỗi bộ có một thư mục. Có thể dùng ZIP, CBZ hoặc thư mục ảnh đánh số. Ví dụ

    comics/Tên bộ/cover.jpg
    comics/Tên bộ/Chap 1.cbz
    comics/Tên bộ/Chap 2.zip
    comics/Tên bộ/Chap 3/001.webp
    comics/Tên bộ/Chap 3/002.webp
    comics/Tên bộ/Oneshot.zip
    comics/Tên bộ/Gallery.zip

Chọn Commit changes vào main rồi tải lại trang. Truyện công khai dùng GitHub API và raw.githubusercontent.com, có thể bị giới hạn lưu lượng. Khi mở chương nén online, trình duyệt tải cả tệp của chương trước khi hiển thị. Hỗ trợ ZIP tiêu chuẩn dùng Store hoặc Deflate, không mật khẩu, mỗi ảnh tối đa 64 MiB. Không dùng ZIP64, 7z hoặc Git LFS.

## Đọc trên máy

Mở tệp hoặc thư mục bằng trình duyệt. Tệp cục bộ không được gửi lên mạng. Khi đóng tab cần chọn lại tệp. Lịch sử và theo dõi được lưu trên trình duyệt.

## Phạm vi

Bản HTML và JavaScript dùng kiểu dáng của Template v49. Trang được phát hành tại thư mục lxmanhwa của chiuaquang.github.io. Khi cập nhật mã trong thư mục web, sao chép các tệp web tương ứng sang thư mục phát hành. Truyện mới được đọc trực tiếp từ kho LX-Manhwa. Bản này không chạy Flask và không có đăng nhập, VIP, quản trị hay đồng bộ tài khoản.
