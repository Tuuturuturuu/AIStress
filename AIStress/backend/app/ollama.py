import ipaddress
import json
import socket
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class OllamaUnavailableError(RuntimeError):
    pass


def validate_ollama_base_url(value: str) -> str:
    value = value.strip().rstrip("/")
    parsed = urlparse(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise OllamaUnavailableError(
            "The Ollama URL must be an HTTP(S) address without credentials or query parameters."
        )

    try:
        addresses = {ipaddress.ip_address(parsed.hostname)}
    except ValueError:
        if parsed.hostname.casefold() == "localhost":
            addresses = {ipaddress.ip_address("127.0.0.1")}
        else:
            try:
                addresses = {
                    ipaddress.ip_address(result[4][0])
                    for result in socket.getaddrinfo(parsed.hostname, parsed.port or 11434)
                }
            except (OSError, ValueError) as exc:
                raise OllamaUnavailableError(
                    "The Ollama host could not be resolved."
                ) from exc

    if not addresses or any(
        not (address.is_private or address.is_loopback or address.is_link_local)
        for address in addresses
    ):
        raise OllamaUnavailableError(
            "The Ollama URL must point to a local or private network host."
        )
    return value


def ollama_request(
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    base_url: str,
    timeout: float = 8,
) -> dict[str, Any]:
    validated_base_url = validate_ollama_base_url(base_url)
    url = f"{validated_base_url}{path}"
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise OllamaUnavailableError("Could not reach the Ollama server.") from exc
    if not isinstance(result, dict):
        raise OllamaUnavailableError("Ollama returned an invalid response.")
    return result


def ollama_models(*, base_url: str) -> list[dict[str, Any]]:
    response = ollama_request("/api/tags", base_url=base_url)
    items = response.get("models")
    if not isinstance(items, list):
        raise OllamaUnavailableError("Ollama returned an invalid model list.")
    return [item for item in items if isinstance(item, dict)]


def ollama_model_details(name: str, *, base_url: str) -> dict[str, Any]:
    return ollama_request("/api/show", {"model": name}, base_url=base_url)


def ollama_generate(
    name: str,
    prompt: str,
    *,
    base_url: str,
    num_predict: int = 8,
) -> dict[str, Any]:
    return ollama_request(
        "/api/generate",
        {
            "model": name,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "options": {"num_predict": num_predict, "temperature": 0},
        },
        base_url=base_url,
        timeout=120,
    )


# ---------------------------------------------------------------------------
# Evaluation-engine client (M4). The helpers above are kept unchanged because
# the model-management endpoints and their tests rely on them.
# ---------------------------------------------------------------------------

ERROR_KIND_TRANSIENT = "TRANSIENT"
ERROR_KIND_PERMANENT = "PERMANENT"
ERROR_KIND_TIMEOUT = "TIMEOUT"

_TRANSIENT_HTTP_STATUSES = {408, 425, 429}
#: Rate-limit / overload answers (HTTP 429 Too Many Requests, 503 Service
#: Unavailable, e.g. Ollama's "server busy" when OLLAMA_MAX_QUEUE is full or a
#: proxy in front of it). Transient; the worker honours ``Retry-After``.
RATE_LIMIT_HTTP_STATUSES = {429, 503}
#: Upper bound for a ``Retry-After`` wait, in seconds.
MAX_RETRY_AFTER_SECONDS = 60.0
# Ollama answers HTTP 500 when the model cannot fit in memory; retrying the
# same request cannot help, so it is permanent.
_PERMANENT_SERVER_ERRORS = ("requires more system memory",)
_METRIC_KEYS = (
    "total_duration",
    "load_duration",
    "prompt_eval_count",
    "prompt_eval_duration",
    "eval_count",
    "eval_duration",
)


class OllamaError(OllamaUnavailableError):
    """Classified Ollama failure. ``kind`` is TRANSIENT, PERMANENT or TIMEOUT."""

    kind = ERROR_KIND_TRANSIENT

    def __init__(
        self,
        message: str,
        *,
        kind: str | None = None,
        status: int | None = None,
        body: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        if kind is not None:
            self.kind = kind
        self.status = status
        self.body = body
        #: Seconds the server asked us to wait (``Retry-After``), capped.
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.kind != ERROR_KIND_PERMANENT

    @property
    def rate_limited(self) -> bool:
        """HTTP 429/503: the server is overloaded or limiting requests."""
        return self.status in RATE_LIMIT_HTTP_STATUSES


class OllamaTransientError(OllamaError):
    kind = ERROR_KIND_TRANSIENT


class OllamaTimeoutError(OllamaTransientError):
    kind = ERROR_KIND_TIMEOUT


class OllamaPermanentError(OllamaError):
    kind = ERROR_KIND_PERMANENT


def _is_timeout(exc: BaseException | None) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    return isinstance(exc, OSError) and "timed out" in str(exc).casefold()


def parse_retry_after(value: Any, *, now: datetime | None = None) -> float | None:
    """Seconds from a ``Retry-After`` header (delta-seconds or HTTP date),
    capped at ``MAX_RETRY_AFTER_SECONDS``; ``None`` when absent or invalid."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
        if moment is None:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = (moment - (now or datetime.now(timezone.utc))).total_seconds()
    if seconds != seconds:  # NaN
        return None
    return round(min(MAX_RETRY_AFTER_SECONDS, max(0.0, seconds)), 3)


def _http_error_message(body: str) -> str:
    try:
        parsed = json.loads(body)
    except (json.JSONDecodeError, ValueError):
        parsed = None
    if isinstance(parsed, dict) and isinstance(parsed.get("error"), str):
        return parsed["error"].strip()
    return body.strip()[:500]


def _timeout_message(timeout: float) -> str:
    return (
        f"The request to Ollama timed out: the model did not answer within {timeout:.0f} s."
    )


def _engine_request(
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    base_url: str,
    timeout: float = 10,
) -> Any:
    try:
        validated_base_url = validate_ollama_base_url(base_url)
    except OllamaUnavailableError as exc:
        kind = (
            ERROR_KIND_TRANSIENT
            if "could not be resolved" in str(exc)
            else ERROR_KIND_PERMANENT
        )
        error_class = OllamaTransientError if kind == ERROR_KIND_TRANSIENT else OllamaPermanentError
        raise error_class(str(exc)) from exc

    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    request = Request(f"{validated_base_url}{path}", data=data, headers=headers)

    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - the body is best effort only
            body = ""
        detail = _http_error_message(body) or (exc.reason if isinstance(exc.reason, str) else "")
        message = f"Ollama returned HTTP {exc.code}" + (f": {detail}" if detail else ".")
        headers = getattr(exc, "headers", None)
        retry_after = parse_retry_after(headers.get("Retry-After") if headers else None)
        if exc.code in RATE_LIMIT_HTTP_STATUSES:
            message += (
                " The server is busy or limiting requests; the item will be retried"
                + (f" after {retry_after:g} s." if retry_after is not None else ".")
            )
        if exc.code >= 500 and any(
            fragment in detail.casefold() for fragment in _PERMANENT_SERVER_ERRORS
        ):
            raise OllamaPermanentError(message, status=exc.code, body=body) from exc
        if exc.code >= 500 or exc.code in _TRANSIENT_HTTP_STATUSES:
            raise OllamaTransientError(
                message, status=exc.code, body=body, retry_after=retry_after
            ) from exc
        raise OllamaPermanentError(message, status=exc.code, body=body) from exc
    except URLError as exc:
        if _is_timeout(exc.reason):
            raise OllamaTimeoutError(_timeout_message(timeout)) from exc
        raise OllamaTransientError(
            f"Could not reach the Ollama server at {validated_base_url}: {exc.reason}. "
            "Check that Ollama is running."
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise OllamaTimeoutError(_timeout_message(timeout)) from exc
    except OSError as exc:
        if _is_timeout(exc):
            raise OllamaTimeoutError(_timeout_message(timeout)) from exc
        raise OllamaTransientError(
            f"Could not reach the Ollama server at {validated_base_url}: {exc}. "
            "Check that Ollama is running."
        ) from exc

    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError) as exc:
        raise OllamaTransientError(
            "Ollama returned a response that is not valid JSON.",
            body=raw[:500].decode("utf-8", errors="replace") if isinstance(raw, bytes) else None,
        ) from exc


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def chat(
    model: str,
    messages: list[dict[str, Any]],
    *,
    base_url: str,
    options: dict[str, Any] | None = None,
    think: bool | None = None,
    keep_alive: str | int = "10m",
    timeout: float = 120,
) -> dict[str, Any]:
    """Send a non-streaming chat request and return content, thinking and metrics."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": dict(options or {}),
        "keep_alive": keep_alive,
    }
    if think is not None:
        payload["think"] = think
    result = _engine_request("/api/chat", payload, base_url=base_url, timeout=timeout)
    if not isinstance(result, dict):
        raise OllamaPermanentError("Ollama returned an invalid chat response.")
    if isinstance(result.get("error"), str):
        raise OllamaPermanentError(f"Ollama returned an error: {result['error']}")
    message = result.get("message")
    if not isinstance(message, dict) or not isinstance(message.get("content", ""), str):
        raise OllamaPermanentError("Ollama returned a chat response without a message.")
    thinking = message.get("thinking")
    return {
        "content": message.get("content") or "",
        "thinking": thinking if isinstance(thinking, str) else "",
        "done_reason": result.get("done_reason") if isinstance(result.get("done_reason"), str) else None,
        "metrics": {key: _int_or_none(result.get(key)) for key in _METRIC_KEYS},
    }


def show(name: str, *, base_url: str, timeout: float = 15) -> dict[str, Any]:
    result = _engine_request("/api/show", {"model": name}, base_url=base_url, timeout=timeout)
    if not isinstance(result, dict):
        raise OllamaPermanentError("Ollama returned invalid model details.")
    return result


def version(*, base_url: str, timeout: float = 10) -> str:
    result = _engine_request("/api/version", base_url=base_url, timeout=timeout)
    if not isinstance(result, dict) or not isinstance(result.get("version"), str):
        raise OllamaPermanentError("Ollama returned an invalid version response.")
    return result["version"]


def list_tags(*, base_url: str, timeout: float = 10) -> list[dict[str, Any]]:
    result = _engine_request("/api/tags", base_url=base_url, timeout=timeout)
    items = result.get("models") if isinstance(result, dict) else None
    if not isinstance(items, list):
        raise OllamaPermanentError("Ollama returned an invalid model list.")
    return [item for item in items if isinstance(item, dict)]


def unload(model: str, *, base_url: str, timeout: float = 30) -> None:
    """Ask Ollama to evict the model from memory (keep_alive 0)."""
    _engine_request(
        "/api/generate",
        {"model": model, "keep_alive": 0},
        base_url=base_url,
        timeout=timeout,
    )
