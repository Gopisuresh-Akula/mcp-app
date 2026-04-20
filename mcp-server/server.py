"""
mcp-server/server.py — Standalone MCP Server (HTTP/SSE transport)

This server runs INDEPENDENTLY on port 8001.
It exposes tools and resources that ANY MCP client can connect to.

This is the real MCP architecture:
  Server = independent service (this file)
  Client = the backend/main.py (FastAPI app)
  Host   = the user's browser via the frontend

Tools:   calculate, get_weather, get_time, convert_units, add_note, delete_note
Resources: notes://all, notes://{id}, stats://server

Run:
  python server.py
  → Server available at http://localhost:8001/sse
"""

import json
import math
from datetime import datetime, timezone, timedelta
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("MCP App Server", version="1.0.0")

NOTES: dict = {}
CALLS: dict = {"total": 0, "by_tool": {}}
START = datetime.now()


# ══════════════════════════════════════════════════════════════════════════════
#  TOOLS
# ══════════════════════════════════════════════════════════════════════════════

def _track(name):
    CALLS["total"] += 1
    CALLS["by_tool"][name] = CALLS["by_tool"].get(name, 0) + 1


@mcp.tool()
def calculate(expression: str) -> str:
    """
    Evaluate any math expression.
    Supports arithmetic, sqrt, log, pi, e, sin, cos, tan, and exponents.
    Examples: '2**10', 'sqrt(144)', '100 * 1.07**5', 'pi * r**2'
    """
    _track("calculate")
    try:
        env = {k: getattr(math, k) for k in dir(math) if not k.startswith("_")}
        return str(round(float(eval(expression, {"__builtins__": {}}, env)), 8))
    except Exception as e:
        return f"Error: {e}"


@mcp.tool()
def get_weather(city: str, unit: str = "celsius") -> str:
    """
    Get current weather for a city.
    Available: London, Paris, Tokyo, New York, Sydney, Dubai, Berlin, Mumbai, Singapore.
    Unit: celsius or fahrenheit.
    """
    _track("get_weather")
    data = {
        "london":    (15, "Partly cloudy", 72),
        "paris":     (18, "Sunny",          55),
        "tokyo":     (22, "Clear",          60),
        "new york":  (14, "Overcast",       68),
        "sydney":    (21, "Sunny",          50),
        "dubai":     (36, "Hot and sunny",  40),
        "berlin":    (12, "Light rain",     80),
        "mumbai":    (31, "Humid",          85),
        "singapore": (28, "Thunderstorms",  90),
    }
    d    = data.get(city.lower().strip(), (20, "Partly cloudy", 60))
    temp = d[0]
    if unit.lower() == "fahrenheit":
        temp = round(temp * 9/5 + 32, 1); sym = "°F"
    else:
        sym = "°C"
    return f"{city.title()}: {temp}{sym}, {d[1]}, Humidity {d[2]}%"


@mcp.tool()
def get_time(utc_offset: int = 0) -> str:
    """
    Get the current date and time.
    utc_offset: hours from UTC. 0=London, -5=New York, 9=Tokyo, 5=Pakistan, 1=Paris.
    """
    _track("get_time")
    tz  = timezone(timedelta(hours=utc_offset))
    now = datetime.now(tz)
    return now.strftime(f"UTC{utc_offset:+d}: %A, %B %d %Y — %I:%M %p")


@mcp.tool()
def convert_units(value: float, from_unit: str, to_unit: str) -> str:
    """Convert between units: km↔miles, kg↔lbs, celsius↔fahrenheit, liters↔gallons, meters↔feet."""
    _track("convert_units")
    c = {
        ("km","miles"):        lambda v: v*0.621371,
        ("miles","km"):        lambda v: v*1.60934,
        ("kg","lbs"):          lambda v: v*2.20462,
        ("lbs","kg"):          lambda v: v*0.453592,
        ("celsius","fahrenheit"): lambda v: v*9/5+32,
        ("fahrenheit","celsius"): lambda v: (v-32)*5/9,
        ("liters","gallons"):  lambda v: v*0.264172,
        ("gallons","liters"):  lambda v: v*3.78541,
        ("meters","feet"):     lambda v: v*3.28084,
        ("feet","meters"):     lambda v: v*0.3048,
    }
    key = (from_unit.lower(), to_unit.lower())
    if key not in c: return f"Unsupported: {from_unit} → {to_unit}"
    return f"{value} {from_unit} = {round(c[key](value), 6)} {to_unit}"


@mcp.tool()
def add_note(title: str, content: str) -> str:
    """Save a note. Returns the note ID. Notes are readable via the notes:// resources."""
    _track("add_note")
    nid = f"note_{len(NOTES)+1:03d}"
    NOTES[nid] = {"title": title, "content": content,
                  "created": datetime.now().strftime("%Y-%m-%d %H:%M")}
    return f"Note saved as {nid}"


@mcp.tool()
def delete_note(note_id: str) -> str:
    """Delete a note by ID. See notes://all resource for available IDs."""
    _track("delete_note")
    if note_id not in NOTES: return f"Not found: {note_id}"
    t = NOTES.pop(note_id)["title"]
    return f"Deleted: '{t}'"


# ══════════════════════════════════════════════════════════════════════════════
#  RESOURCES
# ══════════════════════════════════════════════════════════════════════════════

@mcp.resource("notes://all")
def all_notes() -> str:
    """All saved notes — titles and previews."""
    if not NOTES: return "No notes saved yet."
    return "\n\n".join(
        f"[{k}] {v['title']} ({v['created']})\n{v['content'][:80]}"
        for k, v in NOTES.items()
    )


@mcp.resource("notes://{note_id}")
def get_note(note_id: str) -> str:
    """Full content of a specific note by ID."""
    n = NOTES.get(note_id)
    if not n: return f"Not found: {note_id}. Check notes://all."
    return f"Title: {n['title']}\nCreated: {n['created']}\n\n{n['content']}"


@mcp.resource("stats://server")
def server_stats() -> str:
    """Live server statistics — uptime, call counts per tool."""
    uptime = str(datetime.now() - START).split(".")[0]
    return json.dumps({"uptime": uptime, "total_calls": CALLS["total"],
                       "calls_by_tool": CALLS["by_tool"]}, indent=2)


# ── Run ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("MCP Server starting on http://localhost:8001 ...", flush=True)
    mcp.run(transport="sse", host="0.0.0.0", port=8001)
