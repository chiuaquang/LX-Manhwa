# LX MANHWA v49 · Mã nguồn Flask cho Android và Termux

Bản chia sẻ công khai từ Template v49. Thư mục này chứa ứng dụng Flask chạy trên thiết bị của bạn. [Trình đọc GitHub Pages](https://chiuaquang.github.io/lxmanhwa/) dùng [mã JavaScript riêng](../web/) và kho truyện công khai ở [comics](../comics/).

## Chạy trên Termux

Từ màn hình chính của Termux, chạy lần lượt các lệnh sau. Nếu đã tải kho, chỉ cần vào thư mục v49 trước bước cài thư viện.

```sh
pkg install python git
termux-setup-storage
cd "$HOME"
git clone --depth 1 https://github.com/chiuaquang/LX-Manhwa.git
cd LX-Manhwa/v49
python -m pip install Flask
python setup_local.py
python app.py
```

Mở http://127.0.0.1:3000/ trên thiết bị. Xem key riêng trong api.json và tài khoản quản trị trong log.json trên máy. Vào /dangtruyen để đăng nhập quản trị. Chạy lại setup_local.py sẽ giữ nguyên hai tệp đã tạo. Tệp nhạc lớn được lưu thành hai phần trong audio_parts. Script kiểm tra SHA-256 rồi ghép lại đúng hai đường dẫn gốc. Có thể cài thêm Flask-Compress và py7zr trong requirements.txt để hỗ trợ nén và 7z.

## Cấu hình

- Thử đặt truyện vào static/comics/Tên truyện/ với cover.jpg và Chap 1.zip. Kiểm tra COMIC_FOLDERS, đường dẫn thẻ nhớ, thư mục tài khoản và info trong app.py và run.py cho phù hợp với máy của bạn.
- Các tệp .example chỉ minh họa cấu trúc. Không đưa key, mật khẩu, tệp đăng nhập, thông tin tunnel hoặc lịch sử xem thật lên GitHub. Dữ liệu người dùng và truyện không đi kèm.
- Ứng dụng tạo khóa phiên mới khi khởi động. Đặt biến môi trường LX_SECRET_KEY riêng nếu cần giữ phiên qua lần khởi động lại. Có thể đổi vị trí api.json bằng LX_API_FILE.
- Muốn dùng run.py, cấu hình zrok và đặt ZROK_TOKEN cùng ZROK_NAME của bạn. Với Cloudflare Tunnel, thay giá trị trong bản sao config.yml.example. Khai báo Formspree và Vuukle của bạn nếu cần nhận phản hồi và bình luận.
- Bản gốc dùng cổng 3000 trên mọi giao diện mạng và lưu mật khẩu quản trị ở dạng văn bản. Nên chạy thử trong mạng riêng, dùng mật khẩu riêng và rà soát phân quyền trước khi mở ra Internet.
