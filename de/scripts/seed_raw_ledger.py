"""First start only: move a verified copy of the legacy Raw ledger into Docker."""
from contextlib import ExitStack, closing
import logging
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory


def seed_ledger(legacy: Path, volume: Path) -> None:
    source = legacy / "ledger.sqlite3"
    target = volume / source.name
    if target.exists():
        if not target.is_file() or not target.stat().st_size:
            raise RuntimeError("Invalid Raw volume ledger. Inspect it before starting Raw.")
        return
    if any(volume.glob("ledger.sqlite3*")):
        raise RuntimeError("Incomplete Raw volume. Refusing to replace existing state.")
    if not source.exists():
        if any(legacy.glob("ledger.sqlite3*")):
            raise RuntimeError("Legacy Raw ledger is missing but its sidecar files remain.")
        return

    # The old writer owns this lock for its entire lifetime. Copy WAL frames too,
    # then let SQLite recover in staging without modifying the read-only source.
    import fcntl
    with ExitStack() as stack:
        lock = legacy / "ledger.sqlite3.lock"
        if lock.exists():
            handle = stack.enter_context(lock.open("rb"))
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        stage = Path(stack.enter_context(TemporaryDirectory(dir=volume)))
        copy = stage / source.name
        shutil.copyfile(source, copy)
        wal = legacy / "ledger.sqlite3-wal"
        if wal.exists():
            shutil.copyfile(wal, stage / wal.name)
        with closing(sqlite3.connect(copy)) as db:
            if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                raise RuntimeError("Raw WAL checkpoint failed")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("Raw integrity check failed. Original ledger unchanged.")
            count = db.execute("SELECT count(*) FROM deliveries").fetchone()[0]
            db.execute("SELECT safe_next_offset FROM partition_progress").fetchall()
        # Atomic publication with no overwrite, including on concurrent starts.
        target.hardlink_to(copy)
        logging.getLogger(__name__).info("Imported verified Raw ledger (%d deliveries)", count)
