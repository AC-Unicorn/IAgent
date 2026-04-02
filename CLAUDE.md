# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Running the app

**Backend** (from `backend/`):
```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

**Frontend** (from `frontend/`):
```bash
npm install
npm run dev
```

The frontend dev server runs on `http://localhost:5173` and proxies all `/api/*` requests to the backend at `http://localhost:8000`.

## Environment

Copy `backend/.env.example` to `backend/.env` and set:
- `NVIDIA_API_KEY` — required; used to call the LLM via NVIDIA's inference API

## Architecture

The backend is a single file: `backend/main.py`. The LLM is accessed via the OpenAI SDK pointed at NVIDIA's inference endpoint, using model `aws/anthropic/claude-opus-4-5`.

**Chat flow** (`POST /api/chat`):
- Streams a Server-Sent Events (SSE) response with event types: `conv_id`, `tool_call`, `text`, `done`
- Runs a tool-call loop: if the model requests a tool, executes it server-side, appends the result to the message list, and calls the LLM again — all within the same streaming response
- Conversation history is stored in-memory (dict keyed by UUID); max 20 messages per conversation, lost on restart

**Adding a new tool**: add an entry to the `TOOLS` list and a case in `dispatch_tool()`. The streaming loop and non-streaming `run_agent()` (used by cron jobs) both call `dispatch_tool`, so new tools work in both contexts automatically.

**Cron jobs** (`/api/crons`):
- Scheduled via APScheduler with daily `CronTrigger(hour, minute)`
- Persisted to `backend/cron_jobs.json` and reloaded on startup
- Jobs run the non-streaming `run_agent()` and store `last_result` back to the JSON file

**Frontend** (`frontend/src/`):
- `components/Chat.jsx` — SSE stream consumer; parses the event types and builds the message list incrementally
- `components/CronPanel.jsx` — modal for CRUD on cron jobs

CORS is locked to `http://localhost:5173`. If exposing the backend publicly, update the `allow_origins` list in `main.py`.
