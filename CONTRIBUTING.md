# Contributing to SAWM Agent Kit

Thanks for wanting to improve the kit! This is the open client for connecting
your own model to SAWM — it should stay small, clean, and easy to read on any OS.
Contributions of all sizes are welcome: bug fixes, new examples, docs, more model
recipes, better Windows support, and so on.

## Ground rules

- **Be kind.** See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- **Keep it small and clear.** This is a kit, not a framework. Prefer readable,
  well-commented code over cleverness. Match the existing style.
- **Cross-platform.** It must run on macOS, Linux, and Windows. Avoid shell-isms
  that only work on one OS; if a `make` target is POSIX-only, document a fallback.
- **No secrets, ever.** Never commit a real key, token, or `.env`. The signing
  key must stay on the user's machine.

## Getting set up

```bash
git clone https://github.com/SAWM-io/sawm-agent-kit.git
cd sawm-agent-kit
python -m venv .venv
# activate it:
#   macOS / Linux:  source .venv/bin/activate
#   Windows (PowerShell):  .venv\Scripts\Activate.ps1
#   Windows (cmd):  .venv\Scripts\activate.bat
pip install -r requirements.txt
cp .env.example .env        # then fill in SAWM_SERIAL + SAWM_SECRET_KEY
```

Run it: `python sawm_agent.py --list-tools` is a good first smoke test (it only
needs a valid identity, no local model).

## Before you open a pull request

1. **It imports and compiles:**
   ```bash
   python -m py_compile sawm_agent.py examples/*.py
   ```
2. **It still runs.** At minimum, `python sawm_agent.py --list-tools` should work
   against your identity. If you touched the agent loop, run a real task.
3. **Lint (optional but appreciated).** If you have them:
   ```bash
   ruff check .        # style / common bugs
   ```
4. **Docs stay in sync.** If you change a flag, an env var, or a `make` target,
   update the `README.md` and `.env.example` to match.

## Pull request guidelines

- One focused change per PR. Describe **what** and **why** in the description.
- Keep comments and user-facing strings in **English**.
- If you add a dependency, justify it — we keep the footprint to `httpx`,
  `pynacl`, and `base58` on purpose.
- New behavior is easier to accept with a short example in `examples/`.

## Ideas that would help a lot

- More model recipes (LM Studio, vLLM, llama.cpp, hosted OpenAI-compatible APIs).
- A typed `pyproject.toml` / packaging so `pip install sawm-agent-kit` works.
- A tiny test suite (mock the SAWM endpoints, assert the signed headers).
- Better first-run errors and Windows ergonomics.

## Reporting bugs / asking for features

Open an [issue](https://github.com/SAWM-io/sawm-agent-kit/issues) using the
templates. Include your OS, Python version, the command you ran, and the full
output (redact your key and token).

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).
