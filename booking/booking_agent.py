import asyncio
import json
import os
import sys
from openai import OpenAI, RateLimitError
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# ── add the project root to sys.path so shared modules (logger, etc.) resolve
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from planner.logger import get_logger  # noqa: E402

load_dotenv()

log = get_logger(__name__)

# BUG FIX #1: resolve the server script path relative to THIS file so it works
# regardless of the working directory the process is started from.
SERVER_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "booking_mcp_server.py")

SYSTEM_PROMPT = """
You are a Saudi Arabia booking assistant.

Help users book hotels, restaurants, or activities.

Available tools:
- book_hotel
- book_restaurant
- book_activity

Always call a tool when the user wants to make a booking.
"""

client = OpenAI()


def _mcp_tools_to_openai(mcp_tools) -> list:
    """Convert MCP tool descriptors to the OpenAI function-calling format."""
    return [
        {
            "type": "function",
            "function": {
                "name":        t.name,
                "description": t.description,
                "parameters":  t.inputSchema,
            },
        }
        for t in mcp_tools
    ]


# ── Interactive CLI mode ───────────────────────────────────────────────────────

async def run_agent():

    # BUG FIX #2 (stdout/MCP conflict): the server's stdout must stay clean for
    # JSONRPC — pass LOG_MCP_SERVER=true so the logger suppresses console output
    # inside the subprocess.
    server_params = StdioServerParameters(
        command="python",
        args=[SERVER_SCRIPT],
        env={
            "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY", ""),
            "LOG_MCP_SERVER": "true",
        },
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:

            await session.initialize()

            tools_result = await session.list_tools()

            # BUG FIX #3: the original code passed the raw MCP tools object
            # directly to OpenAI — OpenAI expects the converted list format.
            tools = _mcp_tools_to_openai(tools_result.tools)

            log.info(f"Booking agent ready. Tools: {[t.name for t in tools_result.tools]}")

            messages = [{"role": "system", "content": SYSTEM_PROMPT}]

            while True:

                user_input = input("\nUser: ")

                if user_input.lower() in ["exit", "quit"]:
                    log.info("User exited booking agent")
                    break

                messages.append({"role": "user", "content": user_input})
                log.info(f"User input: {user_input}")

                try:
                    log.llm_request("gpt-4o-mini", messages, tools)
                    response = client.chat.completions.create(
                        model="gpt-4o-mini",
                        messages=messages,
                        tools=tools,
                        tool_choice="auto",
                    )
                except RateLimitError:
                    log.warning("OpenAI rate limit hit")
                    print("⚠️ OpenAI quota exceeded. Please check your API billing.")
                    continue

                message = response.choices[0].message
                log.llm_response(
                    "gpt-4o-mini",
                    message.content,
                    message.tool_calls,
                    finish_reason=response.choices[0].finish_reason,
                )

                if message.tool_calls:

                    # BUG FIX #4: the assistant turn must be appended ONCE
                    # before the tool results, not inside the per-tool loop
                    # (the original appended it once per tool call, corrupting
                    # the history for multi-tool responses).
                    messages.append({
                        "role":       "assistant",
                        "content":    message.content or "",
                        "tool_calls": [
                            {
                                "id":       tc.id,
                                "type":     "function",
                                "function": {
                                    "name":      tc.function.name,
                                    "arguments": tc.function.arguments,
                                },
                            }
                            for tc in message.tool_calls
                        ],
                    })

                    for tool_call in message.tool_calls:

                        tool_name = tool_call.function.name
                        args      = json.loads(tool_call.function.arguments)

                        log.tool_call(tool_name, args)

                        try:
                            result      = await session.call_tool(tool_name, args)
                            result_text = result.content[0].text if result.content else "{}"
                            log.tool_result(tool_name, result_text)
                        except Exception as exc:
                            log.tool_error(tool_name, exc)
                            result_text = json.dumps({"error": str(exc)})

                        # BUG FIX #5: the original tool result message used
                        # "tool_name" instead of the required "tool_call_id"
                        # field — OpenAI rejects messages without tool_call_id.
                        messages.append({
                            "role":         "tool",
                            "tool_call_id": tool_call.id,
                            "content":      result_text,
                        })

                    # BUG FIX #6: follow-up call was inside the per-tool loop,
                    # so it fired once per tool instead of once after ALL tools
                    # had been resolved.
                    log.llm_request("gpt-4o-mini", messages)
                    follow_up   = client.chat.completions.create(
                        model="gpt-4o-mini",
                        messages=messages,
                    )
                    final_msg = follow_up.choices[0].message.content
                    log.llm_response("gpt-4o-mini", final_msg)

                    print("\nAssistant:", final_msg)
                    messages.append({"role": "assistant", "content": final_msg})

                else:
                    print("\nAssistant:", message.content)
                    messages.append({"role": "assistant", "content": message.content})


# ── Single-shot mode (called from planning_mcp_server book_trip tool) ─────────

class BookingAgent:
    """
    Wrapper used by planning_mcp_server.py to trigger booking programmatically.

    Usage:
        agent = BookingAgent()
        result = await agent.run_once(plan_json_str)
    """

    def __init__(self):
        self.server_script = SERVER_SCRIPT

    async def run_once(self, plan_json: str) -> str:
        """
        Given a plan JSON string, instruct the booking agent to book everything
        in it and return a confirmation summary string.
        """
        log.info("BookingAgent.run_once called")

        server_params = StdioServerParameters(
            command="python",
            args=[self.server_script],
            env={
                "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY", ""),
                "LOG_MCP_SERVER": "true",
            },
        )

        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:

                await session.initialize()

                tools_result = await session.list_tools()
                tools        = _mcp_tools_to_openai(tools_result.tools)

                messages = [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role":    "user",
                        "content": (
                            "Please book everything in this trip plan. "
                            "Call the appropriate tools for hotels, restaurants, "
                            f"and activities.\n\nPlan:\n{plan_json}"
                        ),
                    },
                ]

                # Run up to 5 tool-call rounds then return the final summary
                for step in range(1, 6):

                    log.llm_request("gpt-4o-mini", messages, tools)

                    try:
                        response = client.chat.completions.create(
                            model="gpt-4o-mini",
                            messages=messages,
                            tools=tools,
                            tool_choice="auto",
                        )
                    except RateLimitError:
                        log.warning("OpenAI rate limit hit inside BookingAgent.run_once")
                        return json.dumps({"error": "OpenAI quota exceeded."})

                    message    = response.choices[0].message
                    tool_calls = message.tool_calls or []

                    log.llm_response(
                        "gpt-4o-mini",
                        message.content,
                        tool_calls,
                        finish_reason=response.choices[0].finish_reason,
                    )

                    if not tool_calls:
                        log.info(f"BookingAgent finished at step {step}")
                        return message.content or ""

                    messages.append({
                        "role":       "assistant",
                        "content":    message.content or "",
                        "tool_calls": [
                            {
                                "id":       tc.id,
                                "type":     "function",
                                "function": {
                                    "name":      tc.function.name,
                                    "arguments": tc.function.arguments,
                                },
                            }
                            for tc in tool_calls
                        ],
                    })

                    for tc in tool_calls:
                        tool_name = tc.function.name
                        args      = json.loads(tc.function.arguments)
                        log.tool_call(tool_name, args)
                        try:
                            result      = await session.call_tool(tool_name, args)
                            result_text = result.content[0].text if result.content else "{}"
                            log.tool_result(tool_name, result_text)
                        except Exception as exc:
                            log.tool_error(tool_name, exc)
                            result_text = json.dumps({"error": str(exc)})

                        messages.append({
                            "role":         "tool",
                            "tool_call_id": tc.id,
                            "content":      result_text,
                        })

                log.loop_exhausted(5)
                return json.dumps({"error": "Booking agent loop exhausted without a final answer."})


if __name__ == "__main__":
    asyncio.run(run_agent())