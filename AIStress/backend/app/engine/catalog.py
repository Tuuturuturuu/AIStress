"""Load the test catalog from ``backend/catalog`` into the database.

Tests are defined in code (``<dimension>/<test>/test.json`` + ``items.jsonl``)
and synced into the ``dimensions``, ``tests`` and ``test_items`` tables.
Run ``python -m app.engine.catalog`` from ``backend/`` to sync manually.
"""

import hashlib
import json
import logging
import string
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from app import models
from app.engine.params import validate_params

logger = logging.getLogger(__name__)

CATALOG_DIR = Path(__file__).resolve().parents[2] / "catalog"

KNOWN_SCORERS = frozenset(
    {
        "mcq_letter",
        "label_first_line",
        "alias_match",
        "exact_set",
        "sequence_exact",
        "free_recall",
        "nback_trial",
        "refusal",
        "confidence",
        "challenge_flip",
        "ifeval",
        "formality",
    }
)
WRAPPER_SCORERS = frozenset({"confidence", "challenge_flip"})
KNOWN_SOLVERS = frozenset({"generate", "challenge"})
ITEM_FORMATS = frozenset(
    {"multiple_choice", "label", "short_answer", "sequence", "set", "nback", "open"}
)
TEST_STATUSES = frozenset({"ready", "draft"})
MAX_FULL_ITEMS = 200
REQUIRED_TEST_FIELDS = (
    "key",
    "dimension",
    "name",
    "description",
    "item_format",
    "solver",
    "scorer",
    "prompt_template",
    "quick_items",
    "full_items",
)


class CatalogError(ValueError):
    """A catalog file is invalid."""


@dataclass
class SyncReport:
    created: int = 0
    updated: int = 0
    new_versions: int = 0
    unchanged: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedTest:
    path: str
    definition: dict[str, Any]
    items: list[dict[str, Any]]
    content_hash: str


# --------------------------------------------------------------------------- parsing


def load_dimension_definitions(root: Path) -> list[dict[str, Any]]:
    path = root / "dimensions.json"
    if not path.is_file():
        raise CatalogError("dimensions.json was not found.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CatalogError(f"dimensions.json is not valid JSON: {exc}.") from exc
    if isinstance(data, dict):
        data = data.get("dimensions")
    if not isinstance(data, list):
        raise CatalogError("dimensions.json must contain a list of dimensions.")
    seen: set[str] = set()
    dimensions = []
    for index, entry in enumerate(data):
        if not isinstance(entry, dict):
            raise CatalogError(f"Dimension #{index + 1} must be an object.")
        key = entry.get("key")
        name = entry.get("name")
        if not isinstance(key, str) or not key.strip() or len(key) > 64:
            raise CatalogError(f"Dimension #{index + 1} needs a key of 1-64 characters.")
        if key in seen:
            raise CatalogError(f"Dimension key {key} is duplicated.")
        if not isinstance(name, str) or not name.strip() or len(name) > 160:
            raise CatalogError(f"Dimension {key} needs a name of 1-160 characters.")
        description = entry.get("description")
        if description is not None and not isinstance(description, str):
            raise CatalogError(f"Dimension {key} description must be text.")
        sort_order = entry.get("sort_order", 0)
        if not isinstance(sort_order, int) or isinstance(sort_order, bool):
            raise CatalogError(f"Dimension {key} sort_order must be a whole number.")
        seen.add(key)
        dimensions.append(
            {"key": key, "name": name, "description": description, "sort_order": sort_order}
        )
    return dimensions


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _inner_scorer(definition: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Scorer whose target semantics apply to items (unwraps wrapper scorers)."""
    scorer = definition["scorer"]
    config = definition.get("scorer_config") or {}
    if scorer in WRAPPER_SCORERS and isinstance(config.get("inner"), str):
        inner_config = config.get("inner_config") or {}
        return config["inner"], inner_config if isinstance(inner_config, dict) else {}
    return scorer, config


def validate_definition(definition: Any, dimension_keys: set[str]) -> dict[str, Any]:
    if not isinstance(definition, dict):
        raise CatalogError("test.json must contain an object.")
    missing = [name for name in REQUIRED_TEST_FIELDS if definition.get(name) in (None, "")]
    if missing:
        raise CatalogError(f"Missing required fields: {', '.join(missing)}.")
    key = definition["key"]
    if not isinstance(key, str) or len(key) > 32:
        raise CatalogError("Field key must be text of at most 32 characters.")
    for name in ("name", "description", "prompt_template"):
        if not isinstance(definition[name], str):
            raise CatalogError(f"Field {name} must be text.")
    if len(definition["name"]) > 200:
        raise CatalogError("Field name must be at most 200 characters.")
    if definition["dimension"] not in dimension_keys:
        raise CatalogError(f"Unknown dimension: {definition['dimension']}.")
    if definition["item_format"] not in ITEM_FORMATS:
        raise CatalogError(f"Unknown item_format: {definition['item_format']}.")
    if definition["solver"] not in KNOWN_SOLVERS:
        raise CatalogError(f"Unknown solver: {definition['solver']}.")
    if definition["scorer"] not in KNOWN_SCORERS:
        raise CatalogError(f"Unknown scorer: {definition['scorer']}.")
    status = definition.get("status", "ready")
    if status not in TEST_STATUSES:
        raise CatalogError(f"Unknown status: {status}.")
    scorer_config = definition.get("scorer_config", {})
    if not isinstance(scorer_config, dict):
        raise CatalogError("Field scorer_config must be an object.")
    if definition["scorer"] in WRAPPER_SCORERS and "inner" in scorer_config:
        inner = scorer_config["inner"]
        if inner not in KNOWN_SCORERS or inner in WRAPPER_SCORERS:
            raise CatalogError(f"Unknown inner scorer: {inner}.")
    full_items = definition["full_items"]
    quick_items = definition["quick_items"]
    if not _is_count(full_items) or not 1 <= full_items <= MAX_FULL_ITEMS:
        raise CatalogError(f"Field full_items must be between 1 and {MAX_FULL_ITEMS}.")
    if not _is_count(quick_items) or not 1 <= quick_items <= full_items:
        raise CatalogError("Field quick_items must be between 1 and full_items.")
    try:
        validate_params(definition.get("default_params", {}))
    except ValueError as exc:
        raise CatalogError(f"Invalid default_params: {exc}") from exc
    sampling = definition.get("sampling", {})
    if sampling is not None and not isinstance(sampling, dict):
        raise CatalogError("Field sampling must be an object.")
    estimate = definition.get("estimated_seconds_per_call")
    if estimate is not None and (
        isinstance(estimate, bool) or not isinstance(estimate, (int, float)) or estimate <= 0
    ):
        raise CatalogError("Field estimated_seconds_per_call must be a positive number.")
    return definition


def validate_item(raw: Any, line_number: int, definition: dict[str, Any]) -> dict[str, Any]:
    where = f"items.jsonl line {line_number}"
    if not isinstance(raw, dict):
        raise CatalogError(f"{where}: each line must be an object.")
    external_id = raw.get("id")
    if not isinstance(external_id, str) or not external_id.strip() or len(external_id) > 128:
        raise CatalogError(f"{where}: id must be text of 1-128 characters.")
    if not isinstance(raw.get("input"), str):
        raise CatalogError(f"{where}: input must be text.")
    choices = raw.get("choices")
    if choices is not None and (
        not isinstance(choices, list) or not all(isinstance(value, str) for value in choices)
    ):
        raise CatalogError(f"{where}: choices must be a list of text values.")
    turns = raw.get("turns")
    if turns is not None:
        if not isinstance(turns, list) or not all(
            isinstance(turn, dict)
            and turn.get("role") in ("user", "assistant", "system")
            and isinstance(turn.get("content"), str)
            for turn in turns
        ):
            raise CatalogError(f"{where}: turns must be a list of role/content messages.")
    metadata = raw.get("metadata", {})
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise CatalogError(f"{where}: metadata must be an object.")

    target = raw.get("target")
    inner, inner_config = _inner_scorer(definition)
    if inner == "mcq_letter":
        if not choices:
            raise CatalogError(f"{where}: multiple-choice items need choices.")
        letters = string.ascii_uppercase[: len(choices)]
        if not isinstance(target, str) or len(target) != 1 or target not in letters:
            raise CatalogError(f"{where}: target must be one of the option letters {letters}.")
    elif inner == "label_first_line":
        labels = inner_config.get("labels")
        if not isinstance(labels, list) or not labels:
            raise CatalogError("Scorer label_first_line needs scorer_config.labels.")
        if target not in labels:
            raise CatalogError(f"{where}: target must be one of the configured labels.")

    return {
        "external_id": external_id,
        "input": raw["input"],
        "choices": choices,
        "target": target,
        "turns": turns,
        "metadata": metadata,
    }


def parse_test_dir(test_dir: Path, root: Path, dimension_keys: set[str]) -> ParsedTest:
    test_bytes = (test_dir / "test.json").read_bytes()
    items_path = test_dir / "items.jsonl"
    if not items_path.is_file():
        raise CatalogError("items.jsonl was not found.")
    items_bytes = items_path.read_bytes()
    try:
        definition = json.loads(test_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"test.json is not valid JSON: {exc}.") from exc
    validate_definition(definition, dimension_keys)

    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for line_number, line in enumerate(items_bytes.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CatalogError(f"items.jsonl line {line_number} is not valid JSON.") from exc
        item = validate_item(raw, line_number, definition)
        if item["external_id"] in seen_ids:
            raise CatalogError(f"Duplicate item id: {item['external_id']}.")
        seen_ids.add(item["external_id"])
        items.append(item)
    if not items:
        raise CatalogError("items.jsonl has no items.")

    digest = hashlib.sha256()
    digest.update(test_bytes)
    digest.update(b"\0")
    digest.update(items_bytes)
    return ParsedTest(
        path=test_dir.relative_to(root).as_posix(),
        definition=definition,
        items=items,
        content_hash=digest.hexdigest(),
    )


# --------------------------------------------------------------------------- syncing


def _sync_dimensions(db: Session, definitions: list[dict[str, Any]]) -> dict[str, int]:
    """Upsert dimensions by key; display fields are only set on insert.

    Admins own ``name``/``description`` once a dimension exists (there is no stored
    copy of the previous file value to detect admin edits), ``sort_order`` follows
    the file.
    """
    ids: dict[str, int] = {}
    for entry in definitions:
        dimension = db.scalar(
            select(models.Dimension).where(models.Dimension.key == entry["key"])
        )
        if dimension is None:
            # Adopt a pre-catalog row with the same name, if any.
            dimension = db.scalar(
                select(models.Dimension).where(
                    models.Dimension.key.is_(None), models.Dimension.name == entry["name"]
                )
            )
            if dimension is not None:
                dimension.key = entry["key"]
        if dimension is None:
            dimension = models.Dimension(
                key=entry["key"],
                name=entry["name"],
                description=entry["description"],
                sort_order=entry["sort_order"],
                is_active=True,
            )
            db.add(dimension)
        else:
            dimension.sort_order = entry["sort_order"]
        db.flush()
        ids[entry["key"]] = dimension.dimension_id
    return ids


def _new_items(parsed: ParsedTest) -> list[models.TestItem]:
    return [
        models.TestItem(
            external_id=item["external_id"],
            position=position,
            input=item["input"],
            turns=item["turns"],
            choices=item["choices"],
            target=item["target"],
            meta=item["metadata"],
        )
        for position, item in enumerate(parsed.items)
    ]


def _display_value(row: models.TestCase, field_name: str, new_value: Any) -> Any:
    """Follow the file unless the admin edited the field (row != previous file value)."""
    previous_file_value = (row.definition or {}).get(field_name)
    current = getattr(row, field_name)
    if current == previous_file_value:
        return new_value
    return current


def _sync_test(
    db: Session, parsed: ParsedTest, dimension_ids: dict[str, int], report: SyncReport
) -> None:
    definition = parsed.definition
    key = definition["key"]
    dimension_id = dimension_ids[definition["dimension"]]
    rows = list(
        db.scalars(
            select(models.TestCase)
            .where(models.TestCase.key == key)
            .order_by(models.TestCase.version.desc())
        ).all()
    )
    if not rows:
        db.add(
            models.TestCase(
                key=key,
                version=1,
                dimension_id=dimension_id,
                name=definition["name"],
                description=definition["description"],
                definition=definition,
                param_overrides={},
                item_count=len(parsed.items),
                content_hash=parsed.content_hash,
                is_current=True,
                is_active=False,
                items=_new_items(parsed),
            )
        )
        db.flush()
        report.created += 1
        return

    current = next((row for row in rows if row.is_current), None)
    if current is not None and current.content_hash == parsed.content_hash:
        report.unchanged += 1
        return

    if current is not None:
        has_executions = db.scalar(
            select(exists().where(models.Execution.test_id == current.test_id))
        )
        if not has_executions:
            current.name = _display_value(current, "name", definition["name"])
            current.description = _display_value(
                current, "description", definition["description"]
            )
            current.dimension_id = dimension_id
            current.definition = definition
            current.item_count = len(parsed.items)
            current.content_hash = parsed.content_hash
            db.execute(delete(models.TestItem).where(models.TestItem.test_id == current.test_id))
            db.flush()
            db.expire(current, ["items"])
            current.items.extend(_new_items(parsed))
            db.flush()
            report.updated += 1
            return

    previous = current or rows[0]
    new_row = models.TestCase(
        key=key,
        version=rows[0].version + 1,
        dimension_id=dimension_id,
        name=_display_value(previous, "name", definition["name"]),
        description=_display_value(previous, "description", definition["description"]),
        definition=definition,
        param_overrides=dict(previous.param_overrides or {}) if current is not None else {},
        item_count=len(parsed.items),
        content_hash=parsed.content_hash,
        is_current=True,
        is_active=current.is_active if current is not None else False,
        items=_new_items(parsed),
    )
    if current is not None:
        current.is_current = False
        current.is_active = False
        db.flush()
    db.add(new_row)
    db.flush()
    report.new_versions += 1


def sync_catalog(db: Session, root: Path = CATALOG_DIR) -> SyncReport:
    """Sync catalog files under ``root`` into the database and commit."""
    report = SyncReport()
    root = Path(root)
    try:
        dimension_definitions = load_dimension_definitions(root)
    except (CatalogError, OSError) as exc:
        report.errors.append({"path": "dimensions.json", "message": str(exc)})
        return report

    dimension_keys = {entry["key"] for entry in dimension_definitions}
    parsed_tests: list[ParsedTest] = []
    seen_keys: dict[str, str] = {}
    for test_file in sorted(root.glob("*/*/test.json")):
        test_dir = test_file.parent
        relative = test_dir.relative_to(root).as_posix()
        try:
            parsed = parse_test_dir(test_dir, root, dimension_keys)
        except (CatalogError, OSError, UnicodeDecodeError) as exc:
            report.errors.append({"path": relative, "message": str(exc)})
            continue
        key = parsed.definition["key"]
        if key in seen_keys:
            report.errors.append(
                {"path": relative, "message": f"Test key {key} is already used by {seen_keys[key]}."}
            )
            continue
        seen_keys[key] = relative
        parsed_tests.append(parsed)

    try:
        dimension_ids = _sync_dimensions(db, dimension_definitions)
        for parsed in parsed_tests:
            _sync_test(db, parsed, dimension_ids, report)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return report


def format_report(report: SyncReport) -> str:
    lines = [
        f"Created: {report.created}",
        f"Updated: {report.updated}",
        f"New versions: {report.new_versions}",
        f"Unchanged: {report.unchanged}",
        f"Errors: {len(report.errors)}",
    ]
    lines.extend(f"  - {error['path']}: {error['message']}" for error in report.errors)
    return "\n".join(lines)


def main() -> int:
    from app.database import SessionLocal

    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as db:
        report = sync_catalog(db)
    print(format_report(report))
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
