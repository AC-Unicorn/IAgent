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
from typing import Optional, Dict, List
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from openai import OpenAI
from ddgs import DDGS
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Scheduler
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

client = OpenAI(
    base_url="https://inference-api.nvidia.com",
    api_key=os.environ["NVIDIA_API_KEY"],
)

MODEL = "aws/anthropic/claude-opus-4-5"
SYSTEM_PROMPT = "You are a helpful personal AI assistant. When you need current information, use the web_search tool."
MAX_HISTORY = 20

conversations: Dict[str, List[dict]] = {}

# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for current information. Use this for recent events, facts, or anything that may have changed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"],
            },
        },
    }
]


def run_web_search(query: str) -> str:
    with DDGS() as ddgs:
        results = list(ddgs.text(query, max_results=5))
    if not results:
        return "No results found."
    lines = []
    for r in results:
        lines.append(f"**{r['title']}**\n{r['body']}\nSource: {r['href']}")
    return "\n\n".join(lines)


def dispatch_tool(name: str, arguments: str) -> str:
    args = json.loads(arguments)
    if name == "web_search":
        return run_web_search(args["query"])
    return f"Unknown tool: {name}"


def run_agent(prompt: str) -> str:
    """Run a single non-streaming agent turn. Used by cron jobs."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    while True:
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
        )
        choice = response.choices[0]
        if choice.finish_reason == "tool_calls":
            messages.append(choice.message)
            for tc in choice.message.tool_calls:
                result = dispatch_tool(tc.function.name, tc.function.arguments)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
        else:
            return choice.message.content or ""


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
        result = run_agent(job.prompt)
        cron_jobs[job_id].last_run = datetime.now().isoformat()
        cron_jobs[job_id].last_result = result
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
# Request model
# ---------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Chat endpoint
# ---------------------------------------------------------------------------
@app.post("/api/chat")
async def chat(req: ChatRequest):
    conv_id = req.conversation_id or str(uuid.uuid4())

    if conv_id not in conversations:
        conversations[conv_id] = []

    history = conversations[conv_id]
    history.append({"role": "user", "content": req.message})

    def generate():
        yield f"data: {json.dumps({'type': 'conv_id', 'conversation_id': conv_id})}\n\n"

        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + list(history)
        full_response = ""

        while True:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                stream=True,
            )

            finish_reason = None
            tool_calls_acc: List[dict] = []

            for chunk in stream:
                choice = chunk.choices[0]
                delta = choice.delta
                if choice.finish_reason:
                    finish_reason = choice.finish_reason

                if delta.content:
                    full_response += delta.content
                    yield f"data: {json.dumps({'type': 'text', 'content': delta.content})}\n\n"

                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        while len(tool_calls_acc) <= idx:
                            tool_calls_acc.append({"id": "", "name": "", "arguments": ""})
                        if tc.id:
                            tool_calls_acc[idx]["id"] = tc.id
                        if tc.function and tc.function.name:
                            tool_calls_acc[idx]["name"] = tc.function.name
                        if tc.function and tc.function.arguments:
                            tool_calls_acc[idx]["arguments"] += tc.function.arguments

            if finish_reason == "tool_calls" and tool_calls_acc:
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": tc["arguments"]},
                        }
                        for tc in tool_calls_acc
                    ],
                })
                for tc in tool_calls_acc:
                    yield f"data: {json.dumps({'type': 'tool_call', 'tool': tc['name'], 'args': tc['arguments']})}\n\n"
                    result = dispatch_tool(tc["name"], tc["arguments"])
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": result,
                    })
                continue

            break

        history.append({"role": "assistant", "content": full_response})
        if len(history) > MAX_HISTORY:
            conversations[conv_id] = history[-MAX_HISTORY:]

        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.delete("/api/chat/{conversation_id}")
async def clear_conversation(conversation_id: str):
    conversations.pop(conversation_id, None)
    return {"status": "cleared"}
