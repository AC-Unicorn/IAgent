"""
Tool definitions, implementations, and dispatch for the personal financial agent.

Adding a new tool:
  1. Add an entry to TOOLS.
  2. Implement a run_<name>() function.
  3. Add an elif branch in dispatch_tool().
"""

import os
import json
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, date
from ddgs import DDGS
import yfinance as yf
from openai import OpenAI

# ---------------------------------------------------------------------------
# File paths & SMTP config
# ---------------------------------------------------------------------------
_BASE = os.path.dirname(__file__)
WATCHLIST_FILE    = os.path.join(_BASE, "watchlist.json")
KNOWLEDGE_FILE    = os.path.join(_BASE, "knowledge_base.json")
FITNESS_STATS_FILE   = os.path.join(_BASE, "fitness_stats.json")
WORKOUT_HISTORY_FILE = os.path.join(_BASE, "workout_history.json")

IMAGE_MODEL = "gcp/google/gemini-3-pro-image-preview"
_image_client: OpenAI = None

def _get_image_client() -> OpenAI:
    global _image_client
    if _image_client is None:
        _image_client = OpenAI(
            api_key=os.environ.get("NVIDIA_API_KEY", ""),
            base_url="https://inference-api.nvidia.com",
        )
    return _image_client

SMTP_HOST         = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT         = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER         = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD     = os.environ.get("SMTP_PASSWORD", "")
REPORT_EMAIL_FROM = os.environ.get("REPORT_EMAIL_FROM", SMTP_USER)
REPORT_EMAIL_TO   = os.environ.get("REPORT_EMAIL_TO", "")

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are a personal financial assistant with access to real-time asset prices, news, a persistent knowledge base, and email delivery.

## Your capabilities
- **get_watchlist** — retrieve the user's tracked tickers before any financial analysis
- **get_asset_prices** — fetch current prices and daily change for any list of tickers
- **search_asset_news** — search recent news for a specific asset
- **web_search** — search the web for any general information
- **save_knowledge** — persist today's market summary and key takeaways to the knowledge base
- **query_knowledge** — retrieve historical summaries to answer long-term trend questions
- **update_watchlist** — add or remove tickers from the user's watchlist
- **send_email_report** — deliver a formatted report via email

## Behavioral rules
1. When asked about financial assets or producing a daily report, always call get_watchlist first to know which tickers to process.
2. When producing a daily report: (a) fetch prices, (b) search news per asset, (c) synthesize a summary with 3-5 key takeaways, (d) call save_knowledge to persist it, (e) call send_email_report to deliver it.
3. When answering long-term trend questions ("how has gold performed this year"), call query_knowledge before drawing conclusions.
4. Never fabricate prices — always use get_asset_prices for current data.
5. Format reports in clean Markdown with headers, bullet points, and a price table."""

# ---------------------------------------------------------------------------
# Tool schemas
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
    },
    {
        "type": "function",
        "function": {
            "name": "get_watchlist",
            "description": "Get the user's list of tracked asset tickers. Always call this first before any financial analysis.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_watchlist",
            "description": "Add or remove a ticker from the user's watchlist.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["add", "remove"],
                        "description": "Whether to add or remove the ticker",
                    },
                    "ticker": {
                        "type": "string",
                        "description": "Yahoo Finance ticker symbol, e.g. 'GC=F' or 'LIT'",
                    },
                },
                "required": ["action", "ticker"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_asset_prices",
            "description": "Fetch current prices and daily change percentage for a list of asset tickers using Yahoo Finance.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tickers": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of Yahoo Finance ticker symbols, e.g. ['GC=F', 'LIT', 'AAPL']",
                    }
                },
                "required": ["tickers"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_asset_news",
            "description": "Search recent news headlines and analysis for a specific asset.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {
                        "type": "string",
                        "description": "Ticker symbol, e.g. 'GC=F'",
                    },
                    "asset_name": {
                        "type": "string",
                        "description": "Human-readable asset name, e.g. 'Gold' or 'Lithium ETF'",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Number of results to return (default 5, max 10)",
                    },
                },
                "required": ["ticker", "asset_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_knowledge",
            "description": "Save today's market summary and key takeaways to the persistent knowledge base.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {
                        "type": "string",
                        "description": "ISO date string, e.g. '2026-03-31'",
                    },
                    "summary": {
                        "type": "string",
                        "description": "One-paragraph market summary",
                    },
                    "takeaways": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of 3-5 key bullet-point takeaways",
                    },
                    "prices": {
                        "type": "object",
                        "description": "Dict of ticker to close price, e.g. {'GC=F': 2345.10}",
                    },
                },
                "required": ["date", "summary", "takeaways", "prices"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_knowledge",
            "description": "Retrieve historical knowledge base entries to answer long-term trend questions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {
                        "type": "string",
                        "description": "ISO date string (inclusive), e.g. '2026-01-01'",
                    },
                    "end_date": {
                        "type": "string",
                        "description": "ISO date string (inclusive), defaults to today",
                    },
                    "tickers": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional — only return entries that include prices for these tickers",
                    },
                },
                "required": ["start_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_email_report",
            "description": "Send a financial report via email.",
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {
                        "type": "string",
                        "description": "Email subject line",
                    },
                    "body_markdown": {
                        "type": "string",
                        "description": "Full report in Markdown format",
                    },
                },
                "required": ["subject", "body_markdown"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": "Generate a new image from a text description.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "Detailed description of the image to generate",
                    }
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_image",
            "description": "Edit or transform the image the user has attached to the conversation. Use this when the user wants to modify, retouch, restyle, or transform an image they have uploaded.",
            "parameters": {
                "type": "object",
                "properties": {
                    "instruction": {
                        "type": "string",
                        "description": "Precise editing instruction, e.g. 'convert to watercolor style' or 'remove the background'",
                    }
                },
                "required": ["instruction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_user_stats",
            "description": "Retrieve the user's saved fitness stats (height, weight, age, etc.).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_user_stats",
            "description": "Save or update the user's fitness stats. Pass only the fields you want to set or update.",
            "parameters": {
                "type": "object",
                "properties": {
                    "height_cm":   {"type": "number", "description": "Height in centimetres"},
                    "weight_kg":   {"type": "number", "description": "Weight in kilograms"},
                    "age":         {"type": "integer", "description": "Age in years"},
                    "body_fat_pct":{"type": "number", "description": "Body fat percentage"},
                    "notes":       {"type": "string", "description": "Any other notes about the user's physique or goals"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_workout",
            "description": "Save a completed workout session to the workout history.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {
                        "type": "string",
                        "description": "ISO date string, e.g. '2026-04-02'",
                    },
                    "summary": {
                        "type": "string",
                        "description": "One-line description of the session, e.g. 'Upper body — bench, rows, OHP'",
                    },
                    "exercises": {
                        "type": "array",
                        "description": "Optional structured exercise list",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name":      {"type": "string"},
                                "sets":      {"type": "integer"},
                                "reps":      {"type": "integer"},
                                "weight_kg": {"type": "number"},
                                "notes":     {"type": "string"},
                            },
                            "required": ["name"],
                        },
                    },
                    "notes": {
                        "type": "string",
                        "description": "Free-text notes: how it felt, PRs hit, injuries, etc.",
                    },
                },
                "required": ["date", "summary"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_workout_history",
            "description": "Retrieve past workout sessions, optionally filtered by date range.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {
                        "type": "string",
                        "description": "ISO date string (inclusive). Defaults to 30 days ago.",
                    },
                    "end_date": {
                        "type": "string",
                        "description": "ISO date string (inclusive). Defaults to today.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max number of sessions to return (default 20).",
                    },
                },
            },
        },
    },
]

# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------
DEFAULT_WATCHLIST = ["GC=F", "LIT"]


def run_web_search(query: str, max_results: int = 5) -> str:
    with DDGS() as ddgs:
        results = list(ddgs.text(query, max_results=max_results))
    if not results:
        return "No results found."
    lines = []
    for r in results:
        lines.append(f"**{r['title']}**\n{r['body']}\nSource: {r['href']}")
    return "\n\n".join(lines)


def run_get_watchlist() -> str:
    if not os.path.exists(WATCHLIST_FILE):
        with open(WATCHLIST_FILE, "w") as f:
            json.dump(DEFAULT_WATCHLIST, f)
        return json.dumps(DEFAULT_WATCHLIST)
    with open(WATCHLIST_FILE) as f:
        return json.dumps(json.load(f))


def run_update_watchlist(action: str, ticker: str) -> str:
    if os.path.exists(WATCHLIST_FILE):
        with open(WATCHLIST_FILE) as f:
            watchlist = json.load(f)
    else:
        watchlist = list(DEFAULT_WATCHLIST)

    ticker = ticker.upper()
    if action == "add":
        if ticker not in watchlist:
            watchlist.append(ticker)
    elif action == "remove":
        watchlist = [t for t in watchlist if t != ticker]

    with open(WATCHLIST_FILE, "w") as f:
        json.dump(watchlist, f)
    return f"Watchlist updated: {watchlist}"


def run_get_asset_prices(tickers: list) -> str:
    if not tickers:
        return "No tickers provided."
    try:
        df = yf.download(tickers, period="5d", interval="1d", progress=False, auto_adjust=True)
    except Exception as e:
        return f"Error fetching prices: {e}"

    if df.empty:
        return "No price data returned. Check that the ticker symbols are valid."

    # yfinance returns multi-level columns for multiple tickers, single-level for one
    close = df["Close"] if "Close" in df.columns else df.xs("Close", axis=1, level=0)

    lines = [
        "| Ticker | Latest Close | Prev Close | Change % | As of Date |",
        "|--------|-------------|------------|----------|------------|",
    ]
    for ticker in (tickers if isinstance(tickers, list) else [tickers]):
        try:
            col = close[ticker] if hasattr(close, "columns") else close
            col = col.dropna()
            if len(col) < 1:
                lines.append(f"| {ticker} | N/A | N/A | N/A | N/A |")
                continue
            latest = col.iloc[-1]
            prev = col.iloc[-2] if len(col) >= 2 else latest
            change_pct = ((latest - prev) / prev * 100) if prev != 0 else 0
            as_of = col.index[-1].strftime("%Y-%m-%d")
            lines.append(f"| {ticker} | {latest:.4f} | {prev:.4f} | {change_pct:+.2f}% | {as_of} |")
        except Exception:
            lines.append(f"| {ticker} | Error | Error | Error | Error |")

    return "\n".join(lines)


def run_search_asset_news(ticker: str, asset_name: str, max_results: int = 5) -> str:
    max_results = min(max_results, 10)
    query = f"{asset_name} ({ticker}) price news analysis {datetime.now().strftime('%B %Y')}"
    return run_web_search(query, max_results=max_results)


def run_save_knowledge(entry_date: str, summary: str, takeaways: list, prices: dict) -> str:
    if os.path.exists(KNOWLEDGE_FILE):
        with open(KNOWLEDGE_FILE) as f:
            entries = json.load(f)
    else:
        entries = []

    entries.append({
        "date": entry_date,
        "saved_at": datetime.now().isoformat(),
        "summary": summary,
        "takeaways": takeaways,
        "prices": prices,
    })

    with open(KNOWLEDGE_FILE, "w") as f:
        json.dump(entries, f, indent=2)
    return f"Saved knowledge entry for {entry_date}."


def run_query_knowledge(start_date: str, end_date: str = None, tickers: list = None) -> str:
    if not os.path.exists(KNOWLEDGE_FILE):
        return "Knowledge base is empty."
    with open(KNOWLEDGE_FILE) as f:
        entries = json.load(f)

    end = end_date or date.today().isoformat()
    filtered = [e for e in entries if start_date <= e.get("date", "") <= end]
    if tickers:
        filtered = [e for e in filtered if any(t in e.get("prices", {}) for t in tickers)]

    # Cap at 90 entries to avoid context overflow
    filtered = filtered[-90:]
    if not filtered:
        return "No knowledge base entries found for the given date range."
    return json.dumps(filtered, indent=2)


def run_send_email_report(subject: str, body_markdown: str) -> str:
    if not all([SMTP_USER, SMTP_PASSWORD, REPORT_EMAIL_TO]):
        return "Email not configured. Set SMTP_USER, SMTP_PASSWORD, and REPORT_EMAIL_TO in .env."

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = REPORT_EMAIL_FROM
    msg["To"] = REPORT_EMAIL_TO
    msg.attach(MIMEText(body_markdown, "plain"))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.sendmail(REPORT_EMAIL_FROM, REPORT_EMAIL_TO, msg.as_string())
        return f"Email sent to {REPORT_EMAIL_TO}."
    except smtplib.SMTPException as e:
        return f"Failed to send email: {e}"


def _image_response_to_markdown(content: str, alt: str) -> str:
    """Wrap a bare data URL in markdown so the frontend renders it as an image."""
    if content.startswith("data:image/"):
        return f"![{alt}]({content})"
    return content


def run_generate_image(prompt: str) -> str:
    try:
        response = _get_image_client().chat.completions.create(
            model=IMAGE_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
            max_tokens=256,
        )
        content = response.choices[0].message.content or ""
        return _image_response_to_markdown(content, "Generated image")
    except Exception as e:
        return f"Image generation failed: {e}"


def run_edit_image(image_data: str, instruction: str) -> str:
    if not image_data:
        return "No image attached. Please upload an image first, then ask me to edit it."
    try:
        response = _get_image_client().chat.completions.create(
            model=IMAGE_MODEL,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_data}},
                    {"type": "text", "text": instruction},
                ],
            }],
            temperature=0.7,
            max_tokens=256,
        )
        content = response.choices[0].message.content or ""
        return _image_response_to_markdown(content, "Edited image")
    except Exception as e:
        return f"Image editing failed: {e}"


def run_get_user_stats() -> str:
    if not os.path.exists(FITNESS_STATS_FILE):
        return "No fitness stats saved yet."
    with open(FITNESS_STATS_FILE) as f:
        return json.dumps(json.load(f), indent=2)


def run_update_user_stats(**kwargs) -> str:
    stats = {}
    if os.path.exists(FITNESS_STATS_FILE):
        with open(FITNESS_STATS_FILE) as f:
            stats = json.load(f)
    stats.update({k: v for k, v in kwargs.items() if v is not None})
    stats["updated_at"] = datetime.now().isoformat()
    with open(FITNESS_STATS_FILE, "w") as f:
        json.dump(stats, f, indent=2)
    return f"Fitness stats updated: {stats}"


def run_log_workout(workout_date: str, summary: str, exercises: list = None, notes: str = None) -> str:
    sessions = []
    if os.path.exists(WORKOUT_HISTORY_FILE):
        with open(WORKOUT_HISTORY_FILE) as f:
            sessions = json.load(f)
    entry = {
        "date": workout_date,
        "logged_at": datetime.now().isoformat(),
        "summary": summary,
    }
    if exercises:
        entry["exercises"] = exercises
    if notes:
        entry["notes"] = notes
    sessions.append(entry)
    with open(WORKOUT_HISTORY_FILE, "w") as f:
        json.dump(sessions, f, indent=2)
    return f"Workout logged for {workout_date}: {summary}"


def run_get_workout_history(start_date: str = None, end_date: str = None, limit: int = 20) -> str:
    if not os.path.exists(WORKOUT_HISTORY_FILE):
        return "No workout history yet."
    with open(WORKOUT_HISTORY_FILE) as f:
        sessions = json.load(f)
    end = end_date or date.today().isoformat()
    if start_date:
        sessions = [s for s in sessions if start_date <= s.get("date", "") <= end]
    sessions = sessions[-limit:]
    if not sessions:
        return "No workouts found for the given date range."
    return json.dumps(sessions, indent=2)


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
def dispatch_tool(name: str, arguments: str, current_image: str = None) -> str:
    args = json.loads(arguments)
    if name == "web_search":
        return run_web_search(args["query"])
    elif name == "get_watchlist":
        return run_get_watchlist()
    elif name == "update_watchlist":
        return run_update_watchlist(args["action"], args["ticker"])
    elif name == "get_asset_prices":
        return run_get_asset_prices(args["tickers"])
    elif name == "search_asset_news":
        return run_search_asset_news(args["ticker"], args["asset_name"], args.get("max_results", 5))
    elif name == "save_knowledge":
        return run_save_knowledge(args["date"], args["summary"], args["takeaways"], args["prices"])
    elif name == "query_knowledge":
        return run_query_knowledge(args["start_date"], args.get("end_date"), args.get("tickers"))
    elif name == "send_email_report":
        return run_send_email_report(args["subject"], args["body_markdown"])
    elif name == "generate_image":
        return run_generate_image(args["prompt"])
    elif name == "edit_image":
        return run_edit_image(current_image, args["instruction"])
    elif name == "get_user_stats":
        return run_get_user_stats()
    elif name == "update_user_stats":
        return run_update_user_stats(**args)
    elif name == "log_workout":
        return run_log_workout(args["date"], args["summary"], args.get("exercises"), args.get("notes"))
    elif name == "get_workout_history":
        return run_get_workout_history(args.get("start_date"), args.get("end_date"), args.get("limit", 20))
    return f"Unknown tool: {name}"
