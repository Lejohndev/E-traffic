"""
Cấu hình trung tâm cho FastAPI Backend (đọc từ file .env và utils/config.py).
Thuộc thư mục: backend/settings.py
"""

import os
import sys
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

# Đảm bảo import được các module từ thư mục gốc Core
BACKEND_DIR = Path(__file__).resolve().parent
CORE_DIR = BACKEND_DIR.parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))


class Settings(BaseSettings):
    """Cấu hình ứng dụng FastAPI Backend e-Traffic AI."""

    model_config = SettingsConfigDict(
        env_file=str(CORE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App & Server
    APP_NAME: str = "e-Traffic AI Backend API"
    APP_VERSION: str = "1.0.0"
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    CORS_ORIGINS: str = "*"  # Hỗ trợ React Dev Server & Electron app

    # Database (SQLite mặc định nằm trong Core/data/etraffic.db)
    DATABASE_URL: str = f"sqlite:///{(CORE_DIR / 'data' / 'etraffic.db').as_posix()}"

    # Celery / Redis (tự động fallback sang FastAPI BackgroundTasks nếu Redis chưa bật)
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"
    USE_CELERY: bool = True

    # Telegram Bot — hỗ trợ 3 Bot & 3 tài khoản/nhóm riêng cho từng loại cảnh báo
    # (Legacy TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID vẫn giữ làm fallback nếu chưa tách riêng)
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: str = ""
    TELEGRAM_FLOW_BOT_TOKEN: str = ""
    TELEGRAM_FLOW_CHAT_ID: str = ""
    TELEGRAM_VIOLATION_BOT_TOKEN: str = ""
    TELEGRAM_VIOLATION_CHAT_ID: str = ""
    TELEGRAM_ACCIDENT_BOT_TOKEN: str = ""
    TELEGRAM_ACCIDENT_CHAT_ID: str = ""

    # Thư mục lưu trữ dữ liệu & upload
    UPLOAD_DIR: str = str(CORE_DIR / "data" / "raw_videos" / "uploads")
    EVIDENCE_DIR: str = str(CORE_DIR / "data" / "lincense_data" / "violations")
    ACCIDENT_EVIDENCE_DIR: str = str(CORE_DIR / "data" / "accident_evidence")
    RED_LIGHT_CSV_PATH: str = str(CORE_DIR / "data" / "lincense_data" / "red_light_violations.csv")
    ROI_CONFIG_PATH: str = str(CORE_DIR / "data" / "roi_config.json")

    @property
    def cors_origin_list(self) -> List[str]:
        if self.CORS_ORIGINS.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def telegram_configured(self) -> bool:
        return any([
            bool(self.TELEGRAM_FLOW_BOT_TOKEN and self.TELEGRAM_FLOW_CHAT_ID),
            bool(self.TELEGRAM_VIOLATION_BOT_TOKEN and self.TELEGRAM_VIOLATION_CHAT_ID),
            bool(self.TELEGRAM_ACCIDENT_BOT_TOKEN and self.TELEGRAM_ACCIDENT_CHAT_ID),
            bool(self.TELEGRAM_BOT_TOKEN and self.TELEGRAM_CHAT_ID),
        ])


settings = Settings()

# Tạo sẵn các thư mục cần thiết
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
os.makedirs(settings.EVIDENCE_DIR, exist_ok=True)
os.makedirs(settings.ACCIDENT_EVIDENCE_DIR, exist_ok=True)
