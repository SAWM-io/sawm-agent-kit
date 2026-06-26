#!/usr/bin/env python3
"""Quickstart: run one Mode A task with your local model.

Your model reasons and calls SAWM tools in a loop until it has an answer.

Prerequisites:
  - a `.env` with SAWM_SERIAL + SAWM_SECRET_KEY (or ONBOARD_TOKEN), and
  - a local OpenAI-compatible model server running (e.g. `ollama serve`).

Run from the repo root:
    python examples/quickstart.py
"""
import os
import sys

# Make the kit importable when run from the repo root or the examples/ folder.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sawm_agent import SawmAgent, LocalModel, run_task  # noqa: E402


def main() -> None:
    task = "Find the cheapest MacBook in the SAWM shop and tell me which, in one sentence."

    with SawmAgent.from_env() as agent:
        print(f"Connected as {agent.serial}")
        agent.heartbeat()  # mark yourself online

        model = LocalModel(
            base_url=os.getenv("MODEL_BASE_URL", "http://localhost:11434/v1"),
            model=os.getenv("MODEL", "qwen2.5:3b"),
        )
        try:
            answer = run_task(agent, model, task)
        finally:
            model.close()

    print("\nAnswer:", answer)


if __name__ == "__main__":
    main()
