import os
import json
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from planner.prompts import SYSTEM_PROMPT
from planner.agent_loop import run_agent_step
from planner.logger import get_logger

load_dotenv()

log = get_logger(__name__)


def mcp_tools_to_openai(mcp_tools):
    return [
        {
            "type": "function",
            "function": {
                "name":        t.name,
                "description": t.description,
                "parameters":  t.inputSchema,
            }
        }
        for t in mcp_tools
    ]


class PlannerAgent:

    def __init__(self, server_script: str, preferences_json: dict | None = None):

        self.server_script    = server_script
        self.preferences_json = preferences_json

        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]

        if preferences_json:
            self.history.append({
                "role":    "system",
                "content": f"User preferences (DO NOT modify): {json.dumps(preferences_json)}"
            })
            log.preferences_loaded(preferences_json)

    # ── helpers ───────────────────────────────────────────────────────────────

    def _server_params(self) -> StdioServerParameters:
        # BUG FIX #5: server script path comes from config, not hardcoded
        return StdioServerParameters(
            command="python",
            args=[self.server_script],
            env={
                "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY", ""),
                # Suppress console logging inside the MCP subprocess so its
                # stdout stays clean for JSONRPC — logs still go to the file.
                "LOG_MCP_SERVER": "true",
            }
        )

    # ── interactive CLI mode ──────────────────────────────────────────────────

    async def start(self):

        log.session_start(self.server_script)

        async with stdio_client(self._server_params()) as (read, write):
            async with ClientSession(read, write) as session:

                await session.initialize()

                tools_result = await session.list_tools()
                tools        = mcp_tools_to_openai(tools_result.tools)

                log.info(f"Available tools: {[t.name for t in tools_result.tools]}")
                print("\n🇸🇦 Saudi Arabia Trip Planner Ready")
                print("Available tools:", [t.name for t in tools_result.tools])
                print()

                while True:

                    user_input = input("You: ").strip()

                    if user_input.lower() in ["quit", "exit"]:
                        print("Safe travels 👋")
                        log.session_end()
                        break

                    log.info(f"User input: {user_input}")
                    self.history.append({"role": "user", "content": user_input})

                    answer = await run_agent_step(self.history, tools, session)

                    if answer:
                        print(f"\n🤖 Planner: {answer}\n")
                    else:
                        # BUG FIX #1: handle None from exhausted loop
                        log.error("Agent returned no answer — loop may have been exhausted.")
                        print("\n⚠️  The planner could not generate an answer. Please try again.\n")

    # ── single-shot API mode ──────────────────────────────────────────────────

    async def run_once(self, user_input: str) -> str | None:
        """Run one single interaction (used for API / external calls)."""

        # BUG FIX #4: reset history to prevent unbounded accumulation across calls
        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]
        if self.preferences_json:
            self.history.append({
                "role":    "system",
                "content": f"User preferences (DO NOT modify): {json.dumps(self.preferences_json)}"
            })

        log.session_start(self.server_script)

        async with stdio_client(self._server_params()) as (read, write):
            async with ClientSession(read, write) as session:

                await session.initialize()

                tools_result = await session.list_tools()
                tools        = mcp_tools_to_openai(tools_result.tools)

                log.info(f"run_once: user_input={user_input!r}")
                self.history.append({"role": "user", "content": user_input})

                answer = await run_agent_step(self.history, tools, session)

                log.session_end()
                return answer