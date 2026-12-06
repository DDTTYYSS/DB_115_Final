"""設定：環境變數優先，其次專案根目錄的 .env，最後是預設值。"""
import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    for path in (BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://toilet:toilet@localhost:5433/toilet")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "toilet_logs")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me-before-deploying-0123456789")
JWT_EXPIRE_DAYS = 7

CORS_ORIGINS = ["http://localhost:5173", "http://localhost:5174",
                "http://127.0.0.1:5173", "http://127.0.0.1:5174"]

UPLOAD_DIR = BACKEND_DIR / "uploads"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

# 同一目標累積這麼多筆檢舉就自動隱藏
REPORT_HIDE_THRESHOLD = 3
