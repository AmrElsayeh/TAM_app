import json
from openai import OpenAI
from planner.logger import get_logger

log = get_logger(__name__)

MAX_STEPS = 5


async def run_agent_step(history, tools, session, model="gpt-4.1-mini"):

    client = OpenAI()

    for step in range(1, MAX_STEPS + 1):

        log.llm_request(model, history, tools)

        response = client.chat.completions.create(
            model=model,
            messages=history,
            tools=tools,
            max_completion_tokens=1500
        )

        message    = response.choices[0].message
        finish     = response.choices[0].finish_reason
        tool_calls = message.tool_calls or []

        log.llm_response(model, message.content, tool_calls, finish_reason=finish)
        log.agent_step(step, "assistant", message.content or "")

        # ── Final text reply ──────────────────────────────────────────────────
        if not tool_calls:
            history.append({
                "role":    "assistant",
                "content": message.content or ""
            })
            log.info(f"Agent produced final answer at step {step}")
            return message.content

        # ── Tool call round ───────────────────────────────────────────────────
        history.append({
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

        for tool_call in tool_calls:

            tool_name = tool_call.function.name
            tool_args = json.loads(tool_call.function.arguments)

            log.tool_call(tool_name, tool_args)

            try:
                result      = await session.call_tool(tool_name, tool_args)
                result_text = result.content[0].text if result.content else "{}"
                log.tool_result(tool_name, result_text)

            except Exception as e:
                log.tool_error(tool_name, e)
                result_text = json.dumps({"error": str(e)})

            history.append({
                "role":         "tool",
                "tool_call_id": tool_call.id,
                "content":      result_text,
            })

    # BUG FIX #1 & #2: warn explicitly instead of silent None return
    log.loop_exhausted(MAX_STEPS)
    return None
