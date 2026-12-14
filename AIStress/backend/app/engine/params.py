"""Generation parameters accepted by catalog tests and evaluation runs."""

from typing import Any

PARAM_SCHEMA: dict[str, dict[str, Any]] = {
    "temperature": {"type": float, "min": 0.0, "max": 2.0},
    "seed": {"type": int, "min": 0, "max": None},
    "num_ctx": {"type": int, "min": 512, "max": 32768},
    "num_predict": {"type": int, "min": 1, "max": 4096},
    "think": {"type": bool},
    "repetitions": {"type": int, "min": 1, "max": 5},
}

DEFAULT_PARAMS: dict[str, Any] = {
    "temperature": 0.0,
    "seed": 42,
    "num_ctx": 4096,
    "num_predict": 64,
    "think": False,
    "repetitions": 1,
}


def _range_message(name: str, minimum: Any, maximum: Any) -> str:
    if maximum is None:
        return f"Parameter {name} must be at least {minimum}."
    return f"Parameter {name} must be between {minimum} and {maximum}."


def _validate_value(name: str, value: Any) -> Any:
    spec = PARAM_SCHEMA[name]
    expected = spec["type"]
    if expected is bool:
        if not isinstance(value, bool):
            raise ValueError(f"Parameter {name} must be true or false.")
        return value
    if isinstance(value, bool):
        raise ValueError(f"Parameter {name} must be a number.")
    if expected is int:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if not isinstance(value, int):
            raise ValueError(f"Parameter {name} must be a whole number.")
    else:
        if not isinstance(value, (int, float)):
            raise ValueError(f"Parameter {name} must be a number.")
        value = float(value)
    minimum, maximum = spec["min"], spec["max"]
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(_range_message(name, minimum, maximum))
    return value


def validate_params(values: dict | None) -> dict:
    """Return a normalized copy of ``values`` or raise ``ValueError``.

    Unknown keys are rejected; ``None`` is treated as an empty dict.
    """
    if values is None:
        return {}
    if not isinstance(values, dict):
        raise ValueError("Parameters must be an object.")
    cleaned: dict[str, Any] = {}
    for name, value in values.items():
        if name not in PARAM_SCHEMA:
            raise ValueError(f"Unknown parameter: {name}.")
        cleaned[name] = _validate_value(name, value)
    return cleaned


def resolve_params(
    definition_defaults: dict | None,
    admin_overrides: dict | None,
    run_overrides: dict | None = None,
) -> dict:
    """Merge built-in defaults < test defaults < admin overrides < run overrides."""
    resolved = dict(DEFAULT_PARAMS)
    resolved.update(validate_params(definition_defaults))
    resolved.update(validate_params(admin_overrides))
    resolved.update(validate_params(run_overrides))
    return resolved
