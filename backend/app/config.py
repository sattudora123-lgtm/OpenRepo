import os
from pathlib import Path
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"
UPLOAD_DIR = STORAGE_DIR / "uploads"
REPOS_DIR = STORAGE_DIR / "repos"
BACKUPS_DIR = STORAGE_DIR / "backups"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
REPOS_DIR.mkdir(parents=True, exist_ok=True)
BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

class Settings(BaseModel):
    PROJECT_NAME: str = "RepoMap API"
    VERSION: str = "1.1.0"
    API_V1_STR: str = "/api/v1"

    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'repomap.db'}")

    # Upload limits
    MAX_UPLOAD_SIZE_BYTES: int = 50 * 1024 * 1024  # 50 MB zip
    MAX_EXTRACTED_SIZE_BYTES: int = 200 * 1024 * 1024  # 200 MB extracted
    MAX_FILE_COUNT: int = 10000
    MAX_SINGLE_FILE_BYTES: int = 10 * 1024 * 1024  # 10 MB per source file
    MAX_DECOMPRESSION_RATIO: float = 100.0  # Zip bomb safety ratio

    # Optional server-side fallback keys. The UI's BYOK headers always win.
    OPENAI_API_KEY: str | None = os.getenv("OPENAI_API_KEY", None)
    GEMINI_API_KEY: str | None = os.getenv("GEMINI_API_KEY", None)
    NVIDIA_API_KEY: str | None = os.getenv("NVIDIA_API_KEY", None)
    ANTHROPIC_API_KEY: str | None = os.getenv("ANTHROPIC_API_KEY", None)
    DEEPSEEK_API_KEY: str | None = os.getenv("DEEPSEEK_API_KEY", None)
    OPENROUTER_API_KEY: str | None = os.getenv("OPENROUTER_API_KEY", None)
    XAI_API_KEY: str | None = os.getenv("XAI_API_KEY", None)
    GROQ_API_KEY: str | None = os.getenv("GROQ_API_KEY", None)

settings = Settings()
