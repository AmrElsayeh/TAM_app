"""
visa/visa_agent.py

Visa & Heritage Permits agent — rewritten to match the project's
OpenAI + MCP stdio pattern (same as booking_agent.py).

LangChain / LangGraph have been removed — no new dependencies needed.
"""

import asyncio
import json
import os
import sys
from openai import OpenAI, RateLimitError
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Ensure the project root is importable from within the visa/ subdirectory.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from config.logger import get_logger  # noqa: E402

load_dotenv()

log = get_logger(__name__)

SERVER_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "visa_mcp_server.py")

SYSTEM_PROMPT = """
You are the Visa & Permits Agent for the Saudi Tourism Application.

Your responsibilities:
- Check tourist e-Visa application status
- Submit heritage site access permit applications (AlUla, Hegra, Diriyah, etc.)
- Track permit approval state

Rules:
- Always confirm user identity before checking visa status
- For permit applications, always confirm site name and date before submitting
- Be concise and clear — the user is a tourist, not a bureaucrat
- If a visa is pending, reassure the user and give an estimated timeline
- If a visa is rejected, empathise and direct the user to the embassy
"""

client = OpenAI()


def _mcp_tools_to_openai(mcp_tools) -> list:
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


def _subprocess_env() -> dict:
    """Standard env block for all MCP subprocesses in this project."""
    return {
        "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY", ""),
        "LOG_MCP_SERVER": "true",   # keep subprocess stdout clean for JSONRPC
        "PYTHONPATH":     os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    }


# ── Interactive CLI mode ───────────────────────────────────────────────────────

async def run_agent():
    server_params = StdioServerParameters(
        command="python",
        args=[SERVER_SCRIPT],
        env=_subprocess_env(),
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:

            await session.initialize()

            tools_result = await session.list_tools()
            tools = _mcp_tools_to_openai(tools_result.tools)

            log.info(f"Visa agent ready. Tools: {[t.name for t in tools_result.tools]}")

            messages = [{"role": "system", "content": SYSTEM_PROMPT}]

            while True:

                user_input = input("\nUser: ")
                if user_input.lower() in ["exit", "quit"]:
                    log.info("User exited visa agent")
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

                        messages.append({
                            "role":         "tool",
                            "tool_call_id": tool_call.id,
                            "content":      result_text,
                        })

                    log.llm_request("gpt-4o-mini", messages)
                    follow_up = client.chat.completions.create(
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


# ── Single-shot class (called from api.py) ────────────────────────────────────

class VisaAgent:
    """
    Stateless single-call wrapper used by api.py.

    Usage:
        agent = VisaAgent()
        result = await agent.run_once("Check my visa status. user_id=42, passport=AB123")
    """

    def __init__(self):
        self.server_script = SERVER_SCRIPT

    async def run_once(self, user_message: str) -> str:
        log.info(f"VisaAgent.run_once: {user_message!r}")

        server_params = StdioServerParameters(
            command="python",
            args=[self.server_script],
            env=_subprocess_env(),
        )

        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:

                await session.initialize()

                tools_result = await session.list_tools()
                tools = _mcp_tools_to_openai(tools_result.tools)

                messages = [
                    {"role": "system",  "content": SYSTEM_PROMPT},
                    {"role": "user",    "content": user_message},
                ]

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
                        log.warning("Rate limit hit inside VisaAgent.run_once")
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
                        log.info(f"VisaAgent finished at step {step}")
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
                return json.dumps({"error": "Visa agent loop exhausted without a final answer."})


if __name__ == "__main__":
    asyncio.run(run_agent())
