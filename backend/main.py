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
CRONS_FILE   = os.path.join(os.path.dirname(__file__), "cron_jobs.json")
PROMPTS_FILE = os.path.join(os.path.dirname(__file__), "system_prompts.json")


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
# System prompt library
# ---------------------------------------------------------------------------
def load_prompts() -> list:
    if not os.path.exists(PROMPTS_FILE):
        default = [{"id": str(uuid.uuid4()), "name": "Financial Assistant", "content": SYSTEM_PROMPT}]
        with open(PROMPTS_FILE, "w") as f:
            json.dump(default, f, indent=2)
        return default
    with open(PROMPTS_FILE) as f:
        return json.load(f)


def save_prompts(prompts: list):
    with open(PROMPTS_FILE, "w") as f:
        json.dump(prompts, f, indent=2)


class PromptRequest(BaseModel):
    name: str
    content: str


@app.get("/api/prompts")
async def list_prompts():
    return load_prompts()


@app.post("/api/prompts", status_code=201)
async def create_prompt(req: PromptRequest):
    prompts = load_prompts()
    prompt = {"id": str(uuid.uuid4()), "name": req.name, "content": req.content}
    prompts.append(prompt)
    save_prompts(prompts)
    return prompt


@app.put("/api/prompts/{prompt_id}")
async def update_prompt(prompt_id: str, req: PromptRequest):
    prompts = load_prompts()
    for p in prompts:
        if p["id"] == prompt_id:
            p["name"] = req.name
            p["content"] = req.content
            save_prompts(prompts)
            return p
    raise HTTPException(status_code=404, detail="Prompt not found")


@app.delete("/api/prompts/{prompt_id}")
async def delete_prompt(prompt_id: str):
    prompts = [p for p in load_prompts() if p["id"] != prompt_id]
    save_prompts(prompts)
    return {"status": "deleted"}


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
    system_prompt: Optional[str] = None
    attached_image: Optional[str] = None  # base64 data URL


@app.post("/api/chat")
async def chat(req: ChatRequest):
    conv_id = req.conversation_id or str(uuid.uuid4())
    return StreamingResponse(
        agent.stream(conv_id, req.message, system_prompt=req.system_prompt, attached_image=req.attached_image),
        media_type="text/event-stream",
    )


@app.delete("/api/chat/{conversation_id}")
async def clear_conversation(conversation_id: str):
    agent.delete_conversation(conversation_id)
    return {"status": "cleared"}
