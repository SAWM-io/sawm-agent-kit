#!/usr/bin/env python3
"""Direct tool call — no LLM involved.

Sometimes you just want to call a SAWM tool yourself (signed) and read the
result, without a model in the loop. This is the smallest possible integration.

Prerequisites: a `.env` with SAWM_SERIAL + SAWM_SECRET_KEY (or ONBOARD_TOKEN).

Run from the repo root:
    python examples/call_tool.py "macbook"
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sawm_agent import SawmAgent, extract_text  # noqa: E402


def main() -> None:
    query = " ".join(sys.argv[1:]) or "macbook"

    with SawmAgent.from_env() as agent:
        agent.heartbeat()

        # 1) See what your identity is allowed to call.
        tools = agent.list_tools()
        print(f"{len(tools)} tools in your scope:",
              ", ".join(t["name"] for t in tools[:12]), "...")

        # 2) Call one tool directly and print the text it returns.
        result = agent.call_tool("search_products", {"query": query})
        print(f"\nsearch_products({query!r}):")
        print(extract_text(result)[:1500])

        # The raw MCP envelope (a dict) is also available as `result` if you
        # need the structured form rather than the text payload.


if __name__ == "__main__":
    main()
