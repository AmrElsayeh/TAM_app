"""
Saudi Arabia Trip Planning — MCP Server
Exposes 2 tools:
  1. plan_trip  — generate full day-by-day itinerary
  2. book_trip  — delegate to BookingAgent
"""

import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

import json
import os
import asyncio

# Ensure the project root (parent of planner/) is on sys.path so that
# sibling packages like "booking" can be imported regardless of CWD.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent
from openai import OpenAI
from dotenv import load_dotenv
from config.logger import get_logger

load_dotenv()

log = get_logger(__name__)

app = Server("saudi-trip-planner")

# BUG FIX #3 & #6: declare GLOBAL_PREFERENCES at module level so it is
# always defined; it can be overridden at runtime if needed.
GLOBAL_PREFERENCES: dict | None = None

_openai_client: OpenAI | None = None


def get_openai() -> OpenAI:
    global _openai_client
    if _openai_client is None:
        _openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    return _openai_client


# ═══════════════════════════════════════════════════════════════════
#  TOOL DEFINITIONS
# ═══════════════════════════════════════════════════════════════════

@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="plan_trip",
            description=(
                "Generates an itinerary using the provided preferences JSON. "
                "Returns a detailed plan with activities, restaurants, accommodation, "
                "and a budget breakdown."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "preferences_json": {
                        "type":        "string",
                        "description": "JSON string containing user travel preferences."
                    }
                },
                "required": ["preferences_json"]
            }
        ),
        Tool(
            name="book_trip",
            description="Books flights, hotels, and activities based on a finalized plan.",
            inputSchema={
                "type": "object",
                "properties": {
                    "plan_json": {"type": "string"}
                },
                "required": ["plan_json"]
            }
        ),
    ]


# ═══════════════════════════════════════════════════════════════════
#  TOOL IMPLEMENTATIONS
# ═══════════════════════════════════════════════════════════════════

@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:

    # ── 1. plan_trip ─────────────────────────────────────────────────────────
    if name == "plan_trip":

        # Use GLOBAL_PREFERENCES if set, otherwise fall back to what the LLM passed
        if GLOBAL_PREFERENCES:
            preferences_json = json.dumps(GLOBAL_PREFERENCES)
            log.info("plan_trip: using GLOBAL_PREFERENCES (overriding LLM arg)")
        else:
            preferences_json = arguments.get("preferences_json")
            log.info("plan_trip: using preferences_json from LLM argument")

        # BUG FIX #8: validate before sending to the LLM
        if not preferences_json:
            log.error("plan_trip called with no preferences_json — aborting")
            return [TextContent(type="text", text=json.dumps(
                {"error": "preferences_json is required but was not provided."}))]

        try:
            json.loads(preferences_json)   # validate it is legal JSON
        except json.JSONDecodeError as exc:
            log.error(f"plan_trip: malformed preferences_json — {exc}")
            return [TextContent(type="text", text=json.dumps(
                {"error": f"preferences_json is not valid JSON: {exc}"}))]

        log.tool_call("plan_trip", {"preferences_json": preferences_json})

        prompt = f"""
You are a Saudi Arabia expert travel planner with deep local knowledge.
Create a complete, realistic trip itinerary based on these preferences.

Preferences: {preferences_json}

Rules:
- Only include real places, hotels, and restaurants in Saudi Arabia.
- Respect Saudi customs: modest dress, prayer times (shops close ~20 min), no alcohol.
- Highlight Vision 2030 developments where relevant.
- Be specific: use actual hotel names, restaurant names, attraction names.
- Distribute cities logically across the days.

Return ONLY valid JSON, no markdown:
{{
  "summary": {{
    "destination": "Saudi Arabia",
    "cities": [],
    "duration": "X days",
    "travelers": 0,
    "accommodation_style": "",
    "total_budget_usd": 0,
    "budget_per_person_usd": 0,
    "travel_month": "",
    "best_time_note": ""
  }},
  "days": [
    {{
      "day": 1,
      "city": "",
      "theme": "",
      "morning": {{
        "activity": "",
        "location": "",
        "duration": "",
        "cost_usd": 0,
        "tip": ""
      }},
      "afternoon": {{
        "activity": "",
        "location": "",
        "duration": "",
        "cost_usd": 0,
        "tip": ""
      }},
      "evening": {{
        "activity": "",
        "restaurant_recommendation": "",
        "cuisine": "",
        "cost_usd": 0,
        "tip": ""
      }},
      "accommodation": {{
        "name": "",
        "area": "",
        "estimated_cost_per_night_usd": 0
      }}
    }}
  ],
  "budget_breakdown": {{
    "accommodation_total_usd": 0,
    "food_total_usd": 0,
    "activities_total_usd": 0,
    "transport_total_usd": 0,
    "misc_total_usd": 0,
    "grand_total_usd": 0
  }},
  "practical_info": {{
    "visa": "",
    "currency": "Saudi Riyal (SAR). 1 USD = 3.75 SAR",
    "best_transport": "",
    "dress_code": "",
    "prayer_times_note": "",
    "emergency_numbers": {{"police": "999", "ambulance": "911", "tourist_police": "920000993"}},
    "useful_apps": [],
    "packing_tips": ""
  }}
}}
"""
        client   = get_openai()
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_completion_tokens=5000,
            response_format={"type": "json_object"},
        )
        result = response.choices[0].message.content
        log.tool_result("plan_trip", result)
        return [TextContent(type="text", text=result)]

    # ── 2. book_trip ──────────────────────────────────────────────────────────
    elif name == "book_trip":
        log.tool_call("book_trip", arguments)
        try:
            # BUG FIX #7: surface import errors clearly rather than swallowing them
            from booking.booking_agent import BookingAgent   # noqa: PLC0415
            agent  = BookingAgent()
            result = await agent.run_once(arguments["plan_json"])
            log.tool_result("book_trip", result)
            return [TextContent(type="text", text=result)]
        except ImportError as exc:
            msg = f"BookingAgent module not found: {exc}"
            log.error(msg)
            return [TextContent(type="text", text=json.dumps({"error": msg}))]
        except Exception as exc:
            log.tool_error("book_trip", exc)
            return [TextContent(type="text", text=json.dumps({"error": str(exc)}))]

    # ── unknown ───────────────────────────────────────────────────────────────
    else:
        log.warning(f"Unknown tool requested: {name}")
        return [TextContent(type="text", text=json.dumps({"error": f"Unknown tool: {name}"}))]


# ═══════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════════

async def main():
    log.info("MCP server starting")
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())