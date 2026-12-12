"""
Answer a business question with Claude, using only the read-only tools in agent/tools.py.

    export ANTHROPIC_API_KEY=...        (or put it in .env)
    python agent/ask.py "Which partner route had the higher failure rate in June 2025?"
"""
from pathlib import Path
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent import tools

MODEL = os.getenv("AGENT_MODEL", "claude-sonnet-5-5")
SYSTEM = ("You are an analytics assistant for a payments company's operations and finance teams. "
          "Answer only from the tools. If unsure which metric fits, call list_metrics first. "
          "State the metric definition you used and the exact period. Dates are inclusive, format YYYY-MM-DD. "
          "Data covers 2024-01-01 to 2025-12-31 and is synthetic. "
          "End with the single headline number inside <answer></answer> tags, as a plain number "
          "(ratios as decimals, e.g. 0.0312; money in EUR without symbols).")

SCHEMAS = [
    {"name": "list_metrics", "description": tools.list_metrics.__doc__, "input_schema": {"type": "object", "properties": {}}},
    {"name": "explain_metric", "description": tools.explain_metric.__doc__,
     "input_schema": {"type": "object", "properties": {"metric": {"type": "string"}}, "required": ["metric"]}},
    {"name": "get_metric", "description": tools.get_metric.__doc__,
     "input_schema": {"type": "object", "properties": {
         "metric": {"type": "string"}, "start_date": {"type": "string"}, "end_date": {"type": "string"},
         "group_by": {"type": "array", "items": {"type": "string"}},
         "filters": {"type": "object", "additionalProperties": {"type": "string"}}},
         "required": ["metric", "start_date", "end_date"]}},
    {"name": "get_alerts", "description": tools.get_alerts.__doc__,
     "input_schema": {"type": "object", "properties": {"start_date": {"type": "string"}, "end_date": {"type": "string"},
                                                       "monitor": {"type": "string"}}, "required": ["start_date", "end_date"]}},
    {"name": "get_capacity_plan", "description": tools.get_capacity_plan.__doc__,
     "input_schema": {"type": "object", "properties": {"team": {"type": "string"}}}},
]


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def ask(question, max_turns=6):
    import anthropic
    load_env()
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": question}]
    trace = []
    for _ in range(max_turns):
        resp = client.messages.create(model=MODEL, max_tokens=1500, system=SYSTEM, tools=SCHEMAS, messages=messages)
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            text = "".join(b.text for b in resp.content if b.type == "text")
            return {"answer": text, "trace": trace}
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                try:
                    out = getattr(tools, b.name)(**b.input)
                    content, is_error = json.dumps(out, default=str)[:20000], False
                except Exception as e:
                    content, is_error = f"Error: {e}", True
                trace.append({"tool": b.name, "input": b.input, "error": is_error})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": content, "is_error": is_error})
        messages.append({"role": "user", "content": results})
    return {"answer": "Stopped: too many tool calls.", "trace": trace}


if __name__ == "__main__":
    r = ask(" ".join(sys.argv[1:]) or "What was the payment success rate in June 2025?")
    print(r["answer"])
    print("\nTools used:", [t["tool"] for t in r["trace"]])
