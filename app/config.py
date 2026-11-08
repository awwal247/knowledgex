"""Application configuration.

SQLite is used automatically for local development. Production requires
PostgreSQL and every required secret; startup fails with a clear error
instead of falling back to insecure defaults.
"""
import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or insecure."""


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        raise ConfigError(f"{name} must be an integer")


class BaseConfig:
    ENV_NAME = "base"
    DEBUG = False
    TESTING = False

    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Uploads
    MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 25)
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024
    QUARANTINE_DIR = os.environ.get("QUARANTINE_DIR", str(BASE_DIR / "instance" / "quarantine"))
    LOCAL_STORAGE_DIR = os.environ.get("LOCAL_STORAGE_DIR", str(BASE_DIR / "instance" / "storage"))
    ARCHIVE_MAX_ENTRIES = 200
    ARCHIVE_MAX_EXPANDED_MB = 200
    ARCHIVE_MAX_RATIO = 100
    ARCHIVE_MAX_DEPTH = 2

    # Sessions
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    SESSION_IDLE_MINUTES = _int("SESSION_IDLE_MINUTES", 60)
    SESSION_ABSOLUTE_HOURS = _int("SESSION_ABSOLUTE_HOURS", 12)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=_int("SESSION_ABSOLUTE_HOURS", 12))
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"

    # CSRF
    WTF_CSRF_TIME_LIMIT = 3600 * 8

    # Rate limiting
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True

    # Proxies
    TRUSTED_PROXY_COUNT = _int("TRUSTED_PROXY_COUNT", 0)

    # Legal / consent
    PRIVACY_POLICY_VERSION = os.environ.get("PRIVACY_POLICY_VERSION", "2026-11-draft")
    TERMS_VERSION = os.environ.get("TERMS_VERSION", "2026-11-draft")
    PRIVACY_CONTACT_EMAIL = os.environ.get("PRIVACY_CONTACT_EMAIL", "")

    # External services (server-side only)
    OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
    OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
    EXA_API_KEY = os.environ.get("EXA_API_KEY", "")
    SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
    SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "knowledgex-documents")
    TURNSTILE_SITE_KEY = os.environ.get("CLOUDFLARE_TURNSTILE_SITE_KEY", "")
    TURNSTILE_SECRET_KEY = os.environ.get("CLOUDFLARE_TURNSTILE_SECRET_KEY", "")
    TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

    # Embeddings
    EMBEDDING_PROVIDER = os.environ.get("EMBEDDING_PROVIDER", "")
    EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "")
    EMBEDDING_DIM = _int("EMBEDDING_DIM", 384)

    # Malware scanning
    CLAMAV_HOST = os.environ.get("CLAMAV_HOST", "")
    CLAMAV_PORT = _int("CLAMAV_PORT", 3310)
    SCAN_REQUIRED = _bool("SCAN_REQUIRED", True)

    # Retrieval
    RETRIEVAL_TOP_K = 8
    RETRIEVAL_MIN_SCORE = 0.15
    CHUNK_SIZE_CHARS = 1200
    CHUNK_OVERLAP_CHARS = 150

    @classmethod
    def validate(cls) -> None:
        if not cls.SECRET_KEY:
            raise ConfigError("SECRET_KEY is required")


class DevelopmentConfig(BaseConfig):
    ENV_NAME = "development"
    DEBUG = True
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-not-for-production"
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or (
        "sqlite:///" + str(BASE_DIR / "instance" / "knowledgex-dev.db")
    )
    # Local dev may skip the scanner and Turnstile when they are not configured.
    SCAN_REQUIRED = _bool("SCAN_REQUIRED", False)


class TestingConfig(BaseConfig):
    ENV_NAME = "testing"
    TESTING = True
    SECRET_KEY = "test-secret-key"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = True
    SCAN_REQUIRED = False
    RATELIMIT_ENABLED = False
    TURNSTILE_SECRET_KEY = ""
    TURNSTILE_SITE_KEY = ""


class ProductionConfig(BaseConfig):
    ENV_NAME = "production"
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    PREFERRED_URL_SCHEME = "https"

    REQUIRED_VARS = (
        "SECRET_KEY",
        "DATABASE_URL",
        "OPENROUTER_API_KEY",
        "SUPABASE_URL",
        "SUPABASE_SERVICE_ROLE_KEY",
        "CLOUDFLARE_TURNSTILE_SITE_KEY",
        "CLOUDFLARE_TURNSTILE_SECRET_KEY",
        "EMBEDDING_PROVIDER",
        "EMBEDDING_MODEL",
        "PRIVACY_CONTACT_EMAIL",
    )

    @classmethod
    def validate(cls) -> None:
        missing = [v for v in cls.REQUIRED_VARS if not os.environ.get(v)]
        if missing:
            raise ConfigError("Missing required production settings: " + ", ".join(missing))
        if len(os.environ["SECRET_KEY"]) < 32:
            raise ConfigError("SECRET_KEY must be at least 32 characters in production")
        if not os.environ["DATABASE_URL"].startswith(("postgresql://", "postgresql+psycopg2://", "postgres://")):
            raise ConfigError("DATABASE_URL must point to PostgreSQL in production")
        if cls.SCAN_REQUIRED and not os.environ.get("CLAMAV_HOST"):
            raise ConfigError("CLAMAV_HOST is required when SCAN_REQUIRED is true")


def get_config(name: str | None = None):
    name = (name or os.environ.get("FLASK_ENV") or "development").lower()
    mapping = {
        "development": DevelopmentConfig,
        "testing": TestingConfig,
        "production": ProductionConfig,
    }
    if name not in mapping:
        raise ConfigError(f"Unknown FLASK_ENV: {name}")
    cfg = mapping[name]
    cfg.validate()
    return cfg
