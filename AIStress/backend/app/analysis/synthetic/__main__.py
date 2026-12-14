"""CLI: write or purge synthetic evaluations (contract §13).

    python -m app.analysis.synthetic --user-email you@example.com \\
        --profiles biased_old,overconfident --mode full --seed 7 --confirm
    python -m app.analysis.synthetic --purge --confirm
    python -m app.analysis.synthetic --list-profiles

The target database is ``--database-url``, else the ``DATABASE_URL`` environment
variable, else the backend default. Nothing is written without ``--confirm``,
and the main development database (named ``aistress``) is refused unless
``--allow-main-db`` is also given.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

MAIN_DB_NAME = "aistress"


def _default_url() -> str:
    from app import database  # noqa: PLC0415 - only for its default URL

    return database.DATABASE_URL


def resolve_database_url(explicit: str | None) -> str:
    return explicit or os.environ.get("DATABASE_URL") or _default_url()


def is_main_database(url: str) -> bool:
    name = make_url(url).database or ""
    return name == MAIN_DB_NAME


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.analysis.synthetic",
        description="Create (or purge) synthetic evaluations scored by the real scorers.",
    )
    parser.add_argument("--user-email", help="Owner of the synthetic evaluations.")
    parser.add_argument("--profiles", help="1-4 comma-separated profile names (see --list-profiles).")
    parser.add_argument("--mode", choices=("quick", "full"), default="quick")
    parser.add_argument("--seed", type=int, default=0, help="Seed of the simulated answers.")
    parser.add_argument("--tests", help="Comma-separated test keys (default: every synced test).")
    parser.add_argument("--name", help="Evaluation name (prefixed with [Synthetic]).")
    parser.add_argument("--database-url", help="Target database (default: DATABASE_URL).")
    parser.add_argument("--sync-catalog", action="store_true",
                        help="Sync the catalog files into the database first.")
    parser.add_argument("--purge", action="store_true",
                        help="Delete every synthetic evaluation and synthetic model.")
    parser.add_argument("--list-profiles", action="store_true", help="List the profiles and exit.")
    parser.add_argument("--confirm", action="store_true", help="Required to write to the database.")
    parser.add_argument("--allow-main-db", action="store_true",
                        help=f"Allow writing to the main database named '{MAIN_DB_NAME}'.")
    return parser


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.list_profiles:
        from app.analysis.synthetic.profiles import list_profiles  # noqa: PLC0415

        for name, description in list_profiles():
            print(f"{name:24} {description}")
        return 0

    if not args.purge and (not args.user_email or not args.profiles):
        print("Error: --user-email and --profiles are required (or use --purge).", file=sys.stderr)
        return 2
    if not args.confirm:
        print("Error: this command writes to the database; add --confirm to proceed.",
              file=sys.stderr)
        return 2
    url = resolve_database_url(args.database_url)
    if is_main_database(url) and not args.allow_main_db:
        print(
            f"Error: refusing to write synthetic data to the main database '{MAIN_DB_NAME}'. "
            "Use a scratch database, or add --allow-main-db.",
            file=sys.stderr,
        )
        return 2

    from app import models  # noqa: PLC0415
    from app.analysis.synthetic.generate import generate_evaluation, purge_synthetic  # noqa: PLC0415
    from app.engine.catalog import format_report, sync_catalog  # noqa: PLC0415

    engine = create_engine(url, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False)
    try:
        with factory() as db:
            if args.purge:
                counts = purge_synthetic(db)
                print(
                    f"Deleted {counts['evaluations']} synthetic evaluation(s), "
                    f"{counts['executions']} execution(s), {counts['results']} result(s) and "
                    f"{counts['models']} synthetic model(s)."
                )
                return 0
            if args.sync_catalog:
                print(format_report(sync_catalog(db)))
            user = db.scalar(
                select(models.User).where(func.lower(models.User.email) == args.user_email.lower())
            )
            if user is None:
                print(f"Error: no user with email {args.user_email}.", file=sys.stderr)
                return 1
            try:
                batch_id = generate_evaluation(
                    db,
                    user_id=user.user_id,
                    profiles=_split(args.profiles),
                    mode=args.mode,
                    seed=args.seed,
                    test_keys=_split(args.tests) or None,
                    name=args.name,
                    session_factory=factory,
                )
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            print(f"Created synthetic batch {batch_id}.")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
