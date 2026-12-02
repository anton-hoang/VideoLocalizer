# 🎮 VideoLocalizer

Công cụ tự động bản địa hoá video game (showcase/update 1080p60, 1–15 phút) cho từng thị trường (**Nhật `ja`**, **Mỹ `us`**, **Hàn `kr`**, **Việt `vn`** — dễ dàng mở rộng thêm thị trường mới chỉ bằng 1 file JSON).

---

## ✨ Tính năng chính

- **Pipeline 10 bước độc lập** (có kiểm thử riêng cho từng bước, lưu kết quả trung gian theo job trong SQLite — lỗi ở bước sau không làm mất bước trước):
  1. `analyze`: Dùng `ffprobe` lấy độ dài, độ phân giải, FPS, codec và trạng thái âm thanh.
  2. `segment`: Lấy mẫu 1 khung hình/giây vùng caption góc trên trái, lọc điểm ảnh gần trắng viền đen để tách chữ khỏi nền game, OCR bằng Tesseract và gom các biến thể OCR nhiễu bằng so khớp mờ (`rapidfuzz`). Hỗ trợ chế độ nhập tay danh sách đoạn khi OCR kém.
  3. `translate`: Dịch theo thị trường bằng API LLM (qua `.env`), tuân thủ bảng thuật ngữ game (`glossaries/*.json`) và giữ nguyên tên riêng khi được yêu cầu.
  4. `transform`: Zoom quanh tâm (mặc định `1.15`, chỉnh `1.0–1.5`, cắt rồi scale về độ phân giải gốc) và lật (ngang/dọc/không lật). **Chạy trước bước chèn chữ** để chữ không bao giờ bị ngược.
  5. `overlay`: Chèn tiêu đề mở đầu 4 giây, telop góc trên trái theo preset thị trường và màn kết bằng FFmpeg `drawtext` với `textfile=` (tránh hoàn toàn lỗi thoát ký tự đặc biệt).
  6. `voice` (tuỳ chọn): Lớp trừu tượng `TTSProvider` (`EdgeTTSProvider` thật + `MockTTSProvider` cho test). Hỗ trợ Whisper cục bộ khi video có lời thoại, hoặc LLM tự viết câu thuyết minh gameplay. Khớp thời lượng tự động (tăng tốc tối đa `1.15x` qua `atempo`, dài hơn sẽ nhờ LLM rút gọn câu) và trộn âm hạ nhạc nền (`sidechaincompress` ducking).
  7. `subtitles`: Xuất file `.SRT` & `.VTT` riêng; tuỳ chọn in cứng bằng `.ASS` theo preset với 2 chế độ **cuốn theo câu** hoặc **karaoke từng từ/ký tự**. Phụ đề neo dưới giữa (`Alignment=2`), không đè lên telop góc trên trái.
  8. `thumbnail`: Tự chấm điểm và chọn 2–3 khung hình sắc nét, tương phản cao, có nhân vật ở giữa; ghép bìa chia đôi `1280×720` theo preset (tia xoè cho `ja`, pill neon/pastel cho `kr`...) và tự động né vùng mặt nhân vật để chữ không che mặt. Tuỳ chọn tạo ảnh đại diện kênh `800×800`.
  9. `metadata`: LLM sinh **3 phương án tiêu đề**, mô tả liệt kê tính năng mới kèm mốc thời gian, tự thêm dòng **ghi nguồn video** và ghi chú **khai báo giọng AI** (khi bật lồng tiếng), cùng bộ hashtag theo ngôn ngữ đích.
  10. `export` & `highlights`: Xuất MP4 H.264 (CRF 20–21, tự dò GPU **NVENC / Intel QSV** và quay về **libx264** nếu không có GPU), bản nén nhẹ 720p, và **Shorts dọc 9:16 (~1 phút) chỉ lấy những cảnh hay nhất** (tự chấm điểm chuyển động + âm thanh cao trào + từ khoá game + các đoạn người dùng đánh dấu ⭐).
- **Giao diện React + Vite tiếng Việt (4 trang)**:
  1. Tải nhiều video & chọn nhiều thị trường một lượt, cấu hình đầy đủ + cam kết bản quyền bắt buộc.
  2. Theo dõi tiến độ từng bước với thanh phần trăm, log trực tiếp, nút huỷ job / thử lại.
  3. **Màn hình rà soát bắt buộc trước khi render cuối**: sửa mốc thời gian, telop, phụ đề, nghe thử giọng TTS từng đoạn và xem trước khung hình có chữ trước khi xuất video dài.
  4. Tải toàn bộ thành phẩm & copy tiêu đề, mô tả, hashtag.

---

## ⚖️ Bản quyền & Đạo đức (Tính năng bắt buộc)

- Bắt buộc tích xác nhận **"Tôi sở hữu video này hoặc đã được chủ sở hữu cho phép"** (kiểm tra ở cả frontend và backend API — thiếu sẽ bị từ chối HTTP 400).
- Ô nhập **"Nguồn video"** tự động chèn dòng ghi nguồn vào phần mô tả xuất ra.
- Nhắc rõ ràng rằng zoom và lật **không đủ** để biến video của người khác thành của mình; khuyến khích thêm giá trị thật (thuyết minh phân tích, bình luận do chính người dùng viết).
- Tự hiển thị nhắc khai báo nội dung AI (và thêm ghi chú vào mô tả) khi bật giọng tổng hợp theo chính sách YouTube/TikTok.
- **Không cung cấp tính năng nhân bản giọng người thật** (`VOICE_CLONING_SUPPORTED = False`).

---

## 🚀 Cài đặt & Chạy nhanh

### 1. Cấu hình biến môi trường

Sao chép file mẫu `.env.example` thành `.env` (không đưa `.env` lên git, không lưu API key trong mã nguồn):

```bash
cp .env.example .env
```

Các biến quan trọng trong `.env`:
- `LLM_PROVIDER`: `openai` (tương thích mọi API chuẩn OpenAI) hoặc `mock` (chạy thử offline không cần key).
- `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`: thông tin gọi LLM.
- `TTS_PROVIDER`: `edge` (dùng Microsoft Edge Neural TTS miễn phí) hoặc `mock` (âm thanh tổng hợp offline cho test).
- `ASR_PROVIDER`: `whisper` (cần cài thêm `faster-whisper` hoặc `openai-whisper`) hoặc `mock`.
- `PREFER_NVENC`: `true` để tự dùng GPU NVIDIA nếu có, tự động fallback về `libx264` nếu không.

---

### 2. Chạy bằng Docker Compose (Khuyến nghị — có sẵn FFmpeg, Tesseract 4 ngôn ngữ & Noto Sans CJK)

```bash
docker compose up --build
```

- Giao diện web: http://localhost:3000
- Backend API & Swagger Docs: http://localhost:8000/docs

---

### 3. Chạy cục bộ (Development)

**Yêu cầu hệ thống:** Python 3.11+, FFmpeg/FFprobe trong `PATH`, Node.js 20+, (tuỳ chọn) Tesseract OCR và font Noto Sans CJK.

**Khởi chạy Backend:**
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
# source .venv/bin/activate

pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload --port 8000
```

**Khởi chạy Frontend:**
```bash
cd frontend
npm install
npm run dev
```
Mở trình duyệt tại http://localhost:5173.

---

## 🎨 Thêm thị trường mới (Preset JSON)

Chỉ cần tạo một file JSON mới trong thư mục `presets/` (ví dụ `presets/th.json` cho Thái Lan), sao chép cấu trúc từ `presets/vn.json` và thay đổi các trường:
- `code`, `name`, `language`, `language_name`
- `font.family`, `font.primary_paths`, `font.cjk_required`
- `telop` (cỡ chữ, màu chữ, màu viền, màu nền nhãn, vị trí, thời lượng intro/outro)
- `thumbnail` (`layout`, `sunburst_rays`, màu sắc, nhãn badge)
- `tts` (`voice`, `rate`, `pitch`, `style`)
- `subtitles` (`style_mode`: `karaoke` hoặc `sentence`, màu chữ/highlight, `alignment: 2`)
- `title_style` (`tone`, `hooks`, `guidelines`)

Hệ thống sẽ tự động nạp preset mới mà không cần sửa mã nguồn!

---

## 📖 Thêm / Sửa bảng thuật ngữ game (Glossary)

Tạo hoặc chỉnh sửa file JSON trong thư mục `glossaries/` (ví dụ `glossaries/my_rpg.json`):

```json
{
  "game": "My RPG",
  "description": "Thuật ngữ riêng cho game My RPG",
  "terms": [
    {
      "source": "Shadow Blade",
      "keep_original": true,
      "translations": {}
    },
    {
      "source": "Boss Raid",
      "keep_original": false,
      "translations": {
        "ja": "ボスレイド",
        "en": "Boss Raid",
        "ko": "보스 레이드",
        "vi": "Đột kích Boss"
      }
    }
  ]
}
```
- Đặt `"keep_original": true` để buộc LLM giữ nguyên tên riêng.
- Điền `"translations"` theo mã ngôn ngữ (`ja`, `en`, `ko`, `vi`) để cố định cách dịch thuật ngữ.

---

## 🧪 Chạy kiểm thử & Tạo video mẫu

**Tạo video game mẫu (12 giây, 1280×720, có caption trắng viền đen góc trên trái và nhạc nền):**
```bash
python backend/scripts/generate_sample_video.py --out data/sample_game_showcase.mp4
```

**Chạy toàn bộ bộ test (`analyze`, `segment`, `translate`, `metadata`, `transform`, `overlay`, `voice`, `subtitles`, `thumbnail`, `export`, API & bản quyền):**
```bash
pytest backend/tests -v
```
