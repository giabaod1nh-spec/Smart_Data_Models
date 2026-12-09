"""Imported terminal evidence cannot rewrite or replace live run authority."""
import json
import sqlite3
from pathlib import Path

import pytest

from contracts.topology.v1_digest import topology_digest
from de.silver.archive_resolver import ArchiveIntegrityError, ArchiveResolver, ArchiveUnavailable, manifest_identity


def registry(path, manifest, status):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE runs (generation INTEGER,run_id TEXT,manifest_identity TEXT,status TEXT,activated_at TEXT,updated_at TEXT)")
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)", (manifest['runGeneration'], manifest['simulationRunId'], manifest_identity(manifest), status, 't1', 't2'))


@pytest.fixture
def archive(tmp_path):
    catalog = json.loads((Path(__file__).resolve().parents[1] / 'Visualize/generated/network_topology_catalog.json').read_text())
    manifest = dict(simulationRunId='foreign-run', runGeneration=1, runStatus='INCOMPLETE',
                    topologyDigest=topology_digest(catalog), participatingIntersectionIds=sorted(catalog['node_to_tls']))
    folder = tmp_path / 'runs' / 'foreign-run'
    folder.mkdir(parents=True)
    (folder / 'run_manifest.json').write_text(json.dumps(manifest))
    (folder / 'network_topology_catalog.json').write_text(json.dumps(catalog))
    registry(tmp_path / 'runs/active_run.sqlite3', {**manifest, 'simulationRunId': 'original-run'}, 'COMPLETE')
    registry(folder / 'terminal_registry.sqlite3', manifest, 'INCOMPLETE')
    return ArchiveResolver(tmp_path), manifest, folder


def test_terminal_foreign_authority_preserves_colliding_generation(archive):
    resolver, manifest, _ = archive
    context = resolver.resolve('foreign-run', manifest['topologyDigest'], 1)
    assert context.registry_status == 'INCOMPLETE'
    assert resolver.registry_row('original-run')['generation'] == 1
    assert context.generation == 1


def test_running_foreign_registry_is_rejected(archive):
    resolver, manifest, folder = archive
    with sqlite3.connect(folder / 'terminal_registry.sqlite3') as db:
        db.execute("UPDATE runs SET status='RUNNING'")
    with pytest.raises(ArchiveIntegrityError, match='terminal run'):
        resolver.resolve('foreign-run', manifest['topologyDigest'], 1)


def test_tampered_identity_is_rejected(archive):
    resolver, manifest, folder = archive
    with sqlite3.connect(folder / 'terminal_registry.sqlite3') as db:
        db.execute("UPDATE runs SET manifest_identity='tampered'")
    with pytest.raises(ArchiveIntegrityError, match='registry identity'):
        resolver.resolve('foreign-run', manifest['topologyDigest'], 1)


def test_primary_registry_cannot_be_overridden(archive):
    resolver, manifest, folder = archive
    with sqlite3.connect(folder.parent / 'active_run.sqlite3') as db:
        db.execute("UPDATE runs SET run_id='foreign-run',manifest_identity='different'")
    with pytest.raises(ArchiveIntegrityError, match='registry identity'):
        resolver.resolve('foreign-run', manifest['topologyDigest'], 1)


def test_primary_registry_outage_does_not_use_historical_fallback(archive):
    resolver, manifest, folder = archive
    (folder.parent / 'active_run.sqlite3').rename(folder.parent / 'registry.offline')
    with pytest.raises(ArchiveUnavailable):
        resolver.resolve('foreign-run', manifest['topologyDigest'], 1)
