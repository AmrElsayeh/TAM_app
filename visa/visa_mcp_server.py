"""
visa/visa_mcp_server.py
MCP server that exposes visa & heritage-permit tools.

Tools:
  - check_visa_status
  - apply_heritage_permit
"""

import json
import os
import sys
import asyncio

# Ensure the project root is on sys.path so sibling packages resolve.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent
from dotenv import load_dotenv
from config.logger import get_logger
from visa.visa_tools import check_visa_status, apply_heritage_permit

load_dotenv()

log = get_logger(__name__)
app = Server("visa-mcp-server")


# ═══════════════════════════════════════════════════════════════════
#  TOOL DEFINITIONS
# ═══════════════════════════════════════════════════════════════════

@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="check_visa_status",
            description=(
                "Check the current Saudi e-Visa application status for a tourist. "
                "Returns visa status, type, reference number, and expiry date."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "user_id": {
                        "type":        "string",
                        "description": "The platform user identifier.",
                    },
                    "passport_number": {
                        "type":        "string",
                        "description": "Tourist passport number.",
                    },
                },
                "required": ["user_id", "passport_number"],
            },
        ),
        Tool(
            name="apply_heritage_permit",
            description=(
                "Submit an access permit application for a Saudi heritage site "
                "such as AlUla, Hegra, or Diriyah. Returns a permit ID and status."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "user_id": {
                        "type":        "string",
                        "description": "The platform user identifier.",
                    },
                    "site_name": {
                        "type":        "string",
                        "description": "Name of the heritage site.",
                    },
                    "visit_date": {
                        "type":        "string",
                        "description": "Requested visit date in YYYY-MM-DD format.",
                    },
                },
                "required": ["user_id", "site_name", "visit_date"],
            },
        ),
    ]


# ═══════════════════════════════════════════════════════════════════
#  TOOL IMPLEMENTATIONS
# ═══════════════════════════════════════════════════════════════════

@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:

    if name == "check_visa_status":
        log.tool_call("check_visa_status", arguments)
        result = check_visa_status(
            user_id=arguments["user_id"],
            passport_number=arguments["passport_number"],
        )
        result_text = json.dumps(result)
        log.tool_result("check_visa_status", result_text)
        return [TextContent(type="text", text=result_text)]

    elif name == "apply_heritage_permit":
        log.tool_call("apply_heritage_permit", arguments)
        result = apply_heritage_permit(
            user_id=arguments["user_id"],
            site_name=arguments["site_name"],
            visit_date=arguments["visit_date"],
        )
        result_text = json.dumps(result)
        log.tool_result("apply_heritage_permit", result_text)
        return [TextContent(type="text", text=result_text)]

    else:
        log.warning(f"Unknown tool requested: {name}")
        return [TextContent(type="text", text=json.dumps({"error": f"Unknown tool: {name}"}))  ]


# ═══════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════════

async def main():
    log.info("Visa MCP server starting")
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
