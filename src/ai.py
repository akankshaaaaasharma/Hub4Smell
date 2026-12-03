"""One helper for every AI call: sends the prompt, parses JSON, writes the audit log."""
import json
import re

from .db import log_audit

_client = None


def _get_client():
    global _client
    if _client is None:
        from anthropic import Anthropic  # reads ANTHROPIC_API_KEY from the environment
        _client = Anthropic()
    return _client


def parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object in model reply: {text[:200]}")
    return json.loads(text[start:end + 1])


def ask_json(conn, model, system, user, step, prompt_version, run_id=None, paper_id=None, max_tokens=1500):
    resp = _get_client().messages.create(
        model=model, max_tokens=max_tokens, system=system,
        messages=[{"role": "user", "content": user}])
    out = parse_json(resp.content[0].text)
    log_audit(conn, run_id, paper_id, step, model, prompt_version, system + user, out)
    return out
