# Quy tắc phát triển dự án Cpen Marketing Multi-Agent

## 1. Ngôn ngữ & Môi trường
- Sử dụng **Python 3**.
- Luôn kích hoạt và chạy mọi lệnh Python/script trong môi trường ảo `venv` (`.\venv\Scripts\Activate.ps1` trên Windows).

## 2. Phong cách code
- Viết code sạch, tường minh, dễ hiểu, có **type hints** đầy đủ cho tham số và giá trị trả về.
- Không viết comment dư thừa giải thích những dòng code đã tự rõ nghĩa.
- Không bọc `try/except` tràn lan khi đang xây dựng logic cốt lõi để tránh che giấu lỗi thật; chỉ xử lý ngoại lệ ở biên nhập/xuất hoặc khi có lý do rõ ràng.

## 3. Kiến trúc hệ thống
- **Agents (`agents/`):** Mỗi Agent nằm độc lập trong một file riêng thuộc thư mục `agents/`.
- **Tools (`tools/`):** Các công cụ và tiện ích dùng chung nằm trong thư mục `tools/`.
- **Data (`data/`):** Toàn bộ dữ liệu trung gian và đầu ra giữa các Agent được lưu dưới dạng JSON chuẩn **UTF-8** (`ensure_ascii=False`, `encoding="utf-8"`) trong thư mục `data/`.

## 4. SDK & Structured Outputs
- Luôn sử dụng thư viện chính thức **`google-genai`** (`from google import genai`) kết hợp với **`pydantic`** (`response_mime_type="application/json"`, `response_schema=...`) để ép kiểu đầu ra (Structured Outputs) nhất quán giữa các Agent.
