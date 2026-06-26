# ════════════════════════════════════════════════════════════════════
#  SAWM Agent Kit — plug YOUR local model into SAWM's tools
#  Run `make help` for the list of commands.
# ════════════════════════════════════════════════════════════════════
MODEL ?= qwen2.5:3b
PY    ?= python3

# Load .env if present (for MODEL, identity, etc.)
ifneq (,$(wildcard .env))
include .env
export
endif

.PHONY: help install model serve run demo connect tools all \
        docker-up docker-run docker-down clean

help:
	@echo "SAWM Agent Kit — commands:"
	@echo ""
	@echo "  LOCAL (Ollama installed on your machine):"
	@echo "    make install     install the Python dependencies"
	@echo "    make model       pull the mini model ($(MODEL)) into Ollama"
	@echo "    make run         run your agent (SAWM connect + demo task)"
	@echo "    make demo        run an example task (SAWM product search)"
	@echo "    make connect     send a signed heartbeat (stay 'online')"
	@echo "    make tools       list the SAWM tools in your scope"
	@echo "    make all         install + model + run (everything at once)"
	@echo ""
	@echo "  DOCKER (nothing to install but Docker):"
	@echo "    make docker-up   start Ollama (container) + pull the model"
	@echo "    make docker-run  run your agent in a container"
	@echo "    make docker-down stop everything"
	@echo ""
	@echo "  First: cp .env.example .env  then fill in SAWM_SERIAL / SAWM_SECRET_KEY"

# ── LOCAL path ──────────────────────────────────────────────────────
install:
	$(PY) -m pip install -r requirements.txt

model:
	@command -v ollama >/dev/null 2>&1 || { echo "Ollama not found. Install it: https://ollama.com/download"; exit 1; }
	ollama pull $(MODEL)

serve:
	@echo "-> Ollama serves the OpenAI-compatible API at http://localhost:11434/v1"
	ollama serve

run:
	$(PY) sawm_agent.py

demo:
	$(PY) sawm_agent.py "Find the cheapest MacBook in the SAWM shop and tell me which, in one sentence."

connect:
	$(PY) sawm_agent.py --connect

tools:
	$(PY) sawm_agent.py --list-tools

all: install model run

# ── DOCKER path ─────────────────────────────────────────────────────
docker-up:
	docker compose up -d ollama
	@echo "-> pulling model $(MODEL) inside the Ollama container..."
	docker compose exec ollama ollama pull $(MODEL)

docker-run:
	docker compose run --rm agent

docker-down:
	docker compose down

clean:
	docker compose down -v 2>/dev/null || true
