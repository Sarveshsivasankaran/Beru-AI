"""
Beru Configuration — Load from environment variables or .env
"""

import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # ── LLM Settings ──────────────────────────────────────────────────────────
    # Set OPENAI_API_KEY to use GPT-4o-mini, otherwise falls back to Ollama
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "").strip()
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "kimi-k2.5:cloud").strip()
    OLLAMA_API_KEY: str = os.getenv("OLLAMA_API_KEY", "").strip()
    OLLAMA_HOST: str = os.getenv("OLLAMA_HOST", "https://ollama.com").strip()

    # ── Telegram Bot ──────────────────────────────────────────────────────────
    # Get token from: https://t.me/BotFather
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")

    # ── Web Server ────────────────────────────────────────────────────────────
    PORT: int = int(os.getenv("PORT", "8000"))
    HOST: str = os.getenv("HOST", "0.0.0.0")

    # ── Memory Settings ───────────────────────────────────────────────────────
    MAX_HISTORY_MESSAGES: int = int(os.getenv("MAX_HISTORY_MESSAGES", "20"))
    SECRET_KEY: str = os.getenv("SECRET_KEY", "beru-shadow-monarch-secret-key-999")

    # ── Google Auth ───────────────────────────────────────────────────────────
    # Get from: https://console.cloud.google.com/
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "")
