import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import yaml

from de.scripts.seed_raw_ledger import seed_ledger


def test_seed_imports_wal_and_never_overwrites_live_volume(tmp_path):
    legacy, volume = tmp_path / "legacy", tmp_path / "volume"
    legacy.mkdir()
    volume.mkdir()
    filename = "ledger.sqlite3"
    with closing(sqlite3.connect(legacy / filename)) as db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE deliveries(id INTEGER);
            CREATE TABLE partition_progress(safe_next_offset INTEGER);
            INSERT INTO partition_progress VALUES (123);
        """)
        assert (legacy / (filename + "-wal")).stat().st_size > 0
        seed_ledger(legacy, volume)
    with closing(sqlite3.connect(volume / filename)) as db:
        assert db.execute("SELECT * FROM partition_progress").fetchone() == (123,)
        db.execute("UPDATE partition_progress SET safe_next_offset=456")
        db.commit()
    seed_ledger(legacy, volume)
    with closing(sqlite3.connect(volume / filename)) as db:
        assert db.execute("SELECT * FROM partition_progress").fetchone() == (456,)


def test_seed_handles_empty_install_and_rejects_corruption(tmp_path):
    volume = tmp_path / "volume"
    volume.mkdir()
    seed_ledger(tmp_path, volume)
    assert not list(volume.iterdir())
    (tmp_path / "ledger.sqlite3").write_bytes(b"broken database")
    with pytest.raises(sqlite3.DatabaseError):
        seed_ledger(tmp_path, volume)
    assert not list(volume.iterdir())


def test_compose_shares_raw_state_and_preserves_reader_path():
    root = Path(__file__).resolve().parents[1]
    services = yaml.safe_load((root / "docker-compose.yml").read_text())["services"]
    assert "v1-raw-ledger:/raw:ro" in services["de-bronze-v1"]["volumes"]
    assert "v1-raw-ledger:/app/de/artifacts/kafka_raw_v1" in services["de-kafka-raw-v1"]["volumes"]
    assert "v1-raw-ledger:/raw" in services["de-migrate-v1"]["volumes"]
    assert "--seed-raw-ledger" in services["de-migrate-v1"]["command"]
    assert services["de-bronze-v1"]["environment"]["DE_BRONZE_RAW_LEDGER_PATH"] == "/raw/ledger.sqlite3"
