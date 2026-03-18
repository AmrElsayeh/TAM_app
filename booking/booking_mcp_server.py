import os
import sys

# ── add project root to sys.path so the shared logger resolves
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from planner.logger import get_logger  # noqa: E402
from mcp.server.fastmcp import FastMCP

log = get_logger(__name__)
mcp = FastMCP("Booking Server")


@mcp.tool()
def book_hotel(city: str, check_in: str, check_out: str, guests: int = 1, hotel_name: str = "") -> str:
    msg = f"Hotel booked in {city} from {check_in} to {check_out} for {guests} guests."
    log.tool_result("book_hotel", msg)
    return msg


@mcp.tool()
def book_restaurant(restaurant_name: str, date: str, time: str, guests: int = 2, city: str = "") -> str:
    msg = f"Table reserved at {restaurant_name} on {date} at {time} for {guests} guests."
    log.tool_result("book_restaurant", msg)
    return msg


@mcp.tool()
def book_activity(activity_name: str, date: str, participants: int = 1, city: str = "") -> str:
    msg = f"Activity '{activity_name}' booked for {participants} participants on {date}."
    log.tool_result("book_activity", msg)
    return msg


if __name__ == "__main__":
    log.info("Booking MCP server starting")
    mcp.run()