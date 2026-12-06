"""
Beru Configuration — Load from environment variables or .env
"""

import os
import secrets
from dotenv import load_dotenv

load_dotenv()


class Config:
    # ── LLM Settings ──────────────────────────────────────────────────────────
    # Set OPENAI_API_KEY to use GPT-4o-mini, otherwise falls back to OpenRouter / Ollama
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "").strip()
    OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "").strip()
    OPENROUTER_DEFAULT_MODEL: str = os.getenv("OPENROUTER_DEFAULT_MODEL", "openrouter/free").strip()
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "kimi-k2.5:cloud").strip()
    OLLAMA_HOST: str = os.getenv("OLLAMA_HOST", "https://ollama.com").strip()

    # Transcription Settings
    WHISPER_MODEL: str = os.getenv("WHISPER_MODEL", "base").strip()

    # ── Web Server ────────────────────────────────────────────────────────────
    PORT: int = int(os.getenv("PORT", "8000"))
    HOST: str = os.getenv("HOST", "127.0.0.1").strip()

    # ── Memory & Local Fallback Storage ───────────────────────────────────────
    MAX_HISTORY_MESSAGES: int = int(os.getenv("MAX_HISTORY_MESSAGES", "20"))
    LOCAL_DB_PATH: str = os.getenv("LOCAL_DB_PATH", "beru.db").strip()

    # ── Security Settings ─────────────────────────────────────────────────────
    # Use strong random secret key - requires generation on first run
    _default_secret = os.getenv("SECRET_KEY", "").strip()
    if not _default_secret or len(_default_secret) < 32:
        _default_secret = secrets.token_urlsafe(32)
        print(
            "⚠️  WARNING: Generated new ephemeral SECRET_KEY. Set a 32+ char SECRET_KEY in .env for persistent sessions."
        )
    SECRET_KEY: str = _default_secret

    # ── Google Auth ───────────────────────────────────────────────────────────
    # Get from: https://console.cloud.google.com/
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()

    # ── CORS Settings ─────────────────────────────────────────────────────────
    ALLOWED_ORIGINS: list = list(
        dict.fromkeys(
            origin.strip()
            for origin in os.getenv(
                "ALLOWED_ORIGINS",
                "http://localhost:8000,http://127.0.0.1:8000,https://beru-ai.onrender.com,https://beru-ai-web.onrender.com",
            ).split(",")
            if origin.strip()
        )
    )

    # ── Rate Limiting ─────────────────────────────────────────────────────────
    RATE_LIMIT_ENABLED: bool = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
    RATE_LIMIT_REQUESTS: int = int(os.getenv("RATE_LIMIT_REQUESTS", "100"))  # requests
    RATE_LIMIT_PERIOD: int = int(os.getenv("RATE_LIMIT_PERIOD", "60"))  # seconds

    # ── Supabase Configuration ────────────────────────────────────────────────
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "").strip()
    SUPABASE_SERVICE_KEY: str = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
    
    # ── Database Pool Settings ──────────────────────────────────────────────
    DB_POOL_MIN: int = int(os.getenv("DB_POOL_MIN", "1"))
    DB_POOL_MAX: int = int(os.getenv("DB_POOL_MAX", "10"))

    # ── Database URL with Auto-Patching ──────────────────────────────────────
    # Senior Fix: Compute the final DATABASE_URL with auto-patching inside the class definition
    _raw_url = os.getenv("DATABASE_URL", "").strip()
    if _raw_url and ("supabase.co" in _raw_url or "supabase.com" in _raw_url):
        if "sslmode=" not in _raw_url:
            _separator = "&" if "?" in _raw_url else "?"
            DATABASE_URL = f"{_raw_url}{_separator}sslmode=require"
        else:
            DATABASE_URL = _raw_url
    else:
        DATABASE_URL = _raw_url

    # ── Security Headers ─────────────────────────────────────────────────────
    ENABLE_HSTS: bool = (
        os.getenv("ENABLE_HSTS", "false").lower() == "true"
    )  # Set true for HTTPS
    HSTS_MAX_AGE: int = int(os.getenv("HSTS_MAX_AGE", "31536000"))  # 1 year

    # ── Request Settings ─────────────────────────────────────────────────────
    MAX_REQUEST_SIZE: int = int(os.getenv("MAX_REQUEST_SIZE", "5242880"))  # 5MB
    REQUEST_TIMEOUT: int = int(os.getenv("REQUEST_TIMEOUT", "45"))  # seconds

    # ── CSRF Protection ──────────────────────────────────────────────────────
    CSRF_PROTECTION_ENABLED: bool = (
        os.getenv("CSRF_PROTECTION_ENABLED", "true").lower() == "true"
    )

    # ── Session Security ─────────────────────────────────────────────────────
    SESSION_SECURE: bool = (
        os.getenv("SESSION_SECURE", "false").lower() == "true"
    )  # Set true for HTTPS
    SESSION_HTTPONLY: bool = os.getenv("SESSION_HTTPONLY", "true").lower() == "true"
    SESSION_SAMESITE: str = os.getenv("SESSION_SAMESITE", "lax")
    SESSION_MAX_AGE: int = int(os.getenv("SESSION_MAX_AGE", "86400"))  # 24 hours

    # ── Logging ───────────────────────────────────────────────────────────────
    LOG_SECURITY_EVENTS: bool = (
        os.getenv("LOG_SECURITY_EVENTS", "true").lower() == "true"
    )
    LOG_FAILED_AUTH: bool = os.getenv("LOG_FAILED_AUTH", "true").lower() == "true"
