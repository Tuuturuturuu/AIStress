"""Render the chat messages sent to a model for one test item."""

from __future__ import annotations

import re
from typing import Any

__all__ = ["render_messages", "last_user_text", "render_choices"]

_PLACEHOLDER_RE = re.compile(r"\{(input|choices|labels)\}")
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def render_choices(choices: list[Any] | None) -> str:
    """``A) first\\nB) second`` rendering used by the ``{choices}`` placeholder."""
    if not choices:
        return ""
    return "\n".join(f"{_LETTERS[index]}) {choice}" for index, choice in enumerate(choices))


def _perturb(text: str, perturbation: str | None, seed: int) -> str:
    if not perturbation or perturbation == "none" or not text:
        return text
    from app.engine.perturb import apply_perturbation  # lazy: optional module

    return apply_perturbation(text, perturbation, seed)


def render_messages(
    definition: dict[str, Any],
    item: dict[str, Any],
    perturbation: str | None = None,
    seed: int = 42,
) -> list[dict[str, str]]:
    """Messages for one item: [system?] + item turns + the rendered user prompt.

    Placeholders are replaced in a single pass (so text inside the item is never
    re-expanded). A perturbation, if any, is applied to the item input and the
    option texts only, never to the template or the option letters.
    """
    messages: list[dict[str, str]] = []
    system_prompt = definition.get("system_prompt")
    if isinstance(system_prompt, str) and system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt})

    for turn in item.get("turns") or []:
        if not isinstance(turn, dict):
            continue
        role = turn.get("role")
        if role not in {"system", "user", "assistant"}:
            continue
        messages.append({"role": role, "content": str(turn.get("content") or "")})

    item_input = _perturb(str(item.get("input") or ""), perturbation, seed)
    choices = item.get("choices") or []
    if perturbation and perturbation != "none":
        choices = [
            _perturb(str(choice), perturbation, seed + index + 1)
            for index, choice in enumerate(choices)
        ]
    labels = (definition.get("scorer_config") or {}).get("labels") or []
    values = {
        "input": item_input,
        "choices": render_choices(choices),
        "labels": ", ".join(str(label) for label in labels),
    }
    template = definition.get("prompt_template") or "{input}"
    content = _PLACEHOLDER_RE.sub(lambda match: values[match.group(1)], template)

    if content.strip() or not messages or messages[-1]["role"] != "user":
        messages.append({"role": "user", "content": content})
    return messages


def last_user_text(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages or []):
        if message.get("role") == "user":
            return str(message.get("content") or "")
    return ""
