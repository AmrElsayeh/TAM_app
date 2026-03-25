"""
logger.py — Centralized structured logger for the Saudi Arabia Trip Planner.

Usage:
    from logger import get_logger
    log = get_logger(__name__)
    log.info("Something happened")
    log.tool_call("plan_trip", {"preferences_json": "..."})
    log.tool_result("plan_trip", result_text)
    log.llm_request(model, messages)
    log.llm_response(model, content, tool_calls, finish_reason)
    log.agent_step(step_num, role, content)

Environment variables:
    LOG_DIR          Directory for log files         (default: "logs")
    LOG_LEVEL        Minimum level to emit           (default: "DEBUG")
    LOG_TO_CONSOLE   "true"/"false" console output   (default: "true")
"""

import json
import logging
import os
import sys
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import Any


# ── Configuration ─────────────────────────────────────────────────────────────

LOG_DIR        = os.environ.get("LOG_DIR", "logs")
LOG_LEVEL      = os.environ.get("LOG_LEVEL", "DEBUG").upper()
LOG_TO_CONSOLE = os.environ.get("LOG_TO_CONSOLE", "true").lower() == "true"

# Set LOG_MCP_SERVER=true in the environment of the MCP subprocess to suppress
# console output entirely — the server's stdout must stay clean for JSONRPC.
# The planner_agent.py already passes env vars via StdioServerParameters;
# add "LOG_MCP_SERVER": "true" there to activate this.
_IS_MCP_SERVER = os.environ.get("LOG_MCP_SERVER", "false").lower() == "true"
MAX_BYTES      = 5 * 1024 * 1024   # 5 MB per file before rotation
BACKUP_COUNT   = 5                 # keep last 5 rotated files
TRUNCATE_AT    = 500               # max chars shown for large payloads


# ── ANSI colours for console ──────────────────────────────────────────────────

COLOURS = {
    "DEBUG":    "\033[36m",   # cyan
    "INFO":     "\033[32m",   # green
    "WARNING":  "\033[33m",   # yellow
    "ERROR":    "\033[31m",   # red
    "CRITICAL": "\033[35m",   # magenta
    "TOOL":     "\033[34m",   # blue
    "LLM":      "\033[95m",   # light magenta
    "AGENT":    "\033[96m",   # light cyan
    "RESET":    "\033[0m",
}


# ── Custom log levels ─────────────────────────────────────────────────────────

TOOL_LEVEL  = 25   # sits between INFO(20) and WARNING(30)
LLM_LEVEL   = 26
AGENT_LEVEL = 27

logging.addLevelName(TOOL_LEVEL,  "TOOL")
logging.addLevelName(LLM_LEVEL,   "LLM")
logging.addLevelName(AGENT_LEVEL, "AGENT")


# ── Formatters ────────────────────────────────────────────────────────────────

class ColourFormatter(logging.Formatter):
    """Console formatter with ANSI colour coding by level."""

    def format(self, record: logging.LogRecord) -> str:
        colour = COLOURS.get(record.levelname, "")
        reset  = COLOURS["RESET"]
        record.levelname = f"{colour}{record.levelname:<8}{reset}"
        record.name      = f"\033[90m{record.name}{reset}"
        return super().format(record)

    def formatException(self, ei) -> str:
        return "".join(traceback.format_exception(*ei)).strip()


class JsonFormatter(logging.Formatter):
    """File formatter — one JSON object per line for easy log parsing / grep."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts":      datetime.utcfromtimestamp(record.created).isoformat() + "Z",
            "level":   record.levelname,
            "logger":  record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        # Attach any domain-specific extra fields
        for key in ("tool_name", "tool_args", "tool_result",
                    "model", "step", "role", "token_count"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        return json.dumps(payload, ensure_ascii=False)


# ── PlannerLogger ─────────────────────────────────────────────────────────────

class PlannerLogger(logging.Logger):
    """
    Subclass of logging.Logger with domain-specific convenience methods:

        log.tool_call(name, args)           MCP tool invocation
        log.tool_result(name, result)       MCP tool response
        log.tool_error(name, error)         MCP tool failure
        log.llm_request(model, messages)    Outbound OpenAI call
        log.llm_response(model, content)    Inbound OpenAI response
        log.agent_step(step, role, content) One agent-loop iteration
        log.preferences_loaded(prefs)       Preferences injection
        log.session_start(server)           MCP session opened
        log.session_end()                   MCP session closed
        log.loop_exhausted(max_steps)       Step limit hit without answer
    """

    # ── internal helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _truncate(value: Any, limit: int = TRUNCATE_AT) -> str:
        text = (
            json.dumps(value, ensure_ascii=False)
            if not isinstance(value, str)
            else value
        )
        if len(text) > limit:
            return text[:limit] + f"  … [{len(text) - limit} chars truncated]"
        return text

    # ── custom level emitters ─────────────────────────────────────────────────

    def tool(self, message: str, *args, **kwargs) -> None:
        if self.isEnabledFor(TOOL_LEVEL):
            self._log(TOOL_LEVEL, message, args, **kwargs)

    def llm(self, message: str, *args, **kwargs) -> None:
        if self.isEnabledFor(LLM_LEVEL):
            self._log(LLM_LEVEL, message, args, **kwargs)

    def agent(self, message: str, *args, **kwargs) -> None:
        if self.isEnabledFor(AGENT_LEVEL):
            self._log(AGENT_LEVEL, message, args, **kwargs)

    # ── domain helpers ────────────────────────────────────────────────────────

    def tool_call(self, tool_name: str, args: dict) -> None:
        """Log an outgoing MCP tool call."""
        self.tool(
            f"→ TOOL CALL  [{tool_name}]  args={self._truncate(args)}",
            extra={"tool_name": tool_name, "tool_args": self._truncate(args)},
        )

    def tool_result(self, tool_name: str, result: str) -> None:
        """Log an incoming MCP tool result."""
        self.tool(
            f"← TOOL RESULT  [{tool_name}]  result={self._truncate(result)}",
            extra={"tool_name": tool_name, "tool_result": self._truncate(result)},
        )

    def tool_error(self, tool_name: str, error: "Exception | str") -> None:
        """Log a tool execution failure."""
        self.error(
            f"✗ TOOL ERROR  [{tool_name}]  {error}",
            extra={"tool_name": tool_name},
        )

    def llm_request(
        self,
        model: str,
        messages: list,
        tools: "list | None" = None,
    ) -> None:
        """Log an outbound LLM request (payloads are truncated)."""
        n_tools  = len(tools) if tools else 0
        last_msg = self._truncate(messages[-1]) if messages else "—"
        self.llm(
            f"→ LLM REQUEST  model={model}  "
            f"messages={len(messages)}  tools={n_tools}  "
            f"last_msg={last_msg}",
            extra={"model": model},
        )

    def llm_response(
        self,
        model: str,
        content: "str | None",
        tool_calls: "list | None" = None,
        finish_reason: str = "",
    ) -> None:
        """Log an inbound LLM response."""
        n_calls = len(tool_calls) if tool_calls else 0
        summary = (
            self._truncate(content or "")
            if not tool_calls
            else f"{n_calls} tool call(s) requested"
        )
        self.llm(
            f"← LLM RESPONSE  model={model}  finish={finish_reason}  "
            f"tool_calls={n_calls}  content={summary}",
            extra={"model": model},
        )

    def agent_step(self, step: int, role: str, content: str) -> None:
        """Log one history entry / agent-loop iteration."""
        self.agent(
            f"[step {step:02d}]  role={role}  content={self._truncate(content)}",
            extra={"step": step, "role": role},
        )

    def preferences_loaded(self, preferences: dict) -> None:
        """Log that user preferences have been injected into history."""
        self.info(
            f"Preferences loaded: {json.dumps(preferences, ensure_ascii=False)}"
        )

    def session_start(self, server_script: str) -> None:
        """Log that an MCP stdio session is being opened."""
        self.info(f"MCP session starting  server={server_script}")

    def session_end(self) -> None:
        """Log that an MCP stdio session has closed."""
        self.info("MCP session ended")

    def loop_exhausted(self, max_steps: int) -> None:
        """
        Warn when the agent loop exhausts its step limit without producing a
        final text response — the caller will receive None.
        """
        self.warning(
            f"Agent loop exhausted after {max_steps} steps without a final "
            f"text response. Returning None — handle this in the caller."
        )


# ── Factory / initialisation ──────────────────────────────────────────────────

logging.setLoggerClass(PlannerLogger)


def _ensure_log_dir() -> None:
    os.makedirs(LOG_DIR, exist_ok=True)


def _build_root_logger() -> PlannerLogger:
    """Configure the root 'planner' logger exactly once."""
    _ensure_log_dir()

    logger: PlannerLogger = logging.getLogger("planner")  # type: ignore[assignment]
    logger.setLevel(getattr(logging, LOG_LEVEL, logging.DEBUG))

    if logger.handlers:       # guard against double-initialisation
        return logger

    # JSON rotating file — all levels
    file_handler = RotatingFileHandler(
        os.path.join(LOG_DIR, "planner.log"),
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(JsonFormatter())
    file_handler.setLevel(logging.DEBUG)
    logger.addHandler(file_handler)

    # JSON rotating file — errors only
    error_handler = RotatingFileHandler(
        os.path.join(LOG_DIR, "planner_errors.log"),
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    error_handler.setFormatter(JsonFormatter())
    error_handler.setLevel(logging.ERROR)
    logger.addHandler(error_handler)

    # Coloured console — writes to STDERR so MCP stdout pipe stays clean.
    if LOG_TO_CONSOLE and not _IS_MCP_SERVER:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(
            ColourFormatter(
                fmt="%(asctime)s  %(levelname)s  %(name)s  —  %(message)s",
                datefmt="%H:%M:%S",
            )
        )
        console_handler.setLevel(getattr(logging, LOG_LEVEL, logging.DEBUG))
        logger.addHandler(console_handler)

    logger.propagate = False
    return logger


_build_root_logger()   # run once on import


def get_logger(name: str) -> PlannerLogger:
    """
    Return a child PlannerLogger that inherits all handlers from the root
    'planner' logger.

    Args:
        name: Typically ``__name__`` of the calling module.

    Returns:
        A configured PlannerLogger instance.
    """
    if not name.startswith("planner"):
        name = f"planner.{name}"
    return logging.getLogger(name)  # type: ignore[return-value]