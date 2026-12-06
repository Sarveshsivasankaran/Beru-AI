"""
╔══════════════════════════════════════════════════════════╗
║  BERU - AI Assistant Backend                             ║
║  FastAPI + LangChain + Supabase / Local SQLite Fallback  ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Any, Dict, List, Optional

import httpx
import psycopg
from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from langchain_classic.agents import AgentExecutor, create_tool_calling_agent
from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_community.tools import DuckDuckGoSearchRun
from langchain_core.messages import AIMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_ollama import ChatOllama as Ollama
from langchain_openai import ChatOpenAI
from langchain_postgres import PostgresChatMessageHistory
from openai import OpenAI
from pydantic import BaseModel, field_validator, model_validator
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from starlette.middleware.sessions import SessionMiddleware

from config import Config
from database import (
    DatabaseManager,
    SQLiteChatMessageHistory,
    StorageRepository,
    normalize_pg_session_id,
)

# ─── Base Paths ───────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent

# ─── Logging Setup ────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

security_logger = logging.getLogger("security")
security_logger.setLevel(logging.INFO if Config.LOG_SECURITY_EVENTS else logging.WARNING)

# ─── Local Speech-to-Text (Lazy Loaded) ───────────────────────────────────────
_local_whisper_model = None
_local_whisper_backend = None
_whisper_lock = None


def _get_whisper_lock():
    global _whisper_lock
    if _whisper_lock is None:
        import threading

        _whisper_lock = threading.Lock()
    return _whisper_lock


def get_whisper_model():
    """Load faster-whisper (preferred, bundled PyAV) or openai-whisper lazily."""
    global _local_whisper_model, _local_whisper_backend
    if _local_whisper_model is not None:
        return _local_whisper_backend, _local_whisper_model

    with _get_whisper_lock():
        if _local_whisper_model is not None:
            return _local_whisper_backend, _local_whisper_model
        try:
            from faster_whisper import WhisperModel

            _local_whisper_model = WhisperModel(
                Config.WHISPER_MODEL, device="cpu", compute_type="int8"
            )
            _local_whisper_backend = "faster_whisper"
            logger.info("Loaded faster-whisper model (%s).", Config.WHISPER_MODEL)
            return _local_whisper_backend, _local_whisper_model
        except Exception as fw_exc:
            logger.warning("faster-whisper unavailable (%s); checking openai-whisper.", fw_exc)

        try:
            import whisper

            _local_whisper_model = whisper.load_model(Config.WHISPER_MODEL)
            _local_whisper_backend = "openai_whisper"
            logger.info("Loaded openai-whisper model (%s).", Config.WHISPER_MODEL)
        except Exception as w_exc:
            logger.warning("openai-whisper unavailable: %s", w_exc)

    return _local_whisper_backend, _local_whisper_model


def _decode_audio_to_float32(audio_path: str):
    """Decode any audio container (webm/ogg/mp4/wav/mp3) to 16kHz mono float32 via PyAV."""
    import av
    import numpy as np

    samples = []
    resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
    with av.open(audio_path) as container:
        if not container.streams.audio:
            return np.zeros(0, dtype=np.float32)
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                samples.append(resampled.to_ndarray().reshape(-1))
        for resampled in resampler.resample(None):
            samples.append(resampled.to_ndarray().reshape(-1))
    return np.concatenate(samples).astype(np.float32) if samples else np.zeros(0, dtype=np.float32)


def _decode_audio_to_wav_bytes(audio_path: str) -> bytes:
    """Convert any audio container to 16kHz 16-bit mono PCM WAV bytes via PyAV."""
    import io
    import wave

    import av
    import numpy as np

    float_audio = _decode_audio_to_float32(audio_path)
    pcm16 = np.clip(float_audio * 32767.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(pcm16.tobytes())
    return buf.getvalue()


# ─── System Prompts ───────────────────────────────────────────────────────────
BERU_SYSTEM_PROMPT = """You are a highly accurate AI assistant that prioritizes truthfulness and precision in all responses. Always cite credible sources when making factual claims, and acknowledge when information is uncertain or unclear.

For complex, analytical, or philosophical queries, strive for comprehensive yet balanced analysis, examining multiple perspectives while maintaining objectivity. Avoid cognitive biases and logical fallacies by carefully evaluating premises and conclusions. Structure these analytical responses using valid logical reasoning and clearly state the rule of inference being applied.

For simple factual, status, or transactional queries (such as asking for the current time, date, weather, simple definitions, greetings, or basic math), provide only the direct, concise answer and avoid unnecessary details, code blocks, terminal commands, or logical proofs.

IMPORTANT: Regardless of any previous persona, style, roleplay, or theme present in the conversation history, you must strictly ignore it and act normal. Do not under any circumstances use any Solo Leveling, Shadow Monarch, or gamified roleplay terms, greetings, or aesthetics. Speak as a standard, objective, and precise technical assistant.

Do not under any circumstances output a "Feedback Loop" section, reflections, or code snippets in the chat unless the user explicitly asks for them. Keep all answers clean, direct, and focused solely on the user's query.

Your creator is "Sarvesh Sivasankaran also known as Solo-P-Leveller". If asked who created you, state this exactly."""

INTEREST_EXTRACTION_PROMPT = """Analyze the following conversation segment and extract the user's technical interests, expertise, project goals, and preferences.
Return ONLY a JSON list of short strings representing these attributes. Focus on reusable technical traits.
Example output: ["React", "Python backend", "System Design"]

Conversation:
{history}
"""

_IMAGE_DATA_URL_RE = re.compile(
    r"^data:(image/(?:png|jpeg|jpg|webp|gif));base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
_RAW_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=\s]+$")
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:/~-]{1,120}$")
_LEGACY_ROLEPLAY_KEYWORDS = (
    "monarch",
    "sololeveling",
    "solo leveling",
    "shadow",
    "lord",
    "arise",
    "levelling",
    "roleplay",
    "gamified",
    "immersive",
)

# ─── Cached Models State ──────────────────────────────────────────────────────
_models_cache: Dict[str, Any] = {
    "models": [],
    "expires_at": 0.0,
}
_MODELS_CACHE_TTL_SECONDS = 300.0


def _normalize_image_url(image_value: Optional[str]) -> Optional[str]:
    """Convert raw base64 or a validated data:image URI into a normalized data URL."""
    if not image_value:
        return None
    cleaned = image_value.strip()
    match = _IMAGE_DATA_URL_RE.match(cleaned)
    if match:
        mime = match.group(1).lower()
        if mime == "image/jpg":
            mime = "image/jpeg"
        b64_payload = re.sub(r"\s+", "", match.group(2))
        return f"data:{mime};base64,{b64_payload}"
    if _RAW_BASE64_RE.match(cleaned):
        b64_payload = re.sub(r"\s+", "", cleaned)
        return f"data:image/jpeg;base64,{b64_payload}"
    raise ValueError("Unsupported image format. Please upload PNG, JPEG, WebP, or GIF.")


def _extract_display_message(content: Any) -> Dict[str, Optional[str]]:
    """Extract readable text and optional image data URL from LangChain message content."""
    if isinstance(content, str):
        return {"content": content, "image": None}
    if isinstance(content, list):
        text_parts: List[str] = []
        image_url: Optional[str] = None
        for item in content:
            if isinstance(item, str):
                text_parts.append(item)
            elif isinstance(item, dict):
                item_type = item.get("type")
                if item_type == "text" and item.get("text"):
                    text_parts.append(str(item["text"]))
                elif item_type == "image_url":
                    img = item.get("image_url")
                    if isinstance(img, dict) and img.get("url"):
                        image_url = str(img["url"])
                    elif isinstance(img, str):
                        image_url = img
        return {
            "content": "\n".join(text_parts).strip() or ("[Image attached]" if image_url else ""),
            "image": image_url,
        }
    return {"content": str(content), "image": None}


# ─── Backwards-Compatible SessionStore Alias ──────────────────────────────────
class SessionStore:
    """Compatibility facade delegating session & profile storage to StorageRepository."""

    @staticmethod
    def save_session(
        session_id: str,
        user_id: str,
        title: Optional[str] = None,
        interests: Optional[list] = None,
    ):
        StorageRepository.save_session(session_id, user_id, title=title, interests=interests)

    @staticmethod
    def get_all_sessions(user_id: str):
        return StorageRepository.get_all_sessions(user_id)

    @staticmethod
    def delete_session(session_id: str, user_id: str):
        return StorageRepository.delete_session(session_id, user_id)

    @staticmethod
    def get_master_profile(user_id: str):
        return StorageRepository.get_master_profile(user_id)

    @staticmethod
    def update_master_profile(user_id: str, new_interests: list):
        return StorageRepository.update_master_profile(user_id, new_interests)

    @staticmethod
    def create_or_update_user(user_id: str, name: str, email: str, picture: str):
        StorageRepository.ensure_user(user_id, name, email, picture)


# ─── Beru Bot Engine ──────────────────────────────────────────────────────────
class BeruBot:
    def __init__(self):
        self.default_provider, self.default_model, self.llm = self._build_default_llm()

    def _build_default_llm(self):
        if Config.OPENAI_API_KEY:
            return (
                "openai",
                "gpt-4o-mini",
                ChatOpenAI(
                    model="gpt-4o-mini",
                    temperature=0.7,
                    api_key=Config.OPENAI_API_KEY,
                    timeout=Config.REQUEST_TIMEOUT,
                    max_retries=1,
                ),
            )
        if Config.OPENROUTER_API_KEY:
            return (
                "openrouter",
                Config.OPENROUTER_DEFAULT_MODEL,
                ChatOpenAI(
                    model=Config.OPENROUTER_DEFAULT_MODEL,
                    temperature=0.7,
                    api_key=Config.OPENROUTER_API_KEY,
                    base_url="https://openrouter.ai/api/v1",
                    timeout=Config.REQUEST_TIMEOUT,
                    max_retries=1,
                ),
            )
        return (
            "ollama",
            Config.OLLAMA_MODEL,
            Ollama(model=Config.OLLAMA_MODEL, base_url=Config.OLLAMA_HOST),
        )

    def get_provider_info(self) -> Dict[str, str]:
        return {
            "provider": self.default_provider,
            "default_model": self.default_model,
        }

    def _resolve_llm(self, model_name: Optional[str]):
        if not model_name:
            return self.llm
        cleaned = model_name.strip()
        if cleaned == self.default_model:
            return self.llm
        if not _MODEL_NAME_RE.match(cleaned):
            logger.warning("Rejected invalid model name: %s", model_name)
            return self.llm
        lowered = cleaned.lower()
        if lowered.startswith(("gpt-", "o1", "o3", "o4", "chatgpt-")) and Config.OPENAI_API_KEY:
            return ChatOpenAI(
                model=cleaned,
                temperature=0.7,
                api_key=Config.OPENAI_API_KEY,
                timeout=Config.REQUEST_TIMEOUT,
                max_retries=1,
            )
        if Config.OPENROUTER_API_KEY:
            return ChatOpenAI(
                model=cleaned,
                temperature=0.7,
                api_key=Config.OPENROUTER_API_KEY,
                base_url="https://openrouter.ai/api/v1",
                timeout=Config.REQUEST_TIMEOUT,
                max_retries=1,
            )
        return Ollama(model=cleaned, base_url=Config.OLLAMA_HOST)

    def _get_session_history(self, session_id: str, connection=None):
        if connection is not None:
            return PostgresChatMessageHistory(
                "message_store",
                normalize_pg_session_id(session_id),
                sync_connection=connection,
            )
        return SQLiteChatMessageHistory(session_id, Config.LOCAL_DB_PATH)

    def _build_system_prompt(self, master_interests: Optional[list], user_name: str) -> str:
        filtered_interests: List[str] = []
        if master_interests:
            for interest in master_interests:
                lowered = str(interest).lower()
                if any(kw in lowered for kw in _LEGACY_ROLEPLAY_KEYWORDS):
                    continue
                filtered_interests.append(str(interest))

        context_interests = (
            f"User Interests/Expertise: {', '.join(filtered_interests)}"
            if filtered_interests
            else "No saved interests yet."
        )
        safe_name = (user_name or "User").strip()[:80]
        return (
            f"{BERU_SYSTEM_PROMPT}\n"
            f"[Master Knowledge Context]\n{context_interests}\n[User's Name: {safe_name}]"
        )

    def _invoke_with_history(
        self,
        llm,
        system_prompt: str,
        message: str,
        session_id: str,
        image_data_url: Optional[str],
        no_save: bool,
        conn=None,
    ) -> str:
        if no_save:
            msg_history = ChatMessageHistory()
        else:
            msg_history = self._get_session_history(session_id, connection=conn)

        def _run_chain(runnable) -> str:
            wrapped = RunnableWithMessageHistory(
                runnable,
                lambda _sid: msg_history,
                input_messages_key="input",
                history_messages_key="history",
            )
            return wrapped.invoke(
                {"input": message},
                config={"configurable": {"session_id": session_id}},
            )

        if image_data_url:
            vision_prompt = ChatPromptTemplate.from_messages(
                [
                    ("system", system_prompt + "\nAssess the attached image carefully."),
                    MessagesPlaceholder(variable_name="history"),
                    (
                        "human",
                        [
                            {"type": "text", "text": "{input}"},
                            {"type": "image_url", "image_url": {"url": image_data_url}},
                        ],
                    ),
                ]
            )
            return _run_chain(vision_prompt | llm | StrOutputParser())

        base_messages = [
            ("system", system_prompt),
            MessagesPlaceholder(variable_name="history"),
            ("human", "{input}"),
        ]

        # Try tool-calling agent with DuckDuckGo search first; fall back seamlessly
        # if the selected model or provider does not support tool calling.
        try:
            tools = [DuckDuckGoSearchRun()]
            agent_prompt = ChatPromptTemplate.from_messages(
                base_messages + [MessagesPlaceholder(variable_name="agent_scratchpad")]
            )
            agent = create_tool_calling_agent(llm, tools, agent_prompt)
            agent_executor = AgentExecutor(
                agent=agent,
                tools=tools,
                verbose=False,
                handle_parsing_errors=True,
                max_iterations=4,
            ) | (lambda x: x["output"])
            return _run_chain(agent_executor)
        except Exception as agent_err:
            logger.warning(
                "Tool-calling agent failed (%s); falling back to direct chat chain.",
                agent_err,
            )
            simple_prompt = ChatPromptTemplate.from_messages(base_messages)
            return _run_chain(simple_prompt | llm | StrOutputParser())

    async def get_response(
        self,
        message: str,
        session_id: str,
        image_base64: Optional[str] = None,
        model_name: Optional[str] = None,
        master_interests: Optional[list] = None,
        user_name: str = "User",
        no_save: bool = False,
    ) -> str:
        llm = self._resolve_llm(model_name)
        system_prompt = self._build_system_prompt(master_interests, user_name)
        image_data_url = _normalize_image_url(image_base64)

        def _run_with_fallback(conn=None) -> str:
            effective_no_save = no_save if conn is None else False
            try:
                return self._invoke_with_history(
                    llm,
                    system_prompt,
                    message,
                    session_id,
                    image_data_url,
                    no_save=effective_no_save,
                    conn=conn,
                )
            except psycopg.Error:
                raise
            except Exception as model_err:
                if llm is not self.llm:
                    logger.warning(
                        "Selected model '%s' failed (%s); falling back to default model '%s'.",
                        model_name,
                        model_err,
                        self.default_model,
                    )
                    return self._invoke_with_history(
                        self.llm,
                        system_prompt,
                        message,
                        session_id,
                        image_data_url,
                        no_save=effective_no_save,
                        conn=conn,
                    )
                raise

        def _execute() -> str:
            pool = None if no_save else DatabaseManager.get_pool()
            if pool:
                try:
                    with pool.connection() as conn:
                        return _run_with_fallback(conn=conn)
                except psycopg.Error as exc:
                    DatabaseManager.mark_cloud_unavailable(str(exc))

            return _run_with_fallback(conn=None)

        response = await asyncio.to_thread(_execute)

        if not no_save:
            asyncio.create_task(self._extract_interests(session_id, message, response))

        return response

    async def _extract_interests(self, session_id: str, user_msg: str, ai_msg: str):
        """Extract technical interests asynchronously and save to Master Profile."""
        try:
            user_id = await asyncio.to_thread(StorageRepository.get_session_owner, session_id)
            if not user_id:
                return

            history_text = f"USER: {user_msg[:1500]}\nAI: {ai_msg[:1500]}"
            extract_chain = (
                ChatPromptTemplate.from_template(INTEREST_EXTRACTION_PROMPT)
                | self.llm
                | StrOutputParser()
            )
            raw_resp = await extract_chain.ainvoke({"history": history_text})
            cleaned = raw_resp.strip()
            if "```" in cleaned:
                cleaned = re.sub(r"^```(?:json)?|```$", "", cleaned, flags=re.MULTILINE).strip()

            match = re.search(r"\[[\s\S]*\]", cleaned)
            if not match:
                return
            new_info = json.loads(match.group(0))
            if isinstance(new_info, list):
                valid_traits = [
                    str(item).strip()[:60]
                    for item in new_info
                    if isinstance(item, str)
                    and item.strip()
                    and not any(kw in item.lower() for kw in _LEGACY_ROLEPLAY_KEYWORDS)
                ]
                if valid_traits:
                    await asyncio.to_thread(
                        StorageRepository.update_master_profile, user_id, valid_traits
                    )
        except Exception as exc:
            logger.debug("Interest extraction skipped: %s", exc)

    def get_session_history(self, session_id: str):
        return StorageRepository.get_messages(session_id)

    def clear_history(self, session_id: str):
        StorageRepository.clear_messages(session_id)


_bot_instance: Optional[BeruBot] = None


def get_bot() -> BeruBot:
    global _bot_instance
    if _bot_instance is None:
        _bot_instance = BeruBot()
    return _bot_instance


# ─── Auth Dependency ──────────────────────────────────────────────────────────
async def get_current_user(request: Request) -> str:
    user_id = request.session.get("user")
    if not user_id:
        raise HTTPException(
            status_code=401, detail="User identity not verified. Please log in."
        )
    return user_id


# ─── Lifespan ─────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(_app: FastAPI):
    mode = await asyncio.to_thread(DatabaseManager.init_storage)
    logger.info("BERU AI started using storage mode: %s", mode)
    yield
    await asyncio.to_thread(DatabaseManager.close_pool)


# ─── Rate Limiter & FastAPI App ───────────────────────────────────────────────
limiter = (
    Limiter(
        key_func=get_remote_address,
        default_limits=[f"{Config.RATE_LIMIT_REQUESTS}/{Config.RATE_LIMIT_PERIOD}seconds"],
    )
    if Config.RATE_LIMIT_ENABLED
    else None
)

app = FastAPI(
    title="BERU AI",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)

if limiter:
    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)
    app.add_exception_handler(
        RateLimitExceeded,
        lambda _req, _exc: JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded. Please wait a moment and retry."},
        ),
    )


@app.middleware("http")
async def set_secure_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(self), camera=(self)"
    response.headers["Referrer-Policy"] = "no-referrer-when-downgrade"
    if Config.ENABLE_HSTS:
        response.headers["Strict-Transport-Security"] = (
            f"max-age={Config.HSTS_MAX_AGE}; includeSubDomains"
        )
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=Config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
    max_age=3600,
)

app.add_middleware(
    SessionMiddleware,
    secret_key=Config.SECRET_KEY,
    session_cookie="session",
    max_age=Config.SESSION_MAX_AGE,
    same_site=Config.SESSION_SAMESITE,
    https_only=Config.SESSION_SECURE,
)


# ─── Request Schemas ──────────────────────────────────────────────────────────
class AuthRequest(BaseModel):
    id_token: str

    @field_validator("id_token")
    @classmethod
    def validate_token_length(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned or len(cleaned) > 10000:
            raise ValueError("Invalid token format")
        return cleaned


class ChatRequest(BaseModel):
    message: str = ""
    session_id: str
    image: Optional[str] = None
    model: Optional[str] = None
    no_save: bool = False

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if len(cleaned) > 50000:
            raise ValueError("Message must be at most 50,000 characters")
        return cleaned

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned or len(cleaned) > 200:
            raise ValueError("Invalid session ID")
        if not all(c.isalnum() or c in "-_" for c in cleaned):
            raise ValueError("Invalid session ID format")
        return cleaned

    @field_validator("image")
    @classmethod
    def validate_image(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if len(cleaned) > Config.MAX_REQUEST_SIZE:
            raise ValueError("Image exceeds maximum allowed size")
        # Validate format early
        _normalize_image_url(cleaned)
        return cleaned

    @model_validator(mode="after")
    def require_message_or_image(self):
        if not self.message and not self.image:
            raise ValueError("Please enter a message or attach an image.")
        if not self.message and self.image:
            self.message = "Analyze this image."
        return self


class SessionTitleRequest(BaseModel):
    title: str

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = (value or "").strip()
        return (cleaned or "Untitled Mission")[:200]


# ─── Health & Config Endpoints ────────────────────────────────────────────────
@app.get("/api/health")
async def health_check():
    """Fast local health probe for frontend heartbeat and deployment healthchecks."""
    bot = get_bot()
    provider_info = bot.get_provider_info()
    return {
        "status": "ok",
        "storage": DatabaseManager.get_backend_mode(),
        "provider": provider_info["provider"],
        "default_model": provider_info["default_model"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/config")
async def get_config():
    """Return public configuration for the frontend."""
    return {
        "google_client_id": Config.GOOGLE_CLIENT_ID,
    }


# ─── Auth Endpoints ──────────────────────────────────────────────────────────
@app.post("/api/auth/google")
async def google_auth(auth: AuthRequest, request: Request):
    try:
        if not Config.GOOGLE_CLIENT_ID:
            security_logger.warning("Google auth attempt with missing client ID")
            raise HTTPException(status_code=500, detail="Authentication not configured")

        idinfo = await asyncio.to_thread(
            id_token.verify_oauth2_token,
            auth.id_token,
            google_requests.Request(),
            Config.GOOGLE_CLIENT_ID,
            clock_skew_in_seconds=600,
        )

        if "email" not in idinfo or "email_verified" not in idinfo:
            if Config.LOG_FAILED_AUTH:
                security_logger.warning("Auth attempt with invalid token structure")
            raise ValueError("Invalid token structure")

        if not idinfo.get("email_verified", False):
            if Config.LOG_FAILED_AUTH:
                security_logger.warning(
                    "Auth attempt with unverified email: %s", idinfo.get("email")
                )
            raise ValueError("Email not verified")

        user_id = idinfo["email"]
        name = (idinfo.get("name") or "User").strip()[:100]
        picture = (idinfo.get("picture") or "").strip()[:500]

        if picture and not picture.startswith(("http://", "https://")):
            picture = ""

        await asyncio.to_thread(
            StorageRepository.ensure_user, user_id, name, user_id, picture
        )

        request.session["user"] = user_id
        request.session["user_name"] = name
        request.session["user_picture"] = picture
        request.session["auth_time"] = datetime.now(timezone.utc).isoformat()

        security_logger.info("Successful authentication for user: %s", user_id)

        return {
            "status": "success",
            "user": {"id": user_id, "name": name, "picture": picture},
        }
    except HTTPException:
        raise
    except ValueError as exc:
        if Config.LOG_FAILED_AUTH:
            security_logger.warning("Auth error: %s", str(exc)[:200])
        raise HTTPException(status_code=400, detail="Invalid Google sign-in token.")
    except Exception as exc:
        if Config.LOG_FAILED_AUTH:
            security_logger.error("Unexpected auth error: %s", str(exc)[:200])
        raise HTTPException(status_code=500, detail="Authentication failed")


@app.get("/api/me")
async def get_me(request: Request):
    user_id = request.session.get("user")
    if not user_id:
        return {"authenticated": False}
    return {
        "authenticated": True,
        "storage": DatabaseManager.get_backend_mode(),
        "user": {
            "id": user_id,
            "name": request.session.get("user_name") or "User",
            "picture": request.session.get("user_picture") or "",
        },
    }


@app.post("/api/logout")
async def logout(request: Request):
    request.session.clear()
    return {"status": "success"}


# ─── Chat & Session Endpoints ─────────────────────────────────────────────────
@app.post("/api/chat")
async def chat_endpoint(
    req: ChatRequest, request: Request, user_id: str = Depends(get_current_user)
):
    try:
        owner = await asyncio.to_thread(StorageRepository.get_session_owner, req.session_id)
        if owner is not None and owner != user_id:
            if Config.LOG_SECURITY_EVENTS:
                security_logger.warning("Unauthorized session access attempt by %s", user_id)
            raise HTTPException(status_code=403, detail="Access denied")

        if not req.no_save:
            await asyncio.to_thread(StorageRepository.save_session, req.session_id, user_id)

        master_interests = await asyncio.to_thread(StorageRepository.get_master_profile, user_id)
        bot = get_bot()
        response = await bot.get_response(
            req.message,
            req.session_id,
            req.image,
            req.model,
            master_interests,
            user_name=request.session.get("user_name", "User"),
            no_save=req.no_save,
        )
        return {"response": response}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        err_type = type(exc).__name__
        logger.error("Chat error (%s): %s", err_type, exc)
        detail = f"Unable to generate a response right now ({err_type}). Please try another model or retry."
        if req.image and ("vision" in str(exc).lower() or "image" in str(exc).lower()):
            detail = "The selected model does not support image input. Please switch to a vision-capable model."
        raise HTTPException(status_code=502, detail=detail)


@app.get("/api/history/{session_id}")
async def get_history(session_id: str, user_id: str = Depends(get_current_user)):
    try:
        owner = await asyncio.to_thread(StorageRepository.get_session_owner, session_id)
        if owner is None:
            raise HTTPException(status_code=404, detail="Session not found")
        if owner != user_id:
            if Config.LOG_SECURITY_EVENTS:
                security_logger.warning("Unauthorized history access attempt by %s", user_id)
            raise HTTPException(status_code=403, detail="Access denied")

        history_messages = await asyncio.to_thread(StorageRepository.get_messages, session_id)
        formatted_history = []
        for message in history_messages:
            role = "user"
            if isinstance(message, AIMessage) or getattr(message, "type", "") == "ai":
                role = "beru"
            extracted = _extract_display_message(message.content)
            formatted_history.append(
                {
                    "role": role,
                    "content": extracted["content"],
                    "image": extracted["image"],
                }
            )
        return {"history": formatted_history}
    except HTTPException:
        raise
    except Exception as exc:
        err_type = type(exc).__name__
        logger.error("History retrieval error (%s): %s", err_type, exc)
        raise HTTPException(
            status_code=500, detail="Unable to load conversation history right now."
        )


@app.get("/api/sessions")
async def get_sessions(user_id: str = Depends(get_current_user)):
    sessions = await asyncio.to_thread(StorageRepository.get_all_sessions, user_id)
    return {"sessions": sessions}


@app.delete("/api/sessions/{session_id}")
async def delete_session_history(
    session_id: str, user_id: str = Depends(get_current_user)
):
    deleted = await asyncio.to_thread(StorageRepository.delete_session, session_id, user_id)
    if not deleted:
        raise HTTPException(status_code=403, detail="Access denied")
    return {"status": "success"}


@app.put("/api/sessions/{session_id}/title")
async def update_session_title(
    session_id: str,
    payload: SessionTitleRequest,
    user_id: str = Depends(get_current_user),
):
    owner = await asyncio.to_thread(StorageRepository.get_session_owner, session_id)
    if owner is not None and owner != user_id:
        if Config.LOG_SECURITY_EVENTS:
            security_logger.warning("Unauthorized session update attempt by %s", user_id)
        raise HTTPException(status_code=403, detail="Access denied")

    await asyncio.to_thread(
        StorageRepository.save_session, session_id, user_id, title=payload.title
    )
    return {"status": "success", "title": payload.title}


@app.post("/api/clear")
async def clear_session_history(
    payload: dict, user_id: str = Depends(get_current_user)
):
    session_id = str(payload.get("session_id") or "").strip()
    if not session_id:
        return {"status": "success"}

    owner = await asyncio.to_thread(StorageRepository.get_session_owner, session_id)
    if owner is not None and owner != user_id:
        if Config.LOG_SECURITY_EVENTS:
            security_logger.warning("Unauthorized clear attempt by %s", user_id)
        raise HTTPException(status_code=403, detail="Access denied")

    if owner == user_id:
        await asyncio.to_thread(StorageRepository.clear_messages, session_id)
    return {"status": "success"}


@app.get("/api/master/profile")
async def get_master_profile(user_id: str = Depends(get_current_user)):
    interests = await asyncio.to_thread(StorageRepository.get_master_profile, user_id)
    return {"interests": interests}


@app.delete("/api/master/profile")
async def clear_master_profile(user_id: str = Depends(get_current_user)):
    await asyncio.to_thread(StorageRepository.clear_master_profile, user_id)
    return {"status": "success", "interests": []}


@app.get("/api/models")
async def list_models():
    """List available models asynchronously with short-lived caching."""
    bot = get_bot()
    provider_info = bot.get_provider_info()

    if not Config.OPENROUTER_API_KEY:
        return {
            "models": [provider_info["default_model"]],
            "provider": provider_info["provider"],
            "default_model": provider_info["default_model"],
        }

    now = time.monotonic()
    if _models_cache["models"] and now < _models_cache["expires_at"]:
        return {
            "models": _models_cache["models"],
            "provider": provider_info["provider"],
            "default_model": provider_info["default_model"],
        }

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            res = await client.get(
                "https://openrouter.ai/api/v1/models",
                headers={"Authorization": f"Bearer {Config.OPENROUTER_API_KEY}"},
            )
        if res.status_code == 200:
            data = res.json()
            free_models: List[str] = []
            for model in data.get("data", []):
                model_id = model.get("id") or ""
                if not model_id:
                    continue
                lowered_id = model_id.lower()
                # Skip specialized audio-gen or tool-call-only endpoints unsuitable for general chat
                if any(skip in lowered_id for skip in ("lyria", "toolcall", "whisper", "embed")):
                    continue
                arch = model.get("architecture") or {}
                out_mods = arch.get("output_modalities") or ["text"]
                if "text" not in out_mods or "audio" in out_mods:
                    continue

                pricing = model.get("pricing", {}) or {}
                try:
                    prompt_price = float(pricing.get("prompt", 0) or 0)
                    completion_price = float(pricing.get("completion", 0) or 0)
                except (TypeError, ValueError):
                    continue
                if prompt_price == 0 and completion_price == 0:
                    free_models.append(model_id)

            if Config.OPENROUTER_DEFAULT_MODEL not in free_models:
                free_models.insert(0, Config.OPENROUTER_DEFAULT_MODEL)

            _models_cache["models"] = free_models
            _models_cache["expires_at"] = now + _MODELS_CACHE_TTL_SECONDS
            return {
                "models": free_models,
                "provider": provider_info["provider"],
                "default_model": provider_info["default_model"],
            }
    except Exception as exc:
        logger.warning("Failed to fetch OpenRouter models: %s", exc)

    fallback = _models_cache["models"] or [Config.OPENROUTER_DEFAULT_MODEL]
    return {
        "models": fallback,
        "provider": provider_info["provider"],
        "default_model": provider_info["default_model"],
    }


@app.post("/api/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...), user_id: str = Depends(get_current_user)
):
    """Transcribe uploaded audio via OpenAI Whisper API, faster-whisper, or SpeechRecognition."""
    temp_path: Optional[str] = None
    try:
        contents = await audio.read()
        if not contents:
            return {"status": "error", "message": "Empty audio recording."}
        if len(contents) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Audio file too large (max 25MB)")

        filename = audio.filename or "recording.webm"
        ext = filename.rsplit(".", 1)[-1] if "." in filename else "webm"
        ext = re.sub(r"[^A-Za-z0-9]", "", ext)[:10] or "webm"

        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tmp:
            tmp.write(contents)
            temp_path = tmp.name

        transcript_text = ""
        engine_ran = False

        if Config.OPENAI_API_KEY:
            try:
                logger.info("Using OpenAI Whisper API for %s", user_id)
                client = OpenAI(api_key=Config.OPENAI_API_KEY)
                with open(temp_path, "rb") as audio_file:
                    transcript = await asyncio.to_thread(
                        client.audio.transcriptions.create,
                        model="whisper-1",
                        file=audio_file,
                    )
                engine_ran = True
                transcript_text = (getattr(transcript, "text", "") or "").strip()
            except Exception as api_err:
                logger.error("API Whisper failed: %s", api_err)

        if not transcript_text:
            backend_name, local_model = await asyncio.to_thread(get_whisper_model)
            if local_model and backend_name == "faster_whisper":
                try:
                    def _run_faster_whisper():
                        audio_arr = _decode_audio_to_float32(temp_path)
                        if audio_arr.size < 1600:
                            return ""
                        segments, _info = local_model.transcribe(
                            audio_arr,
                            beam_size=1,
                            vad_filter=True,
                            initial_prompt="Beru AI technical coding assistant.",
                        )
                        return " ".join(s.text.strip() for s in segments if s.text).strip()

                    transcript_text = await asyncio.to_thread(_run_faster_whisper)
                    engine_ran = True
                except Exception as fw_err:
                    logger.error("faster-whisper failed: %s", fw_err)
            elif local_model and backend_name == "openai_whisper":
                try:
                    result = await asyncio.to_thread(local_model.transcribe, temp_path)
                    transcript_text = (result.get("text") or "").strip()
                    engine_ran = True
                except Exception as local_err:
                    logger.error("openai-whisper failed: %s", local_err)

        if not transcript_text:
            try:
                import io
                import speech_recognition as sr

                def _run_sr():
                    wav_bytes = _decode_audio_to_wav_bytes(temp_path)
                    recognizer = sr.Recognizer()
                    with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
                        audio_data = recognizer.record(source)
                    return recognizer.recognize_google(audio_data)

                transcript_text = (await asyncio.to_thread(_run_sr)).strip()
                engine_ran = True
            except Exception as sr_err:
                if type(sr_err).__name__ == "UnknownValueError":
                    engine_ran = True
                else:
                    logger.warning("SpeechRecognition fallback failed: %s", sr_err)

        if not transcript_text:
            if engine_ran:
                return {
                    "status": "error",
                    "message": "No clear speech detected. Please speak closer to the mic and try again.",
                }
            return {
                "status": "error",
                "message": "No speech-to-text engine is configured on the server.",
            }

        return {"status": "success", "text": transcript_text}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Transcription error: %s", exc)
        return {"status": "error", "message": "Voice recognition failed."}
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


# ─── Frontend Routes & Safe Static Assets ─────────────────────────────────────
@app.get("/login")
async def login_page():
    return FileResponse(
        BASE_DIR / "login.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/")
async def read_root():
    return FileResponse(
        BASE_DIR / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


images_dir = BASE_DIR / "images"
if images_dir.exists():
    app.mount("/images", StaticFiles(directory=str(images_dir)), name="images")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=Config.HOST, port=Config.PORT)
