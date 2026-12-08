"""
Thiết lập kết nối cơ sở dữ liệu SQLite (SQLAlchemy) cho e-Traffic AI.
Thuộc thư mục: backend/database.py
"""

from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session

from backend.settings import settings

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    future=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """Dependency cung cấp phiên làm việc DB cho mỗi request FastAPI."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Khởi tạo toàn bộ bảng dữ liệu nếu chưa tồn tại."""
    # Import models để SQLAlchemy đăng ký đầy đủ metadata
    from backend import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
