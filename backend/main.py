"""
Personal Agent — FastAPI backend.

Exposes:
  POST /api/chat              — streaming chat (SSE)
  DELETE /api/chat/{id}       — clear conversation history
  GET  /api/crons             — list cron jobs
  POST /api/crons             — create cron job
  DELETE /api/crons/{id}      — delete cron job
"""

import os
import uuid
import json
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional, Dict
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from openai import OpenAI
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv

from tools import TOOLS, SYSTEM_PROMPT
from agent import Agent

load_dotenv()

# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------
agent = Agent(
    client=OpenAI(
        base_url="https://inference-api.nvidia.com",
        api_key=os.environ["NVIDIA_API_KEY"],
    ),
    model="aws/anthropic/claude-opus-4-5",
    system_prompt=SYSTEM_PROMPT,
    tools=TOOLS,
)

# ---------------------------------------------------------------------------
# Scheduler & app
# ---------------------------------------------------------------------------
scheduler = AsyncIOScheduler()

@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler.start()
    load_crons()
    yield
    scheduler.shutdown()

app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Cron job store
# ---------------------------------------------------------------------------
CRONS_FILE = os.path.join(os.path.dirname(__file__), "cron_jobs.json")


class CronJob(BaseModel):
    id: str
    prompt: str
    hour: int
    minute: int
    last_run: Optional[str] = None
    last_result: Optional[str] = None


cron_jobs: Dict[str, CronJob] = {}


def save_crons():
    with open(CRONS_FILE, "w") as f:
        json.dump([job.dict() for job in cron_jobs.values()], f, indent=2)


def load_crons():
    if not os.path.exists(CRONS_FILE):
        return
    with open(CRONS_FILE) as f:
        for item in json.load(f):
            job = CronJob(**item)
            cron_jobs[job.id] = job
            scheduler.add_job(
                make_cron_runner(job.id),
                CronTrigger(hour=job.hour, minute=job.minute),
                id=job.id,
            )


def make_cron_runner(job_id: str):
    def run():
        job = cron_jobs.get(job_id)
        if not job:
            return
        cron_jobs[job_id].last_run = datetime.now().isoformat()
        cron_jobs[job_id].last_result = agent.run(job.prompt)
        save_crons()
    return run

# ---------------------------------------------------------------------------
# Cron endpoints
# ---------------------------------------------------------------------------
class CronRequest(BaseModel):
    prompt: str
    hour: int    # 0-23
    minute: int  # 0-59


@app.get("/api/crons")
async def list_crons():
    return list(cron_jobs.values())


@app.post("/api/crons", status_code=201)
async def create_cron(req: CronRequest):
    job_id = str(uuid.uuid4())
    job = CronJob(id=job_id, prompt=req.prompt, hour=req.hour, minute=req.minute)
    cron_jobs[job_id] = job
    scheduler.add_job(
        make_cron_runner(job_id),
        CronTrigger(hour=req.hour, minute=req.minute),
        id=job_id,
    )
    save_crons()
    return job


@app.delete("/api/crons/{job_id}")
async def delete_cron(job_id: str):
    if job_id not in cron_jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    cron_jobs.pop(job_id)
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    save_crons()
    return {"status": "deleted"}

# ---------------------------------------------------------------------------
# Chat endpoints
# ---------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None


@app.post("/api/chat")
async def chat(req: ChatRequest):
    conv_id = req.conversation_id or str(uuid.uuid4())
    return StreamingResponse(
        agent.stream(conv_id, req.message),
        media_type="text/event-stream",
    )


@app.delete("/api/chat/{conversation_id}")
async def clear_conversation(conversation_id: str):
    agent.delete_conversation(conversation_id)
    return {"status": "cleared"}
