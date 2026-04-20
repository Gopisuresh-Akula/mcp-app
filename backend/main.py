"""
backend/main.py — FastAPI backend that acts as an MCP CLIENT.

This app:
  1. Connects to the MCP Server (localhost:8001) on startup
  2. Discovers all available tools automatically
  3. Converts them to OpenAI function-calling format
  4. Runs an agent loop on each chat request
  5. Routes all tool calls through the MCP server
  6. Streams the answer back to the browser via SSE

Architecture:
  Browser → FastAPI (MCP Client) → MCP Server → Tools
                        ↕
                    OpenAI API

Run (after starting mcp-server/server.py):
  uvicorn main:app --reload --port 8000
"""

import json
import asyncio
from contextlib import asynccontextmanager
from typing import Generator

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from openai import OpenAI

from mcp import ClientSession
from mcp.client.sse import sse_client

# ─── Config ───────────────────────────────────────────────────────────────────

MCP_SERVER_URL = "http://localhost:8001/sse"
OPENAI_MODEL   = "gpt-4o-mini"

SYSTEM_PROMPT = """You are a smart assistant connected to an MCP (Model Context Protocol) server.
You have access to tools provided by the MCP server: math, weather, time, unit conversion, and notes.
Use them proactively whenever a question requires real data or computation.
You can call multiple tools in parallel when they are independent.
Be concise and helpful."""

# ─── State ────────────────────────────────────────────────────────────────────

openai_client  = OpenAI()
mcp_tools_cache: list[dict] = []      # OpenAI-format tool definitions
tool_names_cache: list[str] = []      # for the /api/tools endpoint


# ─── MCP helpers ──────────────────────────────────────────────────────────────

def _mcp_to_openai(mcp_tool) -> dict:
    """Convert one MCP tool definition → OpenAI function-calling format."""
    return {
        "type": "function",
        "function": {
            "name":        mcp_tool.name,
            "description": mcp_tool.description or "",
            "parameters":  mcp_tool.inputSchema or {"type": "object", "properties": {}},
        }
    }


async def discover_tools() -> list[dict]:
    """Connect to MCP server, list tools, convert to OpenAI format."""
    try:
        async with sse_client(MCP_SERVER_URL) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.list_tools()
                return result.tools
    except Exception as e:
        print(f"[MCP] Could not discover tools: {e}")
        return []


async def call_mcp_tool(tool_name: str, arguments: dict) -> str:
    """Open a fresh MCP connection, call one tool, return the result text."""
    try:
        async with sse_client(MCP_SERVER_URL) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
                if result.content:
                    return result.content[0].text
                return "(no result)"
    except Exception as e:
        return f"MCP error: {e}"


# ─── Lifespan ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Discover tools from MCP server on startup
    global mcp_tools_cache, tool_names_cache
    print("[startup] Connecting to MCP server to discover tools...")
    raw = await discover_tools()
    mcp_tools_cache  = [_mcp_to_openai(t) for t in raw]
    tool_names_cache = [t.name for t in raw]
    if mcp_tools_cache:
        print(f"[startup] Found {len(mcp_tools_cache)} MCP tools: {', '.join(tool_names_cache)}")
    else:
        print("[startup] WARNING: No MCP tools found. Is the MCP server running?")
    yield


# ─── App ──────────────────────────────────────────────────────────────────────

app = FastAPI(title="MCP Chat Backend", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


# ─── Models ───────────────────────────────────────────────────────────────────

class Message(BaseModel):
    role: str
    content: str

class ChatRequest(BaseModel):
    question: str
    history: list[Message] = []


# ─── Agent (SSE generator) ────────────────────────────────────────────────────

def _sse(event: str, payload) -> str:
    data = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return f"data:{event}:{data}\n\n"


async def run_agent(question: str, history: list[dict]) -> Generator:
    """
    MCP agent loop — yields SSE events:
      TOOLS     → list of tool names (for the frontend panel)
      TOOL_CALL → {name, args}
      TOOL_RESULT → {name, result}
      TOKEN     → streamed answer word
      DONE      → turn complete
    """
    yield _sse("TOOLS", tool_names_cache)

    tools = mcp_tools_cache or []

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history[-10:])
    messages.append({"role": "user", "content": question})

    for step in range(10):
        response = openai_client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages,
            tools=tools if tools else None,
            tool_choice="auto" if tools else None,
            temperature=0.1,
        )

        msg    = response.choices[0].message
        reason = response.choices[0].finish_reason

        # ── Final answer — stream it ──────────────────────────
        if reason == "stop" or not getattr(msg, "tool_calls", None):
            stream = openai_client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=messages + [{"role": "assistant",
                                      "content": msg.content or ""}],
                tool_choice="none",
                temperature=0.1,
                stream=True,
            )
            full = []
            for chunk in stream:
                token = chunk.choices[0].delta.content
                if token:
                    yield _sse("TOKEN", token.replace("\n", "\\n"))
                    full.append(token)
            yield _sse("DONE", {"answer": "".join(full)})
            return

        # ── Tool calls — route through MCP ────────────────────
        messages.append(msg)

        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments)

            yield _sse("TOOL_CALL", {"id": tc.id, "name": name, "args": args})

            # ← This is the key line: calling the MCP server, not local code
            result = await call_mcp_tool(name, args)

            yield _sse("TOOL_RESULT", {"id": tc.id, "name": name, "result": result})

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })

    yield _sse("DONE", {"answer": "Max steps reached."})


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return {"status": "ok", "mcp_tools": tool_names_cache}


@app.get("/api/tools")
def get_tools():
    """Returns the list of tools discovered from the MCP server."""
    return {"tools": tool_names_cache, "count": len(tool_names_cache)}


@app.post("/api/chat")
async def chat(req: ChatRequest):
    """Streaming agent response using the MCP server for all tool calls."""
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Empty question.")

    history = [{"role": m.role, "content": m.content} for m in req.history]

    return StreamingResponse(
        run_agent(req.question, history),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/mcp/resources")
async def list_resources():
    """List all resources exposed by the MCP server."""
    try:
        async with sse_client(MCP_SERVER_URL) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                result = await s.list_resources()
                return {"resources": [{"uri": str(res.uri), "name": res.name}
                                       for res in result.resources]}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"MCP Server unreachable: {e}")


@app.get("/api/mcp/resource")
async def read_resource(uri: str):
    """Read the content of a specific MCP resource by URI."""
    try:
        async with sse_client(MCP_SERVER_URL) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                result = await s.read_resource(uri)
                text   = result.contents[0].text if result.contents else ""
                return {"uri": uri, "content": text}
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))
