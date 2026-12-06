# 🌒 BERU AI — Technical AI Assistant

> A full-stack AI assistant powered by FastAPI and LangChain with Google OAuth, hybrid Supabase / local SQLite persistence, multi-provider model fallback, web search, image analysis, and voice-to-text transcription.

---

## 🏛️ Architecture

| Layer | Technology |
|---|---|
| **Backend** | FastAPI (Python 3.11+), Uvicorn, Gunicorn |
| **AI Engine** | LangChain — OpenAI (`gpt-4o-mini` / `gpt-*` / `o*`), OpenRouter (`openrouter/free` + free text models), or Ollama |
| **Web Search** | DuckDuckGo (`ddgs` / `duckduckgo-search`) via LangChain tool-calling agent with direct-chain fallback |
| **Voice Input** | Browser `MediaRecorder` + silence auto-stop → `/api/transcribe` (OpenAI Whisper API, local `faster-whisper` via `PyAV`, `SpeechRecognition`), plus Web Speech API fallback |
| **Persistent Memory** | Supabase (PostgreSQL via `langchain-postgres`) with automatic local SQLite (`beru.db`) fallback |
| **Frontend** | Responsive SPA — HTML, Vanilla JS, CSS (`index.html`, `login.html`) |
| **Auth** | Google OAuth 2.0 (`google-auth` + signed `SessionMiddleware` cookies) |
| **Hosting** | Render Web Service (`render.yaml`, health check at `/api/health`) |
| **Security** | `slowapi` (`SlowAPIMiddleware`) rate limiting, security headers, strict CORS, Pydantic v2 validation |

---

## ✨ Features

- **💬 Persistent Conversations** — Chat sessions and message history saved to Supabase Postgres or local SQLite (`beru.db`), searchable and reloadable from the sidebar.
- **✏️ Session Management & Export** — Rename conversations inline, delete sessions (clearing both metadata and message history), clear messages, or export chats as `.md` files.
- **🧠 Learned Profile** — Automatically extracts reusable technical interests across saved sessions into a collapsible sidebar drawer (`Learned Profile`) that can be cleared anytime.
- **🔍 Live Web Search** — Agentic DuckDuckGo search invoked automatically when needed, falling back cleanly to direct chat on models without tool-calling support.
- **🎙️ Voice-to-Text Mode** — Click the microphone button to record via `MediaRecorder` with automatic silence detection and server-side transcription (`faster-whisper` + `PyAV` locally without external `ffmpeg`, OpenAI Whisper API, or `SpeechRecognition`), with browser Web Speech API fallback.
- **🖼️ Vision / Image Analysis** — Attach images via file picker, clipboard paste (`Ctrl+V`), or drag-and-drop (PNG, JPEG, WebP, GIF) with an in-app lightbox preview.
- **🕵️ Incognito Mode** — Temporary in-memory sessions (`no_save: true`) that never write to history or extract profile traits.
- **🔄 Model Switching & Automatic Fallback** — Switch between OpenRouter free chat models (audio/non-chat models filtered out) or configured OpenAI/Ollama models; automatically falls back to the default model if a selected upstream model is rate-limited or incompatible.
- **⚡ Quick Skill Command** — Type `/skill <topic>` to prompt Beru to help you learn a topic.
- **📱 Responsive UI** — Desktop sidebar and mobile slide-over drawer (`100dvh` layout), toast notifications, in-app confirmation modals, and live `/api/health` connection status.

---

## 🗄️ Database & Persistence

Beru AI supports **hybrid persistence**:

- **Cloud Mode (Supabase + PostgreSQL):** Used automatically when `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, and `DATABASE_URL` are configured and reachable. Initialize tables by running [`schema_supabase.sql`](schema_supabase.sql) in your Supabase SQL Editor.
- **Automatic Local SQLite Fallback (`beru.db`):** If Supabase credentials are omitted or unreachable, Beru AI automatically initializes and persists `users`, `sessions`, `user_master_profile`, and `message_store` in a local SQLite database (`beru.db`, WAL mode) so all features continue working out of the box.

| Table | Purpose |
|---|---|
| `users` | Google-authenticated user profiles |
| `sessions` | Conversation metadata, titles, and timestamps per user |
| `user_master_profile` | Long-term learned technical interests per user |
| `message_store` | LangChain chat history (`PostgresChatMessageHistory` or `SQLiteChatMessageHistory`) |

---

## ⚙️ Environment Variables

Copy [`.env.example`](.env.example) to `.env` (or configure environment variables in Render):

```env
# ── LLM Settings ──────────────────────────────────────────────
OPENAI_API_KEY=           # OpenAI key (primary if set; optional)
OPENROUTER_API_KEY=       # OpenRouter key (used if OPENAI_API_KEY is unset)
OPENROUTER_DEFAULT_MODEL=openrouter/free
OLLAMA_MODEL=kimi-k2.5:cloud
OLLAMA_HOST=https://ollama.com

# ── Database (Optional — falls back to local beru.db) ─────────
SUPABASE_URL=             # Supabase Project URL
SUPABASE_SERVICE_KEY=     # Supabase Service Role Key
DATABASE_URL=             # Postgres URI (use Port 6543 Transaction Pooler on Render)

# ── Google OAuth ──────────────────────────────────────────────
GOOGLE_CLIENT_ID=         # Google Cloud OAuth 2.0 Web Client ID

# ── Security ──────────────────────────────────────────────────
# Generate with: python -c "import secrets; print(secrets.token_urlsafe(32))"
SECRET_KEY=               # 32+ char random session signing key
ALLOWED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000

# ── Server ────────────────────────────────────────────────────
HOST=127.0.0.1            # Use 0.0.0.0 on Render or LAN
PORT=8000

# ── Optional Tuning ───────────────────────────────────────────
WHISPER_MODEL=base        # Local faster-whisper model: tiny, base, small, medium
SESSION_SECURE=false      # Set true on HTTPS deployments
ENABLE_HSTS=false         # Set true on HTTPS deployments
SESSION_SAMESITE=lax
RATE_LIMIT_ENABLED=true
RATE_LIMIT_REQUESTS=100
RATE_LIMIT_PERIOD=60
```

---

## 🚀 Local Development

**1. Clone & Install**
```bash
git clone https://github.com/Sarveshsivasankaran/Beru-AI.git
cd Beru-AI
pip install -r requirements.txt
```

**2. Configure Environment**
```bash
cp .env.example .env
# Set GOOGLE_CLIENT_ID, SECRET_KEY, and at least one LLM key (OPENAI_API_KEY or OPENROUTER_API_KEY).
# Optionally set SUPABASE_URL, SUPABASE_SERVICE_KEY, and DATABASE_URL (otherwise beru.db is used locally).
```
> Make sure `http://localhost:8000` (and/or `http://127.0.0.1:8000`) is listed under **Authorized JavaScript origins** for your `GOOGLE_CLIENT_ID` in Google Cloud Console.

**3. (Optional) Initialize Supabase Schema**
- Open your Supabase project → **SQL Editor**
- Paste and run [`schema_supabase.sql`](schema_supabase.sql)

**4. Run the Server**
```bash
python beru_bot.py
# Or for auto-reload during development:
uvicorn beru_bot:app --reload --port 8000
```

Open **`http://localhost:8000`** in your browser.

---

## 🧪 Running Tests

Run the automated backend, security, persistence, fallback, and transcription test suite:

```bash
python -m pytest -v tests/test_app.py
```

---

## ☁️ Deploy to Render

This repo ships with [`render.yaml`](render.yaml):

1. Connect this GitHub repository to [Render](https://render.com/).
2. Render detects `render.yaml` (`name: beru-ai`, `healthCheckPath: /api/health`).
3. Configure secrets in **Render Dashboard → Environment**:
   - `OPENAI_API_KEY` and/or `OPENROUTER_API_KEY`
   - `GOOGLE_CLIENT_ID` (with your `https://<your-service>.onrender.com` origin added in Google Cloud Console)
   - `SECRET_KEY` (strong 32+ character random string)
   - `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `DATABASE_URL` *(use Supabase's **Transaction Pooler** on port `6543` with `?sslmode=require`; if omitted, the app falls back to ephemeral local SQLite)*
4. Ensure `ALLOWED_ORIGINS` includes your live Render URL and `SESSION_SECURE=true` / `ENABLE_HSTS=true` are enabled for HTTPS.

---

## 🔌 API Overview

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Server, storage mode (`supabase` / `local_sqlite`), and active LLM provider status |
| `GET` | `/api/config` | Public frontend configuration (`google_client_id`) |
| `POST` | `/api/auth/google` | Verify Google ID token and establish signed session |
| `GET` | `/api/me` | Return current authenticated user and storage mode |
| `POST` | `/api/logout` | Clear user session |
| `POST` | `/api/chat` | Send chat message (text and/or base64 image) with optional model override & incognito flag |
| `GET` | `/api/history/{session_id}` | Load message history for a session |
| `GET` | `/api/sessions` | List saved sessions for the current user |
| `PUT` | `/api/sessions/{session_id}/title` | Rename a session |
| `DELETE` | `/api/sessions/{session_id}` | Delete a session and its stored messages |
| `POST` | `/api/clear` | Clear message history for a session |
| `POST` | `/api/transcribe` | Transcribe uploaded audio (`OpenAI Whisper`, `faster-whisper` + `PyAV`, or `SpeechRecognition`) |
| `GET` | `/api/models` | List cached free chat models from OpenRouter |
| `GET` | `/api/master/profile` | Retrieve user's learned long-term interests |
| `DELETE` | `/api/master/profile` | Clear user's learned long-term interests |

---

## 🛡️ Security

See [`SECURITY.md`](SECURITY.md) for security details, including:
- Strict CORS origin allowlist (`ALLOWED_ORIGINS`)
- Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `X-XSS-Protection`, `Permissions-Policy`, `Referrer-Policy`, configurable `HSTS`)
- Global IP rate limiting via `slowapi` (`SlowAPIMiddleware`, returning JSON `429`)
- `HttpOnly`, `SameSite`, and configurable `Secure` session cookies
- Pydantic v2 request validation and per-user session ownership enforcement
- Static asset serving restricted strictly to `/images` (project root and `.env` are never exposed)
- Production API docs (`docs_url`, `redoc_url`, `openapi_url`) disabled

---

## 📦 Key Dependencies

- **Web & Auth:** `fastapi`, `uvicorn`, `gunicorn`, `pydantic`, `itsdangerous`, `google-auth`
- **AI & Search:** `langchain`, `langchain-core`, `langchain-community`, `langchain-classic`, `langchain-openai`, `langchain-ollama`, `langchain-postgres`, `ddgs`, `duckduckgo-search`
- **Database:** `supabase`, `psycopg`, `psycopg-pool`
- **Voice & Media:** `openai`, `faster-whisper`, `av` (`PyAV`), `numpy`, `SpeechRecognition`
- **Security & HTTP:** `slowapi`, `cryptography`, `secure`, `httpx`, `python-dotenv`

---

**Created by [Sarvesh Sivasankaran](https://github.com/Sarveshsivasankaran).**
