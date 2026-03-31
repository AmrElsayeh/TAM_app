"""
vat/vat_mcp_server.py
MCP server that exposes VAT-refund tools.

Tools:
  - scan_receipt
  - submit_vat_claim
  - check_claim_status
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
from vat.vat_tools import scan_receipt, submit_vat_claim, check_claim_status

load_dotenv()

log = get_logger(__name__)
app = Server("vat-mcp-server")


# ═══════════════════════════════════════════════════════════════════
#  TOOL DEFINITIONS
# ═══════════════════════════════════════════════════════════════════

@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="scan_receipt",
            description=(
                "Extract VAT and merchant information from a scanned receipt image. "
                "Returns merchant name, total amount, VAT amount, VAT number, and date."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "receipt_image_base64": {
                        "type":        "string",
                        "description": "Base64-encoded receipt image.",
                    },
                },
                "required": ["receipt_image_base64"],
            },
        ),
        Tool(
            name="submit_vat_claim",
            description=(
                "Submit a VAT refund claim to the Saudi Tax Authority for a scanned receipt. "
                "Always call scan_receipt first. Returns a claim ID and estimated refund timeline."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "user_id": {
                        "type":        "string",
                        "description": "The platform user identifier.",
                    },
                    "receipt_data": {
                        "type":        "string",
                        "description": "JSON string of receipt data returned by scan_receipt.",
                    },
                },
                "required": ["user_id", "receipt_data"],
            },
        ),
        Tool(
            name="check_claim_status",
            description=(
                "Check the current status of a submitted VAT refund claim. "
                "Returns claim status and whether the wallet has been credited."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "claim_id": {
                        "type":        "string",
                        "description": "Claim reference ID from submit_vat_claim.",
                    },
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

    if name == "scan_receipt":
        log.tool_call("scan_receipt", {"receipt_image_base64": "<<base64>>"})
        result = scan_receipt(arguments["receipt_image_base64"])
        result_text = json.dumps(result)
        log.tool_result("scan_receipt", result_text)
        return [TextContent(type="text", text=result_text)]

    elif name == "submit_vat_claim":
        log.tool_call("submit_vat_claim", arguments)
        # receipt_data arrives as a JSON string from the LLM — parse it
        receipt_data = arguments["receipt_data"]
        if isinstance(receipt_data, str):
            try:
                receipt_data = json.loads(receipt_data)
            except json.JSONDecodeError as exc:
                log.error(f"submit_vat_claim: invalid receipt_data JSON — {exc}")
                return [TextContent(type="text", text=json.dumps(
                    {"error": f"receipt_data is not valid JSON: {exc}"}))]

        result = submit_vat_claim(
            user_id=arguments["user_id"],
            receipt_data=receipt_data,
        )
        result_text = json.dumps(result)
        log.tool_result("submit_vat_claim", result_text)
        return [TextContent(type="text", text=result_text)]

    elif name == "check_claim_status":
        log.tool_call("check_claim_status", arguments)
        result = check_claim_status(arguments["claim_id"])
        result_text = json.dumps(result)
        log.tool_result("check_claim_status", result_text)
        return [TextContent(type="text", text=result_text)]

    else:
        log.warning(f"Unknown tool requested: {name}")
        return [TextContent(type="text", text=json.dumps({"error": f"Unknown tool: {name}"}))]


# ═══════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════════

async def main():
    log.info("VAT MCP server starting")
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
