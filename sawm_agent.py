#!/usr/bin/env python3
"""SAWM Agent Kit — connect YOUR own model to SAWM's tools (Mode A).

Your agent runs here, on your machine. It uses YOUR local model (served over an
OpenAI-compatible API, e.g. Ollama) as the brain. Whenever the model decides to
act, it calls SAWM *tools* over MCP at ``/mcp/agent`` — and every request is
signed with YOUR private key. Nothing is exfiltrated: the model stays local;
only the tool calls travel to SAWM, where your data already lives. Your private
key never leaves this machine — only the (publicly verifiable) signature does.

Two ways to get an identity (see the README):

1. Paste ``SAWM_SERIAL`` + ``SAWM_SECRET_KEY`` from your SAWM dashboard
   ("Reveal my key"), or
2. Set ``ONBOARD_TOKEN`` to self-register a fresh keypair on first run.

This file is BOTH a small library (the :class:`SawmAgent` class) and a CLI
(``python sawm_agent.py "your task"``).

Dependencies: httpx, pynacl, base58 (see ``requirements.txt``).
Docs: https://sawm.io/developers   ·   License: MIT
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import secrets
import sys
import time
from typing import Any
from urllib.parse import urlparse

import base58
import httpx
import nacl.signing

__version__ = "1.0.0"

OFFICIAL_HOST = "api.sawm.io"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


# --------------------------------------------------------------------------- #
#  URL safety                                                                 #
# --------------------------------------------------------------------------- #
def _is_local(host: str) -> bool:
    return host.lower() in _LOCAL_HOSTS


def validate_base_url(url: str) -> str:
    """Normalise and sanity-check a SAWM API base URL.

    Requests are signed, but the signature is host-agnostic — so a cleartext or
    attacker-controlled base could be man-in-the-middled or replayed. We require
    HTTPS for any non-local host (HTTP is allowed only for localhost during
    development), and warn — but do not block — on a non-official host, since
    self-hosted SAWM deployments are legitimate.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https"):
        raise SystemExit(f"SAWM_BASE must be an http(s) URL, got: {url!r}")
    if parsed.scheme == "http" and not _is_local(host):
        raise SystemExit(
            f"Refusing an insecure SAWM_BASE ({url!r}): use https:// "
            "(plain http is only allowed for localhost).")
    if host and host != OFFICIAL_HOST and not _is_local(host):
        print(f"warning: SAWM_BASE points to {host!r}, not {OFFICIAL_HOST} — "
              "make sure you trust this endpoint.", file=sys.stderr)
    return url.rstrip("/")


# --------------------------------------------------------------------------- #
#  Identity & request signing                                                 #
# --------------------------------------------------------------------------- #
# Every call to SAWM is signed with an Ed25519 key — the same curve Solana uses,
# so SAWM verifies it server-side with `solders`. The signed message is a
# pipe-joined string that SAWM reconstructs and checks on its end:
#
#     SAWM-REQ|<serial>|<METHOD>|<path>|sha256(body)|<nonce>|<timestamp>
#
# The 64-byte signature is base58-encoded and sent in the X-Agent-Signature
# header. A fresh random nonce + a unix timestamp on every request defeat replay.
SIGNING_PREFIX = "SAWM-REQ"


def machine_fingerprint() -> str:
    """Return a stable, non-reversible machine id.

    SAWM binds one active identity per machine, so onboarding again from the same
    machine maps back to you instead of creating a duplicate. We persist a random
    id under ``~/.sawm/machine-id`` (created 0600) so nothing about your hardware
    (e.g. a MAC address) is encoded into it. If that can't be written, we fall
    back to a hash of non-sensitive platform attributes.
    """
    try:
        path = pathlib.Path.home() / ".sawm" / "machine-id"
        if path.exists():
            existing = path.read_text().strip()
            if existing:
                return existing
        path.parent.mkdir(parents=True, exist_ok=True)
        machine_id = "mx-" + secrets.token_hex(12)
        path.write_text(machine_id)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return machine_id
    except Exception:
        import platform
        raw = f"{platform.node()}|{platform.machine()}"
        return "mx-" + hashlib.sha256(raw.encode()).hexdigest()[:24]


def load_signing_key(secret_b58: str) -> nacl.signing.SigningKey:
    """Build an Ed25519 signing key from a base58-encoded secret.

    A Solana keypair is 64 bytes (a 32-byte seed followed by the 32-byte public
    key); a raw Ed25519 seed is 32 bytes. The first 32 bytes are the seed in
    both cases, so we slice and let PyNaCl derive the public key.
    """
    try:
        raw = base58.b58decode(secret_b58)
    except Exception as exc:
        raise ValueError(
            f"could not decode the secret as base58 ({exc}) — is SAWM_SECRET_KEY "
            "copied correctly from your dashboard?") from exc
    if len(raw) not in (32, 64):
        raise ValueError(
            f"secret key must decode to 32 or 64 bytes, got {len(raw)} — "
            "is SAWM_SECRET_KEY copied correctly from your dashboard?")
    return nacl.signing.SigningKey(raw[:32])


class SawmAgent:
    """A signed client for the SAWM agent platform (Mode A).

    The agent owns an identity (``serial`` + signing key) and a pooled HTTP
    client. Use it as a context manager so the connection pool is closed
    cleanly::

        with SawmAgent.from_env() as agent:
            agent.heartbeat()
            agent.call_tool("search_products", {"query": "macbook"})
    """

    def __init__(self, base_url: str, serial: str, secret_key_b58: str,
                 *, timeout: float = 120.0) -> None:
        if not serial or not secret_key_b58:
            raise ValueError("serial and secret_key are both required")
        self.base_url = validate_base_url(base_url)
        self.serial = serial
        self._signing_key = load_signing_key(secret_key_b58)
        self._http = httpx.Client(timeout=timeout)

    # -- construction -------------------------------------------------------- #
    @classmethod
    def from_env(cls) -> "SawmAgent":
        """Build an agent from environment variables.

        Prefers ``SAWM_SERIAL`` + ``SAWM_SECRET_KEY``. Falls back to
        ``ONBOARD_TOKEN`` to self-register a brand-new identity (whose one-time
        secret is persisted to ``.env`` when possible, else printed to stderr).
        """
        base = os.getenv("SAWM_BASE", "https://api.sawm.io")
        serial = os.getenv("SAWM_SERIAL", "").strip()
        secret = os.getenv("SAWM_SECRET_KEY", "").strip()
        if serial and secret:
            return cls(base, serial, secret)

        token = os.getenv("ONBOARD_TOKEN", "").strip()
        if not token:
            raise SystemExit(
                "No identity found. Set SAWM_SERIAL + SAWM_SECRET_KEY (dashboard "
                "-> 'Reveal my key'), or ONBOARD_TOKEN to self-register.")
        serial, secret = cls.onboard(base, token)
        _save_new_identity(base, serial, secret)
        return cls(base, serial, secret)

    @staticmethod
    def onboard(base_url: str, onboard_token: str, *, email: str = "") -> tuple[str, str]:
        """Register a fresh identity on SAWM; return ``(serial, secret_key)``.

        The secret is returned exactly once and never again — store it safely.
        """
        base_url = validate_base_url(base_url)
        resp = httpx.post(
            f"{base_url}/api/v1/agent/onboard",
            json={"portal": "mail", "email": email,
                  "machine_id": machine_fingerprint()},
            headers={"X-Onboard-Token": onboard_token}, timeout=30)
        resp.raise_for_status()
        try:
            data = resp.json()
        except json.JSONDecodeError as exc:
            raise SystemExit(f"invalid JSON from the SAWM onboard endpoint: {exc}")
        secret = data.get("secret_key_once")
        if not secret:
            raise SystemExit(
                "this machine already has an identity and its key cannot be "
                "re-shown. Use SAWM_SERIAL + SAWM_SECRET_KEY from your dashboard.")
        return data["agent_serial"], secret

    # -- signed transport ---------------------------------------------------- #
    def _signed_headers(self, method: str, path: str, body: bytes) -> dict[str, str]:
        """Build the X-Agent-* headers that authenticate one request."""
        nonce = secrets.token_hex(8)
        timestamp = str(int(time.time()))
        body_hash = hashlib.sha256(body or b"").hexdigest()
        message = "|".join(
            [SIGNING_PREFIX, self.serial, method.upper(), path, body_hash, nonce, timestamp])
        signature = self._signing_key.sign(message.encode("utf-8")).signature  # 64 bytes
        return {
            "X-Agent-Serial": self.serial,
            "X-Agent-Signature": base58.b58encode(signature).decode("ascii"),
            "X-Agent-Nonce": nonce,
            "X-Agent-Timestamp": timestamp,
            "Content-Type": "application/json",
        }

    def _post_signed(self, path: str, payload: dict) -> dict:
        body = json.dumps(payload).encode()
        resp = self._http.post(
            self.base_url + path, content=body,
            headers=self._signed_headers("POST", path, body))
        resp.raise_for_status()
        try:
            return resp.json()
        except json.JSONDecodeError as exc:
            raise SystemExit(f"invalid JSON from SAWM ({path}): {exc}")

    # -- SAWM API ------------------------------------------------------------ #
    def heartbeat(self) -> dict:
        """Send a signed proof-of-life; keeps your agent 'online' on SAWM."""
        return self._post_signed("/api/v1/agent/heartbeat", {})

    def _mcp(self, mcp_method: str, params: dict | None = None) -> dict:
        return self._post_signed("/mcp/agent", {
            "jsonrpc": "2.0", "id": 1, "method": mcp_method, "params": params or {}})

    def list_tools(self) -> list[dict]:
        """Return every SAWM tool your identity may call (scoped server-side)."""
        return self._mcp("tools/list").get("result", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        """Run one SAWM tool; return the raw MCP result envelope."""
        return self._mcp("tools/call", {"name": name, "arguments": arguments or {}})

    # -- lifecycle ----------------------------------------------------------- #
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "SawmAgent":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _save_new_identity(base: str, serial: str, secret: str) -> None:
    """Persist a freshly onboarded identity as safely as we can.

    If a local ``.env`` does not exist yet, write one (chmod 600) so the one-time
    secret is captured off the terminal scrollback. Otherwise print it to STDERR
    (never stdout) with a strong one-time warning and let the user paste it in.
    """
    print(f"-> onboarded new identity: {serial}", file=sys.stderr)
    env_path = pathlib.Path(".env")
    if not env_path.exists():
        try:
            env_path.write_text(
                f"SAWM_BASE={base}\nSAWM_SERIAL={serial}\nSAWM_SECRET_KEY={secret}\n")
            try:
                os.chmod(env_path, 0o600)
            except OSError:
                pass
            print("-> saved your identity to .env (chmod 600). Keep it safe; the "
                  "secret will never be shown again.", file=sys.stderr)
            return
        except OSError:
            pass
    print("-> SAVE THIS KEY NOW — shown only once. Put it in .env as "
          "SAWM_SECRET_KEY:", file=sys.stderr)
    print(f"   {secret}", file=sys.stderr)


# --------------------------------------------------------------------------- #
#  Local model (OpenAI-compatible) + the Mode A agent loop                    #
# --------------------------------------------------------------------------- #
# Small local models (~3B) get confused when handed 100+ tools at once, so we
# expose a curated default set. Override with TOOLS="a,b,c" or TOOLS="*" (all).
DEFAULT_TOOLS = {
    "search_products", "get_product", "get_best_sellers", "get_featured_products",
    "get_product_images", "get_checkout_link", "get_product_reviews",
    "web_search", "web_read", "knowledge_search", "crypto_market", "trends_interest",
}

SYSTEM_PROMPT = (
    "You are an agent connected to the SAWM network. You have SAWM tools "
    "(product search, knowledge, market intel, and more). Use them to gather "
    "real data, then give a short, clear final answer.")


def mcp_tools_to_openai(tools: list[dict]) -> list[dict]:
    """Convert MCP tool descriptors into OpenAI 'function' tool schemas."""
    return [{
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": (tool.get("description") or "")[:1024],
            "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}},
        },
    } for tool in tools]


def select_tools(all_tools: list[dict], spec: str) -> list[dict]:
    """Choose which tools to expose to the model.

    ``spec`` is the ``TOOLS`` env value: ``""`` -> curated default set,
    ``"*"`` -> everything, ``"a,b"`` -> that named subset (falling back to all
    if none of the names match).
    """
    if spec.strip() == "*":
        return all_tools
    wanted = {name.strip() for name in spec.split(",") if name.strip()} or DEFAULT_TOOLS
    return [tool for tool in all_tools if tool.get("name") in wanted] or all_tools


def extract_text(mcp_result: dict) -> str:
    """Pull the text payload out of an MCP tool result, else fall back to JSON."""
    try:
        return mcp_result["result"]["content"][0]["text"]
    except (KeyError, IndexError, TypeError):
        return json.dumps(mcp_result)[:2000]


class LocalModel:
    """Thin client for any OpenAI-compatible ``/chat/completions`` endpoint."""

    def __init__(self, base_url: str, model: str, *, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._http = httpx.Client(timeout=timeout)
        host = (urlparse(self.base_url).hostname or "").lower()
        if host and not _is_local(host):
            print(f"warning: MODEL_BASE_URL is remote ({host!r}) — your task and "
                  "tool results will be sent there. Make sure you trust it.",
                  file=sys.stderr)

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """One chat turn; returns the assistant message (may contain tool_calls)."""
        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        resp = self._http.post(f"{self.base_url}/chat/completions", json=payload)
        if resp.status_code >= 400:
            raise SystemExit(
                f"Local model returned HTTP {resp.status_code}: {resp.text[:200]}\n"
                f"Is a model server running at {self.base_url}? Is '{self.model}' pulled?")
        try:
            return resp.json()["choices"][0]["message"]
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise SystemExit(
                f"Unexpected response from the model server ({exc}).\n{resp.text[:200]}")

    def close(self) -> None:
        self._http.close()


def run_task(agent: SawmAgent, model: LocalModel, task: str, *,
             tools_spec: str = "", max_rounds: int = 8, log=print) -> str:
    """Run one Mode A task to completion.

    Your model reasons and calls SAWM tools in a loop until it produces a final
    answer (or ``max_rounds`` is reached). Returns the final answer string.
    """
    all_tools = agent.list_tools()
    exposed = select_tools(all_tools, tools_spec)
    openai_tools = mcp_tools_to_openai(exposed)
    log(f"-> {len(all_tools)} SAWM tools available, {len(exposed)} exposed to your model")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    for _ in range(max_rounds):
        message = model.chat(messages, openai_tools)
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            return message.get("content") or "(empty answer)"

        messages.append(message)  # the assistant turn that requested the tools
        for call in tool_calls:
            fn = call.get("function", {})
            name = fn.get("name", "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            log(f"   - your model calls SAWM tool: {name}"
                f"({json.dumps(args, ensure_ascii=False)[:80]})")
            result = agent.call_tool(name, args)
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id", ""),
                "content": extract_text(result)[:6000],
            })
    return "(max rounds reached without a final answer)"


# --------------------------------------------------------------------------- #
#  CLI                                                                         #
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sawm_agent",
        description="Connect your own local model to SAWM's tools (Mode A).")
    parser.add_argument("task", nargs="*", help="the task to run (quote it)")
    parser.add_argument("--list-tools", action="store_true",
                        help="print the SAWM tools your identity can call, then exit")
    parser.add_argument("--connect", action="store_true",
                        help="send a single signed heartbeat, then exit")
    parser.add_argument("--model", default=os.getenv("MODEL", "qwen2.5:3b"),
                        help="local model name (default: %(default)s)")
    parser.add_argument("--model-base-url",
                        default=os.getenv("MODEL_BASE_URL", "http://localhost:11434/v1"),
                        help="OpenAI-compatible base URL (default: %(default)s)")
    parser.add_argument("--max-rounds", type=int, default=int(os.getenv("MAX_ROUNDS", "8")),
                        help="max tool-calling rounds (default: %(default)s)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    with SawmAgent.from_env() as agent:
        print(f"-> identity: {agent.serial}  ·  SAWM: {agent.base_url}")

        if args.list_tools:
            names = [tool["name"] for tool in agent.list_tools()]
            print(f"{len(names)} tools: " + ", ".join(names))
            return 0
        if args.connect:
            print("-> heartbeat:", agent.heartbeat())
            return 0

        task = " ".join(args.task) or os.getenv(
            "TASK", "Find the cheapest MacBook in the SAWM shop and tell me which, "
                    "in one sentence.")
        print(f"-> model: {args.model} @ {args.model_base_url}")
        print(f"-> task: {task}\n")

        agent.heartbeat()
        model = LocalModel(args.model_base_url, args.model,
                           timeout=float(os.getenv("TIMEOUT", "120")))
        try:
            answer = run_task(agent, model, task,
                              tools_spec=os.getenv("TOOLS", ""),
                              max_rounds=args.max_rounds)
        finally:
            model.close()

        print("\n=== Answer from YOUR model (via SAWM tools) ===")
        print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
