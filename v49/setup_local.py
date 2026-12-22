"""Tạo tệp cấu hình riêng, không ghi đè tài khoản đang có."""
from pathlib import Path
import json, os, secrets
os.chdir(Path(__file__).resolve().parent)
os.umask(0o077)
def create(filename, data):
    try:
        with open(filename, 'x', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print('Đã tạo', filename)
    except FileExistsError:
        print('Giữ nguyên', filename)
create('api.json', {'keys':[secrets.token_hex(12).upper()]})
create('log.json', {'users':[{'name':'Admin','role':'Quản lý','username':'admin','password':secrets.token_urlsafe(20)}]})

# Restore both copies from the same lossless pieces on first run.
import hashlib
import shutil
def restore_music():
    parts = [Path('audio_parts/music.part00'), Path('audio_parts/music.part01')]
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part.read_bytes())
    if digest.hexdigest() != '8c97209190c4600342e002e33009885bf543be1a26d8701d2c4447b9e22eaaad':
        raise ValueError('Tệp nhạc thiếu hoặc bị lỗi. Hãy tải đủ hai phần trong audio_parts.')
    for dest in [Path('Kho Truyện/baotri/music.mp3'), Path('static/baotri/mu.mp3')]:
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as output:
            for part in parts:
                with part.open('rb') as src:
                    shutil.copyfileobj(src, output)
        print('Đã ghép', dest)
restore_music()
