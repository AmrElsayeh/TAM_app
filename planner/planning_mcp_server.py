"""
Saudi Arabia Trip Planning — MCP Server
Exposes 7 tools:
  1. plan_trip              — generate full day-by-day itinerary
  2. book_trip              — delegate to BookingAgent
  3. check_visa_status      — delegate to VisaAgent
  4. apply_heritage_permit  — delegate to VisaAgent
  5. scan_receipt           — delegate to VatAgent
  6. submit_vat_claim       — delegate to VatAgent
  7. check_claim_status     — delegate to VatAgent
"""

import json
import os
import sys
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
        # ── Visa tools ────────────────────────────────────────────────────────
        Tool(
            name="check_visa_status",
            description="Check the current Saudi e-Visa application status for a tourist.",
            inputSchema={
                "type": "object",
                "properties": {
                    "user_id":         {"type": "string", "description": "Platform user identifier."},
                    "passport_number": {"type": "string", "description": "Tourist passport number."},
                },
                "required": ["user_id", "passport_number"],
            },
        ),
        Tool(
            name="apply_heritage_permit",
            description=(
                "Submit an access permit application for a Saudi heritage site "
                "such as AlUla, Hegra, or Diriyah."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "user_id":    {"type": "string", "description": "Platform user identifier."},
                    "site_name":  {"type": "string", "description": "Name of the heritage site."},
                    "visit_date": {"type": "string", "description": "Visit date in YYYY-MM-DD format."},
                },
                "required": ["user_id", "site_name", "visit_date"],
            },
        ),
        # ── VAT tools ──────────────────────────────────────────────────────────
        Tool(
            name="scan_receipt",
            description=(
                "Extract VAT and merchant information from a scanned receipt image. "
                "Always call this before submit_vat_claim."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "receipt_image_base64": {"type": "string", "description": "Base64-encoded receipt image."},
                },
                "required": ["receipt_image_base64"],
            },
        ),
        Tool(
            name="submit_vat_claim",
            description=(
                "Submit a VAT refund claim to the Saudi Tax Authority. "
                "Requires receipt_data from scan_receipt."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "user_id":      {"type": "string", "description": "Platform user identifier."},
                    "receipt_data": {"type": "string", "description": "JSON string from scan_receipt."},
                },
                "required": ["user_id", "receipt_data"],
            },
        ),
        Tool(
            name="check_claim_status",
            description="Check the status of a submitted VAT refund claim.",
            inputSchema={
                "type": "object",
                "properties": {
                    "claim_id": {"type": "string", "description": "Claim reference ID from submit_vat_claim."},
                },
                "required": ["claim_id"],
            },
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

    # ── 3 & 4. Visa tools ────────────────────────────────────────────────────────
    elif name in ("check_visa_status", "apply_heritage_permit"):
        log.tool_call(name, arguments)
        try:
            from visa.visa_agent import VisaAgent  # noqa: PLC0415
            agent = VisaAgent()
            if name == "check_visa_status":
                message = (
                    f"Check visa status for user_id={arguments['user_id']} "
                    f"with passport number {arguments['passport_number']}."
                )
            else:
                message = (
                    f"Apply for a heritage permit for user_id={arguments['user_id']} "
                    f"to visit {arguments['site_name']} on {arguments['visit_date']}."
                )
            result = await agent.run_once(message)
            log.tool_result(name, result)
            return [TextContent(type="text", text=result)]
        except ImportError as exc:
            msg = f"VisaAgent module not found: {exc}"
            log.error(msg)
            return [TextContent(type="text", text=json.dumps({"error": msg}))]
        except Exception as exc:
            log.tool_error(name, exc)
            return [TextContent(type="text", text=json.dumps({"error": str(exc)}))]

    # ── 5, 6 & 7. VAT tools ───────────────────────────────────────────────────
    elif name in ("scan_receipt", "submit_vat_claim", "check_claim_status"):
        log.tool_call(name, arguments)
        try:
            from vat.vat_agent import VatAgent  # noqa: PLC0415
            agent = VatAgent()
            if name == "scan_receipt":
                message = (
                    f"Scan this receipt and extract VAT info. "
                    f"receipt_image_base64={arguments['receipt_image_base64']}"
                )
            elif name == "submit_vat_claim":
                message = (
                    f"Submit a VAT refund claim for user_id={arguments['user_id']}. "
                    f"Receipt data: {arguments['receipt_data']}"
                )
            else:
                message = f"Check the status of VAT claim {arguments['claim_id']}."
            result = await agent.run_once(message)
            log.tool_result(name, result)
            return [TextContent(type="text", text=result)]
        except ImportError as exc:
            msg = f"VatAgent module not found: {exc}"
            log.error(msg)
            return [TextContent(type="text", text=json.dumps({"error": msg}))]
        except Exception as exc:
            log.tool_error(name, exc)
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