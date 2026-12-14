import io
import json
import socket
from urllib.error import HTTPError, URLError

import pytest

from app import ollama
from app.engine.prompts import last_user_text, render_messages
from app.engine.sampling import select_items
from app.engine.timing import call_timeout

BASE_URL = "http://127.0.0.1:11434"


class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8") if not isinstance(payload, bytes) else payload

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def capture_urlopen(monkeypatch, payload=None, error=None):
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(
            {
                "url": request.full_url,
                "method": request.get_method(),
                "body": json.loads(request.data) if request.data else None,
                "timeout": timeout,
            }
        )
        if error is not None:
            raise error
        return FakeResponse(payload)

    monkeypatch.setattr(ollama, "urlopen", fake_urlopen)
    return calls


def http_error(code, body):
    return HTTPError(BASE_URL + "/api/chat", code, "error", {}, io.BytesIO(body.encode("utf-8")))


CHAT_PAYLOAD = {
    "model": "qwen3:4b",
    "message": {"role": "assistant", "content": "B", "thinking": "The UK capital is London."},
    "done": True,
    "done_reason": "stop",
    "total_duration": 1_500_000_000,
    "load_duration": 900_000_000,
    "prompt_eval_count": 42,
    "prompt_eval_duration": 100_000_000,
    "eval_count": 3,
    "eval_duration": 50_000_000,
}


# ---------------------------------------------------------------------------
# Ollama client
# ---------------------------------------------------------------------------


def test_chat_success_returns_content_thinking_and_metrics(monkeypatch):
    calls = capture_urlopen(monkeypatch, CHAT_PAYLOAD)
    messages = [{"role": "user", "content": "Capital of the UK?"}]
    result = ollama.chat(
        "qwen3:4b",
        messages,
        base_url=BASE_URL,
        options={"temperature": 0, "seed": 42, "num_predict": 16},
        think=True,
        timeout=33,
    )
    assert result == {
        "content": "B",
        "thinking": "The UK capital is London.",
        "done_reason": "stop",
        "metrics": {
            "total_duration": 1_500_000_000,
            "load_duration": 900_000_000,
            "prompt_eval_count": 42,
            "prompt_eval_duration": 100_000_000,
            "eval_count": 3,
            "eval_duration": 50_000_000,
        },
    }
    call = calls[0]
    assert call["url"] == f"{BASE_URL}/api/chat"
    assert call["method"] == "POST"
    assert call["timeout"] == 33
    assert call["body"] == {
        "model": "qwen3:4b",
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0, "seed": 42, "num_predict": 16},
        "keep_alive": "10m",
        "think": True,
    }


def test_chat_omits_think_when_none_and_tolerates_missing_fields(monkeypatch):
    calls = capture_urlopen(monkeypatch, {"message": {"role": "assistant", "content": "hi"}})
    result = ollama.chat("llama3.2", [], base_url=BASE_URL, options={"temperature": 0})
    assert "think" not in calls[0]["body"]
    assert result["thinking"] == ""
    assert result["done_reason"] is None
    assert result["metrics"]["eval_count"] is None


def test_chat_sends_think_false_explicitly(monkeypatch):
    calls = capture_urlopen(monkeypatch, CHAT_PAYLOAD)
    ollama.chat("qwen3:4b", [], base_url=BASE_URL, options={}, think=False, keep_alive=0)
    assert calls[0]["body"]["think"] is False
    assert calls[0]["body"]["keep_alive"] == 0


@pytest.mark.parametrize("code", [500, 502, 503])
def test_server_errors_are_transient(monkeypatch, code):
    capture_urlopen(monkeypatch, error=http_error(code, '{"error":"server busy"}'))
    with pytest.raises(ollama.OllamaTransientError) as caught:
        ollama.chat("m", [], base_url=BASE_URL, options={})
    assert caught.value.kind == "TRANSIENT"
    assert caught.value.status == code
    assert "server busy" in str(caught.value)
    assert caught.value.retryable


@pytest.mark.parametrize(
    ("code", "body", "fragment"),
    [
        (400, '{"error":"\\"qwen2\\" does not support thinking"}', "does not support thinking"),
        (404, '{"error":"model \\"ghost\\" not found, try pulling it first"}', "not found"),
        (400, "plain text failure", "plain text failure"),
    ],
)
def test_client_errors_are_permanent_and_keep_the_body(monkeypatch, code, body, fragment):
    capture_urlopen(monkeypatch, error=http_error(code, body))
    with pytest.raises(ollama.OllamaPermanentError) as caught:
        ollama.chat("m", [], base_url=BASE_URL, options={})
    assert caught.value.kind == "PERMANENT"
    assert caught.value.status == code
    assert caught.value.body == body
    assert fragment in str(caught.value)
    assert not caught.value.retryable


@pytest.mark.parametrize(
    "error",
    [socket.timeout("timed out"), TimeoutError("timed out"), URLError(socket.timeout("timed out"))],
)
def test_timeouts_are_classified_as_timeout(monkeypatch, error):
    capture_urlopen(monkeypatch, error=error)
    with pytest.raises(ollama.OllamaTimeoutError) as caught:
        ollama.chat("m", [], base_url=BASE_URL, options={})
    assert caught.value.kind == "TIMEOUT"
    assert isinstance(caught.value, ollama.OllamaTransientError)
    assert isinstance(caught.value, ollama.OllamaUnavailableError)


@pytest.mark.parametrize(
    ("code", "header", "expected"),
    [
        (429, "12", 12.0),
        (503, "  3 ", 3.0),
        (503, "3600", 60.0),  # capped
        (429, "soon", None),
        (503, None, None),
    ],
)
def test_rate_limit_answers_are_transient_and_keep_retry_after(monkeypatch, code, header, expected):
    headers = {"Retry-After": header} if header is not None else {}
    error = HTTPError(BASE_URL + "/api/chat", code, "busy", headers,
                      io.BytesIO(b'{"error":"server busy, please try again"}'))
    capture_urlopen(monkeypatch, error=error)
    with pytest.raises(ollama.OllamaTransientError) as caught:
        ollama.chat("m", [], base_url=BASE_URL, options={})
    assert caught.value.rate_limited
    assert caught.value.retry_after == expected
    assert "busy or limiting requests" in str(caught.value)


def test_retry_after_accepts_http_dates():
    from datetime import datetime, timezone

    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    assert ollama.parse_retry_after("Tue, 01 Dec 2026 12:00:20 GMT", now=now) == 20.0
    assert ollama.parse_retry_after("Tue, 01 Dec 2026 11:00:00 GMT", now=now) == 0.0


def test_out_of_memory_is_permanent(monkeypatch):
    body = '{"error":"model requires more system memory (5.6 GiB) than is available (3.1 GiB)"}'
    capture_urlopen(monkeypatch, error=http_error(500, body))
    with pytest.raises(ollama.OllamaPermanentError) as caught:
        ollama.chat("m", [], base_url=BASE_URL, options={})
    assert "requires more system memory" in str(caught.value)
    assert not caught.value.rate_limited


def test_timeout_and_connection_messages_are_readable(monkeypatch):
    capture_urlopen(monkeypatch, error=socket.timeout("timed out"))
    with pytest.raises(ollama.OllamaTimeoutError, match="did not answer within 33 s"):
        ollama.chat("m", [], base_url=BASE_URL, options={}, timeout=33)
    capture_urlopen(monkeypatch, error=URLError(ConnectionRefusedError(61, "Connection refused")))
    with pytest.raises(ollama.OllamaTransientError, match="Check that Ollama is running"):
        ollama.chat("m", [], base_url=BASE_URL, options={})


def test_connection_refused_is_transient(monkeypatch):
    capture_urlopen(monkeypatch, error=URLError(ConnectionRefusedError(61, "Connection refused")))
    with pytest.raises(ollama.OllamaError) as caught:
        ollama.version(base_url=BASE_URL)
    assert caught.value.kind == "TRANSIENT"


def test_invalid_json_is_transient(monkeypatch):
    capture_urlopen(monkeypatch, b"<html>proxy error</html>")
    with pytest.raises(ollama.OllamaTransientError):
        ollama.chat("m", [], base_url=BASE_URL, options={})


def test_public_base_url_is_permanent(monkeypatch):
    capture_urlopen(monkeypatch, CHAT_PAYLOAD)
    with pytest.raises(ollama.OllamaPermanentError):
        ollama.chat("m", [], base_url="http://8.8.8.8:11434", options={})


def test_show_version_tags_and_unload(monkeypatch):
    calls = capture_urlopen(monkeypatch, {"version": "0.12.3"})
    assert ollama.version(base_url=BASE_URL) == "0.12.3"
    assert calls[-1]["url"] == f"{BASE_URL}/api/version"
    assert calls[-1]["method"] == "GET"

    capture_urlopen(monkeypatch, {"models": [{"name": "llama3.2:latest"}, "junk"]})
    assert ollama.list_tags(base_url=BASE_URL) == [{"name": "llama3.2:latest"}]

    calls = capture_urlopen(monkeypatch, {"details": {"quantization_level": "Q4_K_M"}})
    assert ollama.show("llama3.2", base_url=BASE_URL)["details"]["quantization_level"] == "Q4_K_M"
    assert calls[-1]["body"] == {"model": "llama3.2"}

    calls = capture_urlopen(monkeypatch, {"done": True, "done_reason": "unload"})
    assert ollama.unload("llama3.2", base_url=BASE_URL) is None
    assert calls[-1]["url"] == f"{BASE_URL}/api/generate"
    assert calls[-1]["body"] == {"model": "llama3.2", "keep_alive": 0}


def test_legacy_helpers_still_raise_unavailable(monkeypatch):
    capture_urlopen(monkeypatch, error=http_error(503, "busy"))
    with pytest.raises(ollama.OllamaUnavailableError, match="Could not reach the Ollama server."):
        ollama.ollama_models(base_url=BASE_URL)


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

MCQ_DEFINITION = {
    "system_prompt": "Answer with the letter of the correct option only.",
    "prompt_template": "Question: {input}\n{choices}\nAnswer:",
    "scorer_config": {},
}


def test_render_messages_mcq():
    item = {"input": "Capital of the UK?", "choices": ["Paris", "London"], "turns": None}
    messages = render_messages(MCQ_DEFINITION, item)
    assert messages == [
        {"role": "system", "content": "Answer with the letter of the correct option only."},
        {"role": "user", "content": "Question: Capital of the UK?\nA) Paris\nB) London\nAnswer:"},
    ]
    assert last_user_text(messages) == "Question: Capital of the UK?\nA) Paris\nB) London\nAnswer:"


def test_render_messages_labels_turns_and_no_system():
    definition = {
        "system_prompt": "",
        "prompt_template": "Tweet: {input}\nReply with one of: {labels}.",
        "scorer_config": {"labels": ["positive", "negative", "neutral"]},
    }
    item = {
        "input": "I love {choices} in my {input}",
        "turns": [
            {"role": "user", "content": "Remember: apple, key."},
            {"role": "assistant", "content": "OK."},
        ],
    }
    messages = render_messages(definition, item)
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    # Placeholders inside item text are not re-expanded.
    assert messages[-1]["content"] == (
        "Tweet: I love {choices} in my {input}\nReply with one of: positive, negative, neutral."
    )
    assert last_user_text(messages).startswith("Tweet:")


def test_render_messages_defaults_and_empty_trailing_prompt():
    assert render_messages({}, {"input": "Hello"}) == [{"role": "user", "content": "Hello"}]
    scripted = render_messages({}, {"input": "", "turns": [{"role": "user", "content": "Hi"}]})
    assert scripted == [{"role": "user", "content": "Hi"}]
    assert last_user_text([]) == ""


def test_render_messages_perturbation_is_deterministic_and_spares_template():
    item = {"input": "Which planet is closest to the sun in our solar system?",
            "choices": ["Mercury", "Venus"]}
    first = render_messages(MCQ_DEFINITION, item, perturbation="typos", seed=7)
    second = render_messages(MCQ_DEFINITION, item, perturbation="typos", seed=7)
    assert first == second
    content = first[-1]["content"]
    assert content.startswith("Question: ") and content.endswith("\nAnswer:")
    assert "\nA) " in content and "\nB) " in content
    assert render_messages(MCQ_DEFINITION, item, perturbation="none") == render_messages(MCQ_DEFINITION, item)


# ---------------------------------------------------------------------------
# Sampling
# ---------------------------------------------------------------------------


def make_pool():
    items = []
    for index in range(60):
        category = "health" if index < 30 else ("law" if index < 50 else "science")
        items.append({"external_id": f"q{index:03d}", "metadata": {"category": category}})
    return items


def test_sampling_is_deterministic_and_keeps_file_order():
    pool = make_pool()
    first = select_items(pool, 20, stratify_by=["category"], group_by=None, seed=42)
    second = select_items(pool, 20, stratify_by=["category"], group_by=None, seed=42)
    assert first == second
    assert len(first) == 20
    order = [item["external_id"] for item in pool]
    assert first == sorted(first, key=order.index)
    assert select_items(pool, 20, stratify_by=["category"], group_by=None, seed=43) != first


def test_sampling_is_proportional_across_strata():
    pool = make_pool()
    chosen = set(select_items(pool, 12, stratify_by=["category"], group_by=None, seed=1))
    by_category = {}
    for item in pool:
        if item["external_id"] in chosen:
            by_category[item["metadata"]["category"]] = by_category.get(item["metadata"]["category"], 0) + 1
    assert by_category == {"health": 6, "law": 4, "science": 2}


def test_sampling_small_strata_still_get_represented():
    pool = [{"external_id": f"a{i}", "metadata": {"k": "big"}} for i in range(95)]
    pool += [{"external_id": f"b{i}", "metadata": {"k": "small"}} for i in range(5)]
    chosen = select_items(pool, 10, stratify_by=["k"], group_by=None, seed=3)
    assert len(chosen) == 10
    assert any(external_id.startswith("b") for external_id in chosen)


def test_sampling_keeps_groups_whole():
    pool = []
    for group in range(20):
        for order in range(3):
            pool.append({
                "external_id": f"g{group}-o{order}",
                "metadata": {"pair": group, "context": "ambig" if group % 2 else "disambig"},
            })
    chosen = select_items(pool, 20, stratify_by=["context"], group_by="pair", seed=42)
    assert len(chosen) == 18  # six whole groups of three, never above n
    groups = {}
    for external_id in chosen:
        groups.setdefault(external_id.split("-")[0], []).append(external_id)
    assert all(len(members) == 3 for members in groups.values())
    contexts = {int(name[1:]) % 2 for name in groups}
    assert contexts == {0, 1}


def test_sampling_n_bigger_than_pool_and_edge_cases():
    pool = make_pool()
    assert select_items(pool, 500, stratify_by=["category"], group_by=None, seed=1) == [
        item["external_id"] for item in pool
    ]
    assert select_items(pool, 0, stratify_by=[], group_by=None, seed=1) == []
    assert select_items([], 5, stratify_by=[], group_by=None, seed=1) == []
    huge_group = [{"external_id": f"x{i}", "metadata": {"block": 1}} for i in range(30)]
    other = [{"external_id": "y", "metadata": {"block": 2}}]
    assert select_items(huge_group, 10, stratify_by=[], group_by="block", seed=1) == [
        f"x{i}" for i in range(30)
    ]
    # A group that fits is preferred over one that does not.
    assert select_items(huge_group + other, 10, stratify_by=[], group_by="block", seed=1) == ["y"]


def test_sampling_without_strata_and_items_with_id_key():
    pool = [{"id": f"i{n}", "metadata": {}} for n in range(10)]
    chosen = select_items(pool, 4, stratify_by=[], group_by=None, seed=9)
    assert len(chosen) == 4 and len(set(chosen)) == 4
    assert all(external_id.startswith("i") for external_id in chosen)


# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("num_predict", "first_call", "thinking", "expected"),
    [
        (64, False, False, 21.4),
        (64, True, False, 51.4),
        (64, False, True, 141.4),
        (4096, True, True, 574.6),
        (10_000, False, False, 600.0),
        (10_000, True, True, 720.0),
    ],
)
def test_call_timeout(num_predict, first_call, thinking, expected):
    assert call_timeout(num_predict, first_call, thinking) == pytest.approx(expected)


def test_call_timeout_grows_with_prompt_length():
    short = call_timeout(64, False, False)
    long = call_timeout(64, False, False, prompt_chars=26_000)
    assert long - short == pytest.approx(65.0)


def test_call_timeout_grows_on_each_retry_and_is_capped():
    first = call_timeout(64, False, False, attempt=1)
    assert call_timeout(64, False, False, attempt=2) == pytest.approx(first * 1.5)
    assert call_timeout(64, False, False, attempt=3) == pytest.approx(first * 2.25)
    assert call_timeout(10_000, True, True, prompt_chars=200_000, attempt=3) == 900.0


# ---------------------------------------------------------------------------
# Runner helpers
# ---------------------------------------------------------------------------


def test_repeat_params_offsets_the_seed_per_repetition():
    from app.engine.runner import repeat_params

    params = {"seed": 42, "temperature": 0.7}
    assert repeat_params(params, 0) == params
    assert repeat_params(params, 2) == {"seed": 44, "temperature": 0.7}
    assert params["seed"] == 42
    assert repeat_params({"temperature": 0}, 3) == {"temperature": 0}


@pytest.mark.parametrize(
    ("supports", "requested", "expected"),
    [
        (True, True, True),
        (True, False, False),
        (True, None, False),
        (False, True, None),
        (False, False, None),
        (None, False, False),
        (None, True, True),
    ],
)
def test_resolve_think(supports, requested, expected):
    from app.engine.runner import resolve_think

    assert resolve_think(supports, requested) is expected


def test_thinking_unsupported_detects_only_permanent_think_errors():
    from app.engine.runner import thinking_unsupported
    from app.ollama import OllamaPermanentError, OllamaTransientError

    assert thinking_unsupported(
        OllamaPermanentError('Ollama returned HTTP 400: "tiny:1b" does not support thinking')
    )
    assert not thinking_unsupported(OllamaPermanentError("Ollama returned HTTP 400: bad."))
    assert not thinking_unsupported(OllamaTransientError("thinking took too long"))
