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
import json
import re
from datetime import datetime
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from country_dictionary import COUNTRY_ALIASES, countries_for_dropdown
from local_assistant import LOCAL_ASSISTANT_MODEL, generate_local_assistant_reply
from planner.planner_agent import PlannerAgent
from config.logger import get_logger
from session_store import create_session, get_session, delete_session, purge_expired

log = get_logger(__name__)

SERVER_SCRIPT = os.path.join(_PROJECT_ROOT, "planner", "planning_mcp_server.py")


def _read_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ALLOW_ORIGINS", "*").strip()
    if not raw:
        return ["*"]
    if raw == "*":
        return ["*"]
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["*"]


def _is_api_auth_enabled() -> bool:
    enabled_raw = os.getenv("API_AUTH_ENABLED", "").strip().lower()
    configured_key = os.getenv("API_AUTH_KEY", "").strip()
    if configured_key:
        return True
    return enabled_raw in {"1", "true", "yes", "on"}


API_AUTH_ENABLED = _is_api_auth_enabled()
API_AUTH_KEY = os.getenv("API_AUTH_KEY", "").strip()
API_AUTH_HEADER = os.getenv("API_AUTH_HEADER", "X-API-Key").strip() or "X-API-Key"
OPEN_PATH_PREFIXES = (
    "/health",
    "/docs",
    "/openapi.json",
    "/redoc",
)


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
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_read_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def api_key_auth_middleware(request: Request, call_next):
    if not API_AUTH_ENABLED:
        return await call_next(request)

    path = request.url.path
    if any(path == prefix or path.startswith(f"{prefix}/") for prefix in OPEN_PATH_PREFIXES):
        return await call_next(request)

    incoming_key = request.headers.get(API_AUTH_HEADER) or request.headers.get(API_AUTH_HEADER.lower())
    if not incoming_key:
        # Optional fallback to Authorization: Bearer <key>
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            incoming_key = auth[7:].strip()

    if not incoming_key or incoming_key != API_AUTH_KEY:
        return JSONResponse(
            status_code=401,
            content={"detail": "Unauthorized: invalid API key."},
        )

    return await call_next(request)


# ── Request / Response schemas ────────────────────────────────────────────────

# class Preferences(BaseModel):
#     cities:        list[str]       = Field(...,  example=["Riyadh", "AlUla"])
#     duration_days: int             = Field(...,  example=5)
#     num_travelers: int             = Field(...,  example=2)
#     budget_usd:    float | None    = Field(None, example=4000)
#     start_date:    str | None      = Field(None, example="2026-04-10",
#                                            description="ISO date YYYY-MM-DD")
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
    destination_city: str = Field(default="Riyadh")

    # Step 2 - Travelers
    primary_traveler_name: str = Field(default="Mohamed")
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


class AssistantRequest(BaseModel):
    system_instruction: str = Field(..., min_length=1, max_length=4000)
    user_prompt: str = Field(..., min_length=1, max_length=20000)
    max_tokens: int = Field(400, ge=32, le=8000)
    temperature: float = Field(0.35, ge=0.0, le=1.0)
    model_priority: list[str] | None = Field(
        None,
        description="Optional explicit model fallback order.",
    )
    force_json: bool = Field(
        False,
        description="When true, returns strict JSON-object text.",
    )


class AssistantResponse(BaseModel):
    reply: str
    model: str
    usage: dict[str, int] | None = None


class CountriesResponse(BaseModel):
    countries: list[str]
    aliases: dict[str, list[str]]


# ── Visa schemas ──────────────────────────────────────────────────────────────
 
class VisaStatusRequest(BaseModel):
    user_id:         str = Field(..., example="Mohamed")
    passport_number: str = Field(..., example="AB1234567")
 
 
class HeritagePermitRequest(BaseModel):
    user_id:    str = Field(..., example="Mohamed")
    site_name:  str = Field(..., example="AlUla")
    visit_date: str = Field(..., example="2026-05-15", description="YYYY-MM-DD")
 
 
class VisaResponse(BaseModel):
    reply: str
 
 
# ── VAT schemas ───────────────────────────────────────────────────────────────
 
class ScanReceiptRequest(BaseModel):
    receipt_image_base64: str = Field(..., description="Base64-encoded receipt image.")
 
 
class SubmitVatClaimRequest(BaseModel):
    user_id:      str = Field(..., example="user_42")
    receipt_data: str = Field(..., description="JSON string returned by /vat/scan-receipt.")
 
 
class CheckClaimRequest(BaseModel):
    claim_id: str = Field(..., example="CLAIM-2026-SA-00773")
 
 
class VatResponse(BaseModel):
    reply: str


def _run_local_assistant(request: AssistantRequest) -> tuple[str, str, dict[str, int] | None]:
    result = generate_local_assistant_reply(
        system_instruction=request.system_instruction,
        user_prompt=request.user_prompt,
        max_tokens=request.max_tokens,
        force_json=request.force_json,
    )
    return result.reply, LOCAL_ASSISTANT_MODEL, result.usage


def _extract_quoted_value(label: str, text: str) -> str:
    pattern = rf"{re.escape(label)}\s*:\s*\"([^\"]*)\""
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return ""
    return match.group(1).strip()


def _extract_profile_from_prompt(text: str) -> dict[str, Any]:
    for marker in ("Current travel profile JSON:", "Current profile JSON:"):
        idx = text.find(marker)
        if idx == -1:
            continue
        start = text.find("{", idx)
        if start == -1:
            continue
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return {}


def _extract_user_question(user_prompt: str) -> str:
    for label in ("User question", "User asks", "User message"):
        value = _extract_quoted_value(label, user_prompt)
        if value:
            return value
    return user_prompt.strip()


def _is_create_trip_request(user_prompt: str) -> bool:
    question = _extract_user_question(user_prompt)
    text = (question or user_prompt).lower()
    arabic_text = question or user_prompt
    return (
        "create my trip" in text
        or "create the trip" in text
        or "build my trip" in text
        or "plan my trip" in text
        or "انشئ رحلتي" in arabic_text
        or "انشئ رحلة" in arabic_text
        or "انشاء رحله" in arabic_text
        or "انشاء رحلة" in arabic_text
    )


def _is_structured_assistant_prompt(user_prompt: str) -> bool:
    lower = user_prompt.lower()
    return (
        "extract structured travel fields from the answer" in lower
        or "generate travel recommendations based on this profile" in lower
        or "return strict json only in this format" in lower
        or "write one natural assistant reply" in lower
        or "practical travel advice for this step only" in lower
        or "short professional acknowledgment" in lower
    )


def _is_trip_modification_request(user_prompt: str) -> bool:
    if _is_structured_assistant_prompt(user_prompt):
        return False
    question = _extract_user_question(user_prompt)
    text = question.lower()

    has_modify_keyword = any(
        keyword in text
        for keyword in (
            "modify",
            "adjust",
            "change",
            "update",
            "revise",
            "edit",
            "replan",
            "rewrite",
            "replace",
            "swap",
            "move day",
            "day ",
            "budget",
        )
    ) or any(
        keyword in question
        for keyword in (
            "عدل",
            "عدّل",
            "تعديل",
            "غيّر",
            "غير",
            "غيرلي",
            "غير لي",
            "حدث",
            "حدّث",
            "بدل",
            "استبدل",
            "اليوم",
            "الميزانية",
        )
    )

    has_trip_context = any(
        keyword in text
        for keyword in (
            "trip",
            "itinerary",
            "plan",
            "day",
            "journey",
            "schedule",
        )
    ) or any(
        keyword in question
        for keyword in (
            "رحلة",
            "رحلتي",
            "الخطة",
            "البرنامج",
            "جدول",
            "المسار",
        )
    )

    return has_modify_keyword and has_trip_context


def _is_planner_trip_intent(user_prompt: str) -> bool:
    if _is_structured_assistant_prompt(user_prompt):
        return False
    return _is_create_trip_request(user_prompt) or _is_trip_modification_request(user_prompt)


def _to_int(value: Any, fallback: int) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        if value.isdigit():
            return int(value)
    return fallback


def _normalize_start_date(value: Any) -> str:
    if not value:
        return datetime.utcnow().strftime("%Y-%m-%d")
    text = str(value).strip()
    # Accept full ISO and reduce to yyyy-mm-dd
    if len(text) >= 10 and re.match(r"\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    parsed = None
    for fmt in ("%Y/%m/%d", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except Exception:
            continue
    if parsed:
        return parsed.strftime("%Y-%m-%d")
    return datetime.utcnow().strftime("%Y-%m-%d")


def _budget_to_usd(value: Any) -> float:
    text = str(value or "").strip().lower()
    if text in {"budget", "low", "اقتصادي", "اقتصادية"}:
        return 1500.0
    if text in {"mid-range", "mid range", "متوسطة", "متوسط"}:
        return 3500.0
    if text in {"luxury", "فاخر", "فاخرة"}:
        return 7000.0
    match = re.search(r"(\d+(\.\d+)?)", text)
    if match:
        try:
            return float(match.group(1))
        except Exception:
            pass
    return 3500.0


def _build_planner_preferences_from_profile(profile: dict[str, Any]) -> dict[str, Any]:
    destination_city = str(
        profile.get("destinationCity")
        or profile.get("currentCity")
        or "Riyadh"
    ).strip() or "Riyadh"
    return {
        "cities": [destination_city],
        "duration_days": _to_int(profile.get("tripDurationDays"), 5),
        "num_travelers": _to_int(profile.get("familyMembers"), 1),
        "budget_usd": _budget_to_usd(profile.get("budgetPreference")),
        "start_date": _normalize_start_date(profile.get("tripStartDate")),
    }


async def _run_create_trip_via_planner(user_prompt: str) -> str | None:
    profile = _extract_profile_from_prompt(user_prompt)
    preferences = _build_planner_preferences_from_profile(profile)
    user_question = _extract_user_question(user_prompt)
    if _is_trip_modification_request(user_prompt):
        planner_input = (
            "Update the current trip plan using this request while keeping the same profile: "
            f"{user_question}\n"
            "Return a complete updated day-by-day itinerary."
        )
    elif _is_create_trip_request(user_prompt):
        planner_input = "Generate a complete day-by-day trip plan based on current preferences."
    else:
        planner_input = user_question or "Generate a complete day-by-day trip plan."

    agent = PlannerAgent(
        server_script=SERVER_SCRIPT,
        preferences_json=preferences,
    )
    return await agent.run_once(planner_input)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    """Simple liveness check."""
    return {"status": "ok"}


@app.get("/meta/countries", response_model=CountriesResponse)
def countries_meta():
    return CountriesResponse(
        countries=countries_for_dropdown(),
        aliases=COUNTRY_ALIASES,
    )


@app.post("/assistant/reply", response_model=AssistantResponse)
async def assistant_reply(body: AssistantRequest):
    """
    Mobile chat integration endpoint.
    Uses local apiChat assistant logic (no direct OpenAI call on this route).
    """
    try:
        # Route explicit "create trip" intents to the planner pipeline
        # so users receive the existing day-by-day itinerary response.
        if _is_planner_trip_intent(body.user_prompt):
            planner_reply = await _run_create_trip_via_planner(body.user_prompt)
            if planner_reply and planner_reply.strip():
                return AssistantResponse(
                    reply=planner_reply.strip(),
                    model="apichat-planner-v1",
                    usage=None,
                )

        reply, model, usage = await asyncio.to_thread(_run_local_assistant, body)
        return AssistantResponse(reply=reply, model=model, usage=usage)
    except RuntimeError as exc:
        log.error(f"Assistant runtime failure: {exc}")
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.error("Assistant request failed", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Assistant request failed: {exc}") from exc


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
