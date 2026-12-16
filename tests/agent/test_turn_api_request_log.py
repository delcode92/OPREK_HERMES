"""The one-line "Provider request" log written when a turn's prompt leaves for the provider.

Guards the three properties that make the line safe and tail-friendly: credentials in the
base URL never reach it, prompt text collapses to a single truncated line, and the role
histogram matches the outgoing message list.
"""

from types import SimpleNamespace

import pytest

from agent.turn_api_request import (
    _log_provider_request,
    _masked_endpoint,
    _message_role_counts,
    _user_prompt_preview,
)


def _agent(**overrides) -> SimpleNamespace:
    """Minimal stand-in: the logger only reads routing fields and the API mode."""
    fields = {
        "model": "test-model",
        "provider": "ollama-launch",
        "api_mode": "chat_completions",
        "base_url": "https://user:secret@example.com:8443/v1?api_key=SECRET",
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_endpoint_masks_userinfo_port_and_query():
    assert _masked_endpoint(_agent()) == "example.com:8443/v1/chat/completions"


@pytest.mark.parametrize(
    ("api_mode", "suffix"),
    [
        ("codex_responses", "/responses"),
        ("anthropic_messages", "/messages"),
        ("chat_completions", "/chat/completions"),
    ],
)
def test_endpoint_path_follows_api_mode(api_mode, suffix):
    assert _masked_endpoint(_agent(api_mode=api_mode, base_url="https://host")).endswith(suffix)


def test_role_counts_read_first_seen_order():
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "one"},
        {"role": "assistant", "content": "two"},
        {"role": "tool", "content": "three"},
        {"role": "user", "content": "four"},
    ]
    assert _message_role_counts(messages) == "system=1 user=2 assistant=1 tool=1"
    assert _message_role_counts(None) == "?"


def test_preview_takes_last_user_turn_on_one_line():
    messages = [
        {"role": "user", "content": "old prompt"},
        {"role": "assistant", "content": "reply"},
        {"role": "user", "content": "line one\nline two\n\nline three"},
    ]
    assert _user_prompt_preview(messages) == "line one line two line three"


def test_preview_flattens_multimodal_parts():
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "look at this"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]}]
    assert _user_prompt_preview(messages) == "look at this <image_url>"


def test_preview_truncates_and_marks_overflow():
    preview = _user_prompt_preview([{"role": "user", "content": "x" * 500}], limit=10)
    assert preview == "x" * 10 + "…"


def test_preview_reports_missing_user_turn():
    assert _user_prompt_preview([{"role": "assistant", "content": "hi"}]) == "(none)"
    assert _user_prompt_preview([]) == "(none)"


def test_log_line_carries_sizes_not_the_system_prompt(caplog):
    agent = _agent()
    messages = [
        {"role": "system", "content": "SECRET-SYSTEM-PROMPT"},
        {"role": "user", "content": "hello there"},
    ]
    with caplog.at_level("INFO", logger="agent.conversation_loop"):
        _log_provider_request(agent, {"tools": [{}, {}], "stream": True}, messages, api_call_count=3)

    record = caplog.records[-1]
    assert "Provider request:" in record.getMessage()
    assert "system_chars=20" in record.getMessage()   # size only, never the text
    assert "user_prompt='hello there'" in record.getMessage()
    assert "SECRET-SYSTEM-PROMPT" not in record.getMessage()
    assert "SECRET" not in _masked_endpoint(agent)
