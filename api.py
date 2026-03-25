"""
api.py — FastAPI entry point for the Saudi Arabia Trip Planner.

Run with:
    uvicorn api:app --reload --port 8000

Endpoints
─────────
POST /session/start          Create a session with user preferences
POST /session/{id}/chat      Send a message; get the agent's reply
POST /session/{id}/book      Trigger booking for the current plan
GET  /session/{id}           Get session info + conversation history
DELETE /session/{id}         End and delete a session
GET  /health                 Health check
"""

import os
import sys

# ── make sure the project root is importable ─────────────────────────────────
_HERE         = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = _HERE                          # api.py lives at the project root
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from contextlib import asynccontextmanager
from typing import Any

import asyncio
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from planner.planner_agent import PlannerAgent
from planner.logger import get_logger
from session_store import create_session, get_session, delete_session, purge_expired

log = get_logger(__name__)

SERVER_SCRIPT = os.path.join(_PROJECT_ROOT, "planner", "planning_mcp_server.py")


# ── Lifespan (startup / shutdown) ─────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("API starting up")

    # Background task: purge expired sessions every 10 minutes
    async def _cleanup():
        while True:
            await asyncio.sleep(600)
            purge_expired()

    task = asyncio.create_task(_cleanup())
    yield
    task.cancel()
    log.info("API shutting down")


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Saudi Arabia Trip Planner API",
    description="AI-powered trip planning and booking for Saudi Arabia.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],       # tighten this to your frontend domain in production
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request / Response schemas ────────────────────────────────────────────────

# class Preferences(BaseModel):
#     cities:        list[str]       = Field(...,  example=["Riyadh", "AlUla"])
#     duration_days: int             = Field(...,  example=5)
#     num_travelers: int             = Field(...,  example=2)
#     budget_usd:    float | None    = Field(None, example=4000)
#     start_date:    str | None      = Field(None, example="2026-04-10",
#                                            description="ISO date YYYY-MM-DD")
from pydantic import BaseModel, Field
from typing import List, Optional, Literal


class Dependent(BaseModel):
    member_name: str
    member_code: str


class Preferences(BaseModel):
    # # Step 0 - Current location
    # current_country: str = Field(default="Saudi Arabia")
    # current_city: str

    # Step 1 - Destination
    destination_country: str = Field(default="Saudi Arabia")
    destination_city: str

    # Step 2 - Travelers
    primary_traveler_name: str
    travelers_count: int
    duration_days: int
    dependents: List[Dependent] = []

    # Step 3 - Dates
    start_date: str  # YYYY-MM-DD
    end_date: str

    # Step 4 - Budget & hotel & food
    budget_level: Literal["Budget", "Mid-range", "Luxury"]
    hotel_style: Literal["3-star", "4-star", "5-star", "Resort", "Family Apartment"]
    food_preference: Literal[
        "Local + International",
        "Halal Focused",
        "Fine Dining",
        "Street Food",
        "Seafood",
        "Vegetarian"
    ]

    # Step 5 - Transport & experiences
    transport_style: Literal[
        "Taxi + Metro",
        "Rental Car",
        "Private Transfer",
        "Public Transport"
    ]
    religious_interest: Literal[
        "High Priority",
        "Balanced",
        "Not a Focus"
    ]
    preferred_experiences: List[str]

    # Step 6 - Family mode
    owner_plans_dependents: Optional[bool] = True

class StartSessionRequest(BaseModel):
    preferences: Preferences


class StartSessionResponse(BaseModel):
    session_id: str
    message:    str


class ChatRequest(BaseModel):
    message: str = Field(..., example="Generate a trip plan for me")


class ChatResponse(BaseModel):
    session_id: str
    reply:      str


class BookRequest(BaseModel):
    """
    Optionally pass the plan JSON directly.
    If omitted, the agent will use the plan already in its conversation history.
    """
    plan_json: str | None = None


class BookResponse(BaseModel):
    session_id:  str
    booking_result: str


class SessionInfoResponse(BaseModel):
    session_id:   str
    preferences:  dict
    history:      list[dict[str, Any]]
    message_count: int


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    """Simple liveness check."""
    return {"status": "ok"}


@app.post("/session/start", response_model=StartSessionResponse, status_code=201)
async def start_session(body: StartSessionRequest):
    """
    Create a new planning session.

    The frontend should store the returned session_id and pass it in every
    subsequent request.
    """
    prefs = body.preferences.model_dump(exclude_none=True)

    agent = PlannerAgent(
        server_script=SERVER_SCRIPT,
        preferences_json=prefs,
    )

    session_id = create_session(agent, prefs)
    log.info(f"New session {session_id} | prefs={prefs}")

    return StartSessionResponse(
        session_id=session_id,
        message="Session started. Send a message to begin planning.",
    )


@app.post("/session/{session_id}/chat", response_model=ChatResponse)
async def chat(session_id: str, body: ChatRequest):
    """
    Send a message to the planner agent and get a reply.

    Multi-turn: the agent remembers the full conversation within the session.
    Typical flow:
      1. User: "Generate a plan"          → agent calls plan_trip tool, returns itinerary
      2. User: "Make day 3 more relaxing" → agent adjusts
      3. User: "Yes, book it"             → agent calls book_trip tool
    """
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found or expired.")

    log.info(f"[{session_id}] user: {body.message!r}")

    reply = await session.agent.run_once(body.message)

    if reply is None:
        log.error(f"[{session_id}] Agent returned None (loop exhausted)")
        raise HTTPException(
            status_code=500,
            detail="The agent could not produce an answer. Please try again.",
        )

    log.info(f"[{session_id}] agent: {reply[:120]!r}…")
    return ChatResponse(session_id=session_id, reply=reply)


@app.post("/session/{session_id}/book", response_model=BookResponse)
async def book(session_id: str, body: BookRequest):
    """
    Explicitly trigger booking.

    If plan_json is provided it is used directly; otherwise the agent
    derives the plan from its existing conversation history.
    """
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found or expired.")

    user_message = (
        f"Please book this trip: {body.plan_json}"
        if body.plan_json
        else "Yes, please book the trip we just planned."
    )

    log.info(f"[{session_id}] booking triggered")

    result = await session.agent.run_once(user_message)

    if result is None:
        raise HTTPException(status_code=500, detail="Booking agent returned no result.")

    return BookResponse(session_id=session_id, booking_result=result)


@app.get("/session/{session_id}", response_model=SessionInfoResponse)
def get_session_info(session_id: str):
    """Return session metadata and the full conversation history."""
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found or expired.")

    # Strip system messages — expose only user/assistant turns to the frontend
    visible_history = [
        msg for msg in session.agent.history
        if msg["role"] in ("user", "assistant")
    ]

    return SessionInfoResponse(
        session_id=session_id,
        preferences=session.preferences,
        history=visible_history,
        message_count=len(visible_history),
    )


@app.delete("/session/{session_id}", status_code=204)
def end_session(session_id: str):
    """End and clean up a session."""
    if not delete_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found.")
    log.info(f"Session {session_id} ended by client")