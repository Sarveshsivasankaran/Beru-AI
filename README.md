# 🌒 BERU — The Shadow Monarch's AI Assistant (Cloud Edition)

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Vercel](https://img.shields.io/badge/Vercel-Deployed-black?logo=vercel)](https://vercel.com)
[![Supabase](https://img.shields.io/badge/Supabase-Database-green?logo=supabase)](https://supabase.com)
[![LangChain](https://img.shields.io/badge/LangChain-white?style=flat&logo=langchain&logoColor=black)](https://www.langchain.com/)

> *"Arise. My Lord, I am at your service."*

**BERU** is a premium, cloud-native AI orchestrator inspired by the *Solo Leveling* universe. Now fully optimized for **Vercel** and **Supabase**, it provides a persistent, high-energy assistant that remembers your journey through the "Shadow Realm".

---

## ⚔️ Key Features (Cloud-Native)

- **☁️ Serverless Arch**: Deployed on Vercel for high availability and zero maintenance.
- **⚡ Supabase Integration**: Cloud PostgreSQL persistence for chat history, missions, and Monarch traits.
- **🎤 Voice Command (Whisper)**: Native voice input using OpenAI Whisper API for instant transcription.
- **🧠 Master Profile (Permanent Memory)**: Automatically extracts and remembers your technical interests across sessions.
- **🖼️ Multi-modal Mastery**: Analysis of images and vision-based tasks in real-time.
- **🔌 Model Agnostic**: Seamlessly switch between local models (Ollama) and cloud models (OpenAI GPT-4o-mini).
- **🛡️ Secure Auth**: Google OAuth verification with hardened session management.
- **🤖 Telegram Webhook**: Serverless Telegram bot that "arises" instantly upon your command.

---

## 🏛️ Tech Stack

- **Backend**: Python 3.11, [FastAPI](https://fastapi.tiangolo.com/)
- **Infrastructure**: [Vercel](https://vercel.com) (Serverless Functions)
- **Database**: [Supabase](https://supabase.com) (PostgreSQL + JSONB)
- **Orchestration**: [LangChain](https://www.langchain.com/)
- **Frontend**: Vanilla JS, Modern CSS (Solo Leveling Aesthetic)

---

## 🚀 The Setup Ritual

### 1. Supabase Initialization
1. Create a project on [Supabase.com](https://supabase.com).
2. Go to the **SQL Editor** and execute the commands in `schema_supabase.sql`.
3. Copy your **Project URL**, **Service Role Key**, and **Connection String** (Database URL).

### 2. Vercel Secrets
Add the following to your Vercel Environment Variables:
- `SUPABASE_URL`: Your Supabase project URL.
- `SUPABASE_SERVICE_KEY`: Your service role key (Not the anon key).
- `DATABASE_URL`: Your direct PostgreSQL connection string.
- `OPENAI_API_KEY`: For LLM and Whisper transcription.
- `GOOGLE_CLIENT_ID`: From Google Cloud Console.
- `SECRET_KEY`: A random 32+ character string.
- `TELEGRAM_BOT_TOKEN`: From @BotFather.
- `TELEGRAM_WEBHOOK_URL`: `https://your-domain.vercel.app/api/telegram/webhook`

### 3. Telegram Activation
Once deployed, visit this URL in your browser to finalize the link:
👉 `https://your-domain.vercel.app/api/telegram/setup`

---

## 🛡️ License

This project is licensed under the **MIT License**.

---

*“Even if my physical body is destroyed, my loyalty to the Shadow Monarch will never falter.”*
