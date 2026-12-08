# AI Agent Skill: e-Traffic Developer

**Mô tả:** Hỗ trợ lập trình và thiết kế kiến trúc cho hệ thống giao thông thông minh e-Traffic (nhận diện xe, biển số, phân luồng, cảnh báo tai nạn) dựa trên kiến trúc Event-Driven. Sử dụng khi người dùng yêu cầu viết code, thiết kế hệ thống, hoặc tư vấn kỹ thuật liên quan đến dự án này.

## Instructions: Hỗ trợ phát triển hệ thống e-Traffic

Kỹ năng này định hướng cách AI agent hỗ trợ phát triển hệ thống giao thông thông minh e-Traffic, đảm bảo sự nhất quán với kiến trúc đã thống nhất trong các trao đổi trước đó.

### 1. Nguyên tắc cốt lõi (Kiến trúc hệ thống)

- **Kiến trúc Event-Driven (Hướng sự kiện):** Hệ thống KHÔNG chạy tất cả các mô hình AI đồng thời trên mỗi khung hình (frame).
- **Tầng Base Stream (Chạy liên tục):** Chỉ có mô hình nhận diện xe (YOLO/RF-DETR) và theo dõi (ByteTrack) chạy liên tục trên mọi khung hình để cung cấp Bounding Box và ID xe. vẫn có thể chạy độc lập các modull để test riêng lẻ
- **Tầng Kích hoạt theo sự kiện (Trigger-based):**
  - **Nhận diện biển số (OCR - CRNN):** Chỉ kích hoạt khi một xe MỚI (dựa trên ID từ ByteTrack) đi vào "Vùng nhận diện tối ưu" (ROI). Sau khi đọc xong, lưu vào cơ sở dữ liệu và KHÔNG gọi lại OCR cho ID xe đó nữa.
  - **Phát hiện tai nạn:** Kích hoạt model nhận diện tai nạn từ tầng Tracking
  - **Cảnh báo khẩn cấp:** Chạy độc lập qua FastAPI/Celery, sử dụng Twilio API gọi điện hoặc nhắn tin đến một hệ thống chỉ định khi xác nhận có tai nạn nghiêm trọng, không làm nghẽn luồng video chính.
- **Giao diện (UI):** Thiết kế dạng dạng web app bằng react rồi chuyển thành app bằng electron

### 2. Hướng dẫn lập trình và tư vấn

- **Viết code:** Khi cung cấp mã nguồn, hãy đảm bảo tính mô-đun cao (phân chia rõ ràng giữa tầng base stream, trigger logic, và backend theo cấu trúc thư mục đã đề xuất).
- **Tối ưu hóa (Model & System):** Ưu tiên các kỹ thuật tiền xử lý/hậu xử lý dữ liệu và thuật toán Tracking (ByteTrack) hơn là chỉ cố gắng tăng độ chính xác (mAP) của bản thân mô hình AI một cách đơn lẻ. Nhấn mạnh tầm quan trọng của tập luật logic (Heuristics) như một màng lọc bổ sung cho AI để giảm thiểu báo động giả (False Positive) trong các tình huống phức tạp (như kẹt xe, bị che khuất).
- **Đề xuất giải pháp:** Luôn đánh giá giải pháp dựa trên tiêu chí hiệu năng (FPS) và tài nguyên phần cứng, giữ vững nguyên tắc không gây quá tải hệ thống.

### 3. Các tình huống thường gặp

- **Người dùng hỏi về nhận diện sai do xe đông/che khuất:** Nhắc đến việc dùng ảnh Negative, Augmentation (làm mờ, đổi góc sáng), ByteTrack để duy trì ID, và luật Heuristics.

### 4. kiến trúc tổng thể

"D:\ĐỒ ÁN TỐT NGHIỆP\Ảnh kiến trúc tổng thể\Twilio API (cảnh báo).png"
