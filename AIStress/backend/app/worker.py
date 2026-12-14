"""Evaluation worker entry point: ``python -m app.worker`` (run from ``backend/``).

Uses the same environment as the API. If ``backend/.env`` exists and
python-dotenv is installed (it comes with ``uvicorn[standard]``), the file is
loaded without overriding variables that are already set.
"""

import logging
import sys
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def _load_env_file() -> None:
    if not ENV_FILE.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ENV_FILE, override=False)


def run() -> int:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    _load_env_file()
    # Imported after the environment is loaded: app.database reads DATABASE_URL on import.
    from app.engine.worker import main

    return main()


if __name__ == "__main__":
    sys.exit(run())
