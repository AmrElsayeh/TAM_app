# 🇸🇦 Saudi Arabia Trip Planner — API

An AI-powered trip planning and booking API for Saudi Arabia, built with FastAPI + OpenAI + MCP.

---

## Project Structure

```
Tourism app/
│
├── api.py                      ← FastAPI app (start here)
├── session_store.py            ← In-memory session management
├── main.py                     ← CLI mode (optional, for testing)
│
├── planner/
│   ├── __init__.py
│   ├── planner_agent.py        ← Orchestrates the planning conversation
│   ├── agent_loop.py           ← LLM + tool-call loop
│   ├── planning_mcp_server.py  ← MCP server exposing plan_trip / book_trip
│   ├── prompts.py              ← System prompt
│   └── logger.py              ← Shared structured logger
│
├── booking/
│   ├── __init__.py
│   ├── booking_agent.py        ← Booking agent (hotels, restaurants, activities)
│   └── booking_mcp_server.py  ← MCP server exposing booking tools
│
├── requirements.txt
├── .env.example
└── .gitignore
```

---

## Prerequisites

| Tool | Minimum version | Check with |
|------|----------------|------------|
| Python | 3.11+ | `python --version` |
| pip | any recent | `pip --version` |

---

## Setup (step by step)

### 1 — Get the code

If you received a zip file, extract it.  
If you are cloning from git:

```bash
git clone <repo-url>
cd "Tourism app"
```

---

### 2 — Create a virtual environment

```bash
# Windows
python -m venv .venv
.venv\Scripts\activate

# macOS / Linux
python -m venv .venv
source .venv/bin/activate
```

You should see `(.venv)` at the start of your terminal prompt.

---

### 3 — Install dependencies

```bash
pip install -r requirements.txt
```

---

### 4 — Set up your environment variables

```bash
# Windows
copy .env.example .env

# macOS / Linux
cp .env.example .env
```

Now open `.env` in any text editor and replace the placeholder with your real OpenAI API key:

```
OPENAI_API_KEY=sk-your-real-key-here
```

> ⚠️ Never share or commit the `.env` file. It is already in `.gitignore`.

---

### 5 — Run the API server

```bash
uvicorn api:app --reload --port 8000
```

You should see:

```
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Started reloader process
```

---

### 6 — Explore the interactive docs

Open your browser and go to:

```
http://localhost:8000/docs
```

You will see the full Swagger UI where you can test every endpoint without writing any code.

---

## API Quick Reference

### Base URL
```
http://localhost:8000
```

---

### `GET /health`
Check that the server is running.

```bash
curl http://localhost:8000/health
# → {"status":"ok"}
```

---

### `POST /session/start`
Create a new planning session. Returns a `session_id` — **save this**, you need it for all other calls.

```bash
curl -X POST http://localhost:8000/session/start \
  -H "Content-Type: application/json" \
  -d '{
    "preferences": {
      "cities": ["Riyadh"],
      "duration_days": 5,
      "num_travelers": 2,
      "budget_usd": 4000,
      "start_date": "2026-04-10"
    }
  }'
```

Response:
```json
{
  "session_id": "3f8a1b2c-...",
  "message": "Session started. Send a message to begin planning."
}
```

---

### `POST /session/{session_id}/chat`
Send a message to the agent. The agent remembers the full conversation — just send the new message each time.

```bash
curl -X POST http://localhost:8000/session/3f8a1b2c-.../chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Generate a trip plan for me"}'
```

Response:
```json
{
  "session_id": "3f8a1b2c-...",
  "reply": "Here is your 5-day plan for Riyadh..."
}
```

---

### `POST /session/{session_id}/book`
Trigger booking. The agent uses the plan from its conversation history.  
You can optionally pass `plan_json` directly if you want to override it.

```bash
curl -X POST http://localhost:8000/session/3f8a1b2c-.../book \
  -H "Content-Type: application/json" \
  -d '{}'
```

---

### `GET /session/{session_id}`
Get session info and full conversation history (user + assistant turns only).

```bash
curl http://localhost:8000/session/3f8a1b2c-...
```

---

### `DELETE /session/{session_id}`
End and clean up a session when the user is done.

```bash
curl -X DELETE http://localhost:8000/session/3f8a1b2c-...
```

---

## Typical frontend flow

```
1. POST /session/start              → save session_id
2. POST /session/{id}/chat          → "Generate a plan"
3. POST /session/{id}/chat          → "Make day 3 more relaxing"
4. POST /session/{id}/chat          → "Yes, book it"
          (or POST /session/{id}/book)
5. DELETE /session/{id}             → cleanup on logout / tab close
```

---

## Logging

Log files are written to the `logs/` directory:

| File | Contents |
|------|----------|
| `logs/planner.log` | All events (JSON, one per line) |
| `logs/planner_errors.log` | Errors only |

Coloured logs also appear in the terminal during development.

To change the log level, edit `.env`:
```
LOG_LEVEL=INFO   # less verbose
LOG_LEVEL=DEBUG  # most verbose (default)
```

---

## Common errors

| Error | Cause | Fix |
|-------|-------|-----|
| `OPENAI_API_KEY not set` | Missing or wrong key in `.env` | Check your `.env` file |
| `No module named 'planner'` | Running from wrong directory | `cd` into the `Tourism app` folder first |
| `Address already in use` | Port 8000 is taken | Use `--port 8001` or kill the other process |
| `Session not found or expired` | Session older than 1 hour | Call `POST /session/start` again |

---

## Notes

- Sessions are **in-memory** — they are lost if the server restarts. This is fine for local development.
- The API currently allows all origins (`CORS: *`). Restrict this to your frontend's domain before going to production.
- Python **3.11 or higher** is required. The code uses `X | Y` union type hints which are not available in older versions.
