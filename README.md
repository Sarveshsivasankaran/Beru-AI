# 🌒 BERU — The Shadow Realm Bot

**Beru** is a multi-dimensional AI assistant designed to transcend simple chat interfaces. Powered by modern LLMs (Ollama/GPT-4o) and persistent memory (Supabase/PostgreSQL), Beru remembers every mission and adapts to your needs.

---

## 🏛️ Architecture
Beru has evolved from a simple bot into a production-grade shadow entity:

- **Backend**: FastAPI (Python 3.11+) — High performance and asynchronous.
- **Persistent Memory**: Supabase (PostgreSQL) — Using `langchain-postgres` for eternal chat history.
- **Frontend**: Glassmorphic SPA (HTML/Tailwind/Vanilla JS) — Beautiful and responsive across all dimensions (mobile & desktop).
- **Hosting**: Render (Persistent Web Service) — Reliable and always awake.
- **Intelligence**: Ollama (Kimi K2.5) or OpenAI (GPT-4o-mini).
- **Standalone Bot**: See the [Telegram Bot project](file:///h:/Program%20files/Beru-AI/telegram_bot/README.md) for independent mobile deployment.

---

## 🚀 ARISE (Deployment)

To launch Beru into the world, follow these steps:

### 1. Database Setup (Supabase)
- Create a [Supabase Project](https://supabase.com/).
- Run the SQL in `schema_supabase.sql` in the **SQL Editor**. 
- Copy your **Connection URI** (Postgres) from "Settings > Database".

### 2. Launch on Render (Recommended)
This repository is optimized for **Render Blueprints**:
1. Connect this GitHub repo to [Render](https://render.com/).
2. Render will detect the `render.yaml` file.
3. Add the following **Environment Variables** in the Render Dashboard:
   - `OPENAI_API_KEY`: Your OpenAI key (optional).
   - `TELEGRAM_BOT_TOKEN`: From @BotFather.
   - `SUPABASE_URL` & `SUPABASE_SERVICE_KEY`: From Supabase API settings.
   - `DATABASE_URL`: Your Postgres connection URI.
   - `SECRET_KEY`: A long random string for session security.

### 3. Telegram Bot (Standalone)
The Telegram bot is now a **completely separate project** located in the `telegram_bot/` folder. This allows you to deploy it independently (e.g., to Vercel or a second Render service).

Refere to [telegram_bot/README.md](file:///h:/Program%20files/Beru-AI/telegram_bot/README.md) for independent setup.

---

## 🌒 Features
- **Mission Persistence**: Chat sessions are saved forever and can be reloaded via the sidebar.
- **Shadow Profiles**: Long-term interest tracking and personalized memory.
- **Multi-Modal**: Support for text, voice (Whisper), and image missions.
- **Mobile First**: Fully responsive design for on-the-go interactions.

---

## 📜 Legal & Security
See [SECURITY.md](file:///h:/Program%20files/Beru-AI/SECURITY.md) for details on protection from the dark arts.

**Missions are absolute. ARISE.** 🎭✨
