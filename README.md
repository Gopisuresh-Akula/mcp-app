# MCP App — Full Stack

A complete full-stack app demonstrating **real MCP architecture** — three separate layers communicating via the Model Context Protocol.

---

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│                    BROWSER (Frontend)                     │
│  Tools panel (lights up) + Chat UI + Resources panel     │
└─────────────────────────┬────────────────────────────────┘
                          │ HTTP + SSE (port 8000)
┌─────────────────────────▼────────────────────────────────┐
│              FASTAPI BACKEND  (MCP CLIENT)                │
│  - Connects to MCP Server on startup                      │
│  - Discovers tools automatically                          │
│  - Runs OpenAI agent loop                                 │
│  - Routes ALL tool calls through MCP protocol            │
└─────────────────────────┬────────────────────────────────┘
                          │ MCP Protocol / HTTP/SSE (port 8001)
┌─────────────────────────▼────────────────────────────────┐
│                  MCP SERVER (standalone)                  │
│  Tools:     calculate, get_weather, get_time,             │
│             convert_units, add_note, delete_note          │
│  Resources: notes://all, notes://{id}, stats://server    │
└──────────────────────────────────────────────────────────┘
```

---

## Project Structure

```
mcp-app/
├── mcp-server/
│   ├── server.py         ← Standalone MCP Server (port 8001)
│   └── requirements.txt
│
├── backend/
│   ├── main.py           ← FastAPI (MCP Client + chat API) (port 8000)
│   └── requirements.txt
│
└── frontend/
    ├── index.html        ← Chat UI with tools panel
    ├── css/style.css
    └── js/app.js
```

---

## Quick Start

### Terminal 1 — MCP Server

```bash
cd mcp-server
pip install -r requirements.txt
python server.py
# → MCP Server running on http://localhost:8001
```

### Terminal 2 — Backend (MCP Client + API)

```bash
cd backend
pip install -r requirements.txt
export OPENAI_API_KEY="sk-..."
uvicorn main:app --reload --port 8000
# → FastAPI running on http://localhost:8000
# → Automatically discovers tools from MCP Server
```

### Browser — Frontend

Open `frontend/index.html` in your browser.

---

## API Endpoints

| Method | URL | Description |
|--------|-----|-------------|
| `GET` | `/api/tools` | Tools discovered from MCP server |
| `POST` | `/api/chat` | Streaming agent (SSE) |
| `GET` | `/api/mcp/resources` | List MCP resources |
| `GET` | `/api/mcp/resource?uri=...` | Read a specific resource |

---

## SSE Event Stream

```
data:TOOLS:["calculate","get_weather",...]
data:TOOL_CALL:{"id":"x","name":"get_weather","args":{"city":"Tokyo"}}
data:TOOL_RESULT:{"id":"x","name":"get_weather","result":"Tokyo: 22°C..."}
data:TOKEN:The weather
data:TOKEN: in Tokyo
data:TOKEN: is...
data:DONE:{"answer":"The weather in Tokyo is 22°C and clear."}
```

---

## What Makes This Real MCP

In regular function calling, tools run **inside your app code**.

In this app, every tool call goes:

```
OpenAI says "call get_weather(Tokyo)"
        ↓
FastAPI backend receives tool_call
        ↓
FastAPI calls MCP Server via HTTP/SSE protocol
        ↓
MCP Server executes get_weather("Tokyo")
        ↓
Result returns through MCP protocol → FastAPI → OpenAI → browser
```

The MCP server is **completely independent** — you could replace it with any MCP server (GitHub, Notion, your database) and the backend works without code changes.

---

## MCP Resources

Resources can be read from the backend:

```bash
# List all resources
curl http://localhost:8000/api/mcp/resources

# Read a resource
curl "http://localhost:8000/api/mcp/resource?uri=notes://all"
curl "http://localhost:8000/api/mcp/resource?uri=stats://server"
```
