"""Per-call timeout policy for Ollama requests."""

from __future__ import annotations

__all__ = ["MAX_CALL_TIMEOUT", "PROMPT_CHARS_PER_SECOND", "RETRY_TIMEOUT_GROWTH", "call_timeout"]

#: Hard upper bound for one chat call, in seconds.
MAX_CALL_TIMEOUT = 900.0
#: Prompt processing allowance: one extra second per this many prompt characters.
PROMPT_CHARS_PER_SECOND = 400.0
#: Each retry waits this many times longer than the previous attempt.
RETRY_TIMEOUT_GROWTH = 1.5


def call_timeout(
    num_predict: int,
    first_call: bool,
    thinking: bool,
    *,
    prompt_chars: int = 0,
    attempt: int = 1,
) -> float:
    """Seconds to wait for one chat call.

    The first call of a model run also pays the model load time, thinking
    models produce a long hidden reasoning trace before the answer, and long
    prompts take time to process before the first token (a 26,000-character
    prompt adds about 65 s). Retries get ``RETRY_TIMEOUT_GROWTH`` times more
    time per previous attempt. The result never exceeds ``MAX_CALL_TIMEOUT``.
    """
    seconds = min(600.0, (45.0 if first_call else 15.0) + max(0, num_predict) / 10.0)
    seconds += 120.0 if thinking else 0.0
    seconds += max(0, prompt_chars) / PROMPT_CHARS_PER_SECOND
    seconds *= RETRY_TIMEOUT_GROWTH ** max(0, int(attempt) - 1)
    return min(MAX_CALL_TIMEOUT, seconds)
