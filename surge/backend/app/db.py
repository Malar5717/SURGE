import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

DATABASE_URL = os.environ["DATABASE_URL"]
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", DATABASE_URL)
SENSITIVE_ENABLED = (
    os.environ.get("SENSITIVE_ENABLED", "false").strip().lower() == "true"
)
OWNER_HANDLE = os.environ.get("OWNER_HANDLE", "").strip()
MODERATION_API_KEY = os.environ.get("MODERATION_API_KEY", "").strip()
GRIEVANCE_CONTACT = os.environ.get("GRIEVANCE_CONTACT", "").strip()
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "").strip()
DOCS_ENABLED = os.environ.get("DOCS_ENABLED", "true").strip().lower() == "true"
TRUST_PROXY_HEADERS = (
    os.environ.get("TRUST_PROXY_HEADERS", "false").strip().lower() == "true"
)
UPLOAD_DIR = Path(
    os.environ.get("UPLOAD_DIR", Path(__file__).resolve().parent.parent / "uploads")
)
STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local").strip().lower()
R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID", "").strip()
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET = os.environ.get("R2_BUCKET", "").strip()
BLUR_FACES = os.environ.get("BLUR_FACES", "true").strip().lower() == "true"
FACE_MODEL_PATH = os.environ.get("FACE_MODEL_PATH", "").strip() or str(
    Path(__file__).resolve().parent.parent
    / "models"
    / "face_detection_yunet_2026may.onnx"
)
FACE_SCORE_MIN = float(os.environ.get("FACE_SCORE_MIN", "0.6"))

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_session():
    """Yield a database session for one request."""
    with SessionLocal() as session:
        yield session
