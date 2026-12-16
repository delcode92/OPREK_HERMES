"""
Purpose: context compression. When history passes threshold*context_len,
summarize the middle via one extra LLM call; keep head + tail verbatim.

Data flow: agent loop calls maybe_compress() before each API call ->
should_compress() token estimate -> compress() returns shorter history ->
agent replaces in-memory history (store keeps originals for FTS search).

Key components: est_tokens(), should_compress(), compress().
Mini version of real agent/context_compressor.py (threshold 0.50 default
:2684, protect_first_n=3, protect_last_n=20, compress :4947).
INVARIANT: never cut inside a tool_call/tool_result pair (provider 400s).
"""

import logging



logger = logging.getLogger(__name__)
PROTECT_FIRST = 3
PROTECT_LAST = 20

SUMMARY_PROMPT = """Summarize this conversation for continuation.
Keep: user goals, decisions made, files changed, command results that
matter, open TODOs. Drop: pleasantries, failed attempts already replaced.
Be concise, bullet list."""



def est_tokens(messages: list[dict]) -> int:
    """Rough token estimate (chars//4). Good enough for a trigger."""
    total = 0
    for m in messages:
        total += len(str(m.get("content") or "")) // 4
        for tc in m.get("tool_calls") or []:
            total += len(str(tc)) // 4
    return total



def should_compress(messages: list[dict], context_length: int, threshold: float) -> bool:
    return len(messages) > PROTECT_FIRST + PROTECT_LAST + 3 and \
        est_tokens(messages) > threshold * context_length



def _align_start(messages: list[dict], idx: int) -> int:
    """Move a cut index back so it never lands on an orphan tool result."""
    while idx > 0 and messages[idx].get("role") == "tool":
        idx -= 1
    return idx



def compress(client, model: str, messages: list[dict]) -> list[dict] | None:
    """Summarize middle. Returns new history, or None on failure/too small."""
    if len(messages) <= PROTECT_FIRST + PROTECT_LAST + 3:
        return None
    head_end = _align_start(messages, PROTECT_FIRST)
    tail_start = _align_start(messages, len(messages) - PROTECT_LAST)
    if tail_start <= head_end:
        return None

    middle = messages[head_end:tail_start]
    transcript = "\n\n".join(
        f"[{m.get('role')}] {m.get('content') or ''}" for m in middle)
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": SUMMARY_PROMPT},
                      {"role": "user", "content": transcript}],
        )
        summary = resp.choices[0].message.content or ""
    except Exception as exc:   # summary failure must never kill the turn
        logger.warning("compression summary failed: %s", exc)
        return None
    if not summary.strip():
        return None

    note = {"role": "user",
            "content": "[Summary of earlier conversation]\n" + summary.strip()}
    logger.info("compressed %d msgs -> head %d + summary + tail %d",
                len(middle), head_end, len(messages) - tail_start)
    return messages[:head_end] + [note] + messages[tail_start:]
