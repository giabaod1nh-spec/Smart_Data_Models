"""Dedicated ClickHouse migrate for K-4 (run before consumer)."""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("de.migrate")


def select_migrations(
    migrations_dir: Path,
    *,
    apply_all: bool = False,
    historical_v2: bool = False,
    gold_m1: bool = False,
    v1_raw: bool = False,
    v1_bronze: bool = False,
    v1_silver: bool = False,
    v1_gold: bool = False,
    migration: str | None = None,
) -> list[Path]:
    """Resolve the migration set without connecting to ClickHouse."""
    if v1_gold:
        return [migrations_dir / name for name in ('008_create_silver_v1.sql',
            '009_create_silver_analytics_v1.sql', '010_create_gold_analytics_v1.sql',
            '011_bound_gold_signature_memory.sql', '012_los23_studies.sql')]
    if v1_silver:
        return [migrations_dir / "008_create_silver_v1.sql", migrations_dir / "009_create_silver_analytics_v1.sql"]
    if v1_bronze:
        return [migrations_dir / "006_create_kafka_raw_v1.sql",
                migrations_dir / "007_create_bronze_v1.sql"]
    if v1_raw:
        return [migrations_dir / "006_create_kafka_raw_v1.sql"]
    if apply_all:
        return sorted(migrations_dir.glob("*.sql"))
    if historical_v2:
        return sorted(
            f
            for f in migrations_dir.glob("*.sql")
            if f.name[:3].isdigit() and 2 <= int(f.name[:3]) <= 4
        )
    if gold_m1:
        return [
            f
            for prefix in ("002_", "003_", "004_", "005_")
            if (f := next(iter(sorted(migrations_dir.glob(f"{prefix}*.sql"))), None))
            is not None
        ]
    if migration:
        return [Path(migration)]
    files: list[Path] = []
    f001 = next(iter(sorted(migrations_dir.glob("001_*.sql"))), None)
    f002 = migrations_dir / "002_create_kafka_raw_events.sql"
    f003 = migrations_dir / "003_create_bronze_v2.sql"
    if f001 is not None and f001.is_file():
        files.append(f001)
    files.append(f002)
    if f003.is_file():
        files.append(f003)
    return files


def main() -> int:
    from de.kafka_raw.clickhouse_repository import run_migration_file
    from de.kafka_raw.config import get_settings

    p = argparse.ArgumentParser()
    p.add_argument("--migration", default=None, help="Path to SQL migration file")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--v1-bronze", action="store_true", help="Apply additive V1 Raw and Bronze migrations 006/007")
    mode.add_argument("--v1-silver", action="store_true", help="Apply additive V1 Silver migrations 008/009")
    mode.add_argument('--v1-gold', action='store_true', help='Apply ordered V1 analytical migrations 008/009/010')
    p.add_argument('--provision-gold-accounts', action='store_true', help='Provision scoped local Gold source/writer/serving users')
    p.add_argument("--seed-raw-ledger", action="store_true",
                   help="Import a stopped local V1 Raw ledger into an empty Docker volume")
    mode.add_argument("--v1-raw", action="store_true", help="Apply additive V1 Raw migration 006 only")
    mode.add_argument(
        "--all",
        action="store_true",
        help="Also apply 001 webhook raw if present",
    )
    mode.add_argument(
        "--historical-v2",
        action="store_true",
        help=(
            "Apply Kafka Raw v2, Bronze, and Silver migrations "
            "(002 through 004 only); never migration 001 or Gold migrations"
        ),
    )
    mode.add_argument(
        "--gold-m1",
        action="store_true",
        help="Apply the explicit Gold M1 chain: 002, 003, 004, and 005 when present",
    )
    args = p.parse_args()
    if args.seed_raw_ledger:
        if not args.v1_raw:
            p.error("--seed-raw-ledger requires --v1-raw")
        from de.scripts.seed_raw_ledger import seed_ledger
        seed_ledger(Path("/legacy-raw"), Path("/raw"))
    settings = get_settings()
    migrations_dir = _REPO / "de" / "migrations"
    files = select_migrations(
        migrations_dir,
        apply_all=args.all,
        historical_v2=args.historical_v2,
        gold_m1=args.gold_m1,
        v1_raw=args.v1_raw,
        v1_bronze=args.v1_bronze,
        v1_silver=args.v1_silver,
        v1_gold=args.v1_gold,
        migration=args.migration,
    )
    for f in files:
        log.info("applying %s", f)
        run_migration_file(settings, f)
    if args.provision_gold_accounts:
        from de.scripts.provision_gold_accounts import provision
        provision(settings)
    log.info("migrate done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
