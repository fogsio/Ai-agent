"""Environment-driven settings. Never hardcode production secrets here."""
from __future__ import annotations

import base64
import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    app_name: str = "Self-Evolving AI"
    app_version: str = "0.1.0"
    env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development"))
    secret_key: str = field(default_factory=lambda: os.getenv("APP_SECRET_KEY", ""))
    data_encryption_key: str = field(default_factory=lambda: os.getenv("DATA_ENCRYPTION_KEY", ""))
    previous_data_encryption_keys: list[str] = field(
        default_factory=lambda: [k for k in os.getenv("DATA_ENCRYPTION_KEY_PREVIOUS", "").split(",") if k]
    )
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", ""))
    frontend_url: str = field(default_factory=lambda: os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/"))
    backend_url: str = field(default_factory=lambda: os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/"))
    cookie_secure: bool = field(default_factory=lambda: _bool("COOKIE_SECURE", False))
    cookie_name: str = "se_session"
    session_ttl_hours: int = field(default_factory=lambda: int(os.getenv("SESSION_TTL_HOURS", "168")))
    google_client_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))
    google_redirect_uri: str = field(
        default_factory=lambda: os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/auth/google/callback")
    )
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", str(ROOT / "data"))))
    model_dir: Path = field(default_factory=lambda: Path(os.getenv("MODEL_DIR", str(ROOT / "data" / "models"))))
    export_dir: Path = field(default_factory=lambda: Path(os.getenv("EXPORT_DIR", str(ROOT / "data" / "exports"))))
    workspace_dir: Path = field(default_factory=lambda: Path(os.getenv("WORKSPACE_DIR", str(ROOT / "data" / "workspace"))))
    sandbox_dir: Path = field(default_factory=lambda: Path(os.getenv("SANDBOX_DIR", str(ROOT / "sandbox"))))
    seed_corpus_path: Path = field(
        default_factory=lambda: Path(os.getenv("SEED_CORPUS_PATH", str(ROOT / "datasets" / "seed_corpus.jsonl")))
    )
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: int(os.getenv("SMTP_PORT", "587")))
    smtp_user: str = field(default_factory=lambda: os.getenv("SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: os.getenv("SMTP_PASSWORD", ""))
    smtp_from: str = field(default_factory=lambda: os.getenv("SMTP_FROM", "no-reply@localhost"))
    export_ttl_hours: int = field(default_factory=lambda: int(os.getenv("EXPORT_TTL_HOURS", "24")))
    auth_rate_limit: int = field(default_factory=lambda: int(os.getenv("AUTH_RATE_LIMIT", "12")))
    auth_rate_window_minutes: int = field(default_factory=lambda: int(os.getenv("AUTH_RATE_WINDOW_MINUTES", "15")))
    auth_event_retention_days: int = field(default_factory=lambda: int(os.getenv("AUTH_EVENT_RETENTION_DAYS", "180")))
    # Optional Cloud AI brain with native internet search. Empty key keeps the local engine only.
    cloud_ai_enabled: bool = field(default_factory=lambda: _bool("CLOUD_AI_ENABLED", False))
    cloud_ai_provider: str = field(default_factory=lambda: os.getenv("CLOUD_AI_PROVIDER", "openai").strip().lower())
    cloud_ai_model: str = field(default_factory=lambda: os.getenv("CLOUD_AI_MODEL", "").strip())
    cloud_ai_base_url: str = field(default_factory=lambda: os.getenv("CLOUD_AI_BASE_URL", "").strip().rstrip("/"))
    cloud_ai_api_key: str = field(default_factory=lambda: os.getenv("CLOUD_AI_API_KEY", "").strip())
    cloud_ai_web_search: bool = field(default_factory=lambda: _bool("CLOUD_AI_WEB_SEARCH", True))
    cloud_ai_timeout_seconds: int = field(default_factory=lambda: int(os.getenv("CLOUD_AI_TIMEOUT_SECONDS", "90")))
    max_upload_mb: int = field(default_factory=lambda: int(os.getenv("MAX_UPLOAD_MB", "5")))
    training_max_steps: int = field(default_factory=lambda: int(os.getenv("TRAINING_MAX_STEPS", "400")))
    training_default_steps: int = field(default_factory=lambda: int(os.getenv("TRAINING_DEFAULT_STEPS", "160")))
    worker_poll_seconds: float = field(default_factory=lambda: float(os.getenv("WORKER_POLL_SECONDS", "1.0")))
    worker_timeout_seconds: int = field(default_factory=lambda: int(os.getenv("WORKER_TIMEOUT_SECONDS", "900")))
    enable_worker_in_app: bool = field(default_factory=lambda: _bool("ENABLE_WORKER_IN_APP", False))
    docs_enabled: bool = field(default_factory=lambda: _bool("DOCS_ENABLED", True))

    def prepare(self) -> None:
        for p in (self.data_dir, self.model_dir, self.export_dir, self.workspace_dir, self.sandbox_dir):
            p.mkdir(parents=True, exist_ok=True)
        if not self.secret_key:
            if self.env == "production":
                raise RuntimeError("APP_SECRET_KEY must be set in production")
            self.secret_key = self._dev_secret("dev_app_secret")
        if not self.data_encryption_key:
            if self.env == "production":
                raise RuntimeError("DATA_ENCRYPTION_KEY must be set in production")
            self.data_encryption_key = self._dev_secret("dev_data_encryption_key", key=True)
        if not self.database_url:
            self.database_url = f"sqlite:///{(self.data_dir / 'app.db').as_posix()}"
        if self.env == "production":
            if len(self.secret_key) < 32:
                raise RuntimeError("APP_SECRET_KEY is too short")
            self._validate_key(self.data_encryption_key)

    def _dev_secret(self, name: str, key: bool = False) -> str:
        path = self.data_dir / name
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        value = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode() if key else secrets.token_urlsafe(48)
        path.write_text(value, encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return value

    @staticmethod
    def _validate_key(value: str) -> None:
        try:
            raw = base64.urlsafe_b64decode(value)
        except Exception as exc:  # pragma: no cover - config validation
            raise RuntimeError("DATA_ENCRYPTION_KEY must be url-safe base64") from exc
        if len(raw) != 32:
            raise RuntimeError("DATA_ENCRYPTION_KEY must decode to 32 bytes")

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.prepare()
    return settings


def reset_settings_cache() -> None:
    get_settings.cache_clear()
