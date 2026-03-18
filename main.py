import asyncio
import os
from planner.planner_agent import PlannerAgent

# BUG FIX #5: resolve the server script relative to this file so it works on
# any machine / OS, not just the original Windows dev box.
_HERE        = os.path.dirname(os.path.abspath(__file__))
SERVER_SCRIPT = os.path.join(_HERE, "planner", "planning_mcp_server.py")


async def main():
    preferences = {
        "cities":        ["Riyadh"],
        "duration_days": 5,
        "num_travelers": 2,
        "budget_usd":    4000,
        "start_date":    "2026-04-10",
    }

    planner = PlannerAgent(
        server_script=SERVER_SCRIPT,
        preferences_json=preferences,
    )
    await planner.start()


if __name__ == "__main__":
    asyncio.run(main())
