"""Standalone append-only observations and universe revisions, SQLite only here."""
from datetime import datetime, timezone
import importlib.metadata
import json
from pathlib import Path
import sqlite3
import uuid

from data import digest, plain, validate_universe
from analytics import calculate, CALCULATION_VERSION


def connect(path):
    path = Path(path).resolve()
    # An Explorer database must be a dedicated application file, never a suite DB.
    if path.name != 'opportunity_explorer.sqlite3':
        raise ValueError('Use a dedicated opportunity_explorer.sqlite3 file')
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if tables - {'universe_revisions', 'observations'}:
        db.close();raise ValueError('This is not a standalone Explorer database')
    if db.execute('PRAGMA user_version').fetchone()[0] not in [0, 1]:
        db.close();raise ValueError('Unsupported Explorer memory version')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS universe_revisions(universe_id TEXT NOT NULL, revision TEXT NOT NULL,
        saved_at_utc TEXT NOT NULL, definition_json TEXT NOT NULL, PRIMARY KEY(universe_id,revision));
    CREATE TABLE IF NOT EXISTS observations(id TEXT PRIMARY KEY, universe_id TEXT NOT NULL,
        revision TEXT NOT NULL, comparison_key TEXT NOT NULL, origin TEXT NOT NULL,
        cutoff_utc TEXT NOT NULL, recorded_at_utc TEXT NOT NULL, input_hash TEXT NOT NULL, payload_json TEXT NOT NULL,
        UNIQUE(universe_id,revision,origin,cutoff_utc,input_hash));
    CREATE TRIGGER IF NOT EXISTS immutable_observations_update BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'Immutable observation'); END;
    CREATE TRIGGER IF NOT EXISTS immutable_observations_delete BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT,'Immutable observation'); END;
    CREATE TRIGGER IF NOT EXISTS immutable_universe_update BEFORE UPDATE ON universe_revisions BEGIN SELECT RAISE(ABORT,'Immutable universe revision'); END;
    CREATE TRIGGER IF NOT EXISTS immutable_universe_delete BEFORE DELETE ON universe_revisions BEGIN SELECT RAISE(ABORT,'Immutable universe revision'); END;
    PRAGMA user_version=1;
    ''')
    return db


def save_universe(db, universe):
    universe = validate_universe(universe)
    revision = digest(universe)
    db.execute('INSERT OR IGNORE INTO universe_revisions VALUES(?,?,?,?)',
               (universe['id'], revision, datetime.now(timezone.utc).isoformat(), json.dumps(universe)))
    return revision


def history(db, universe_id, origin=None):
    rows = db.execute('SELECT payload_json FROM observations WHERE universe_id=?'+(' AND origin=?' if origin else '')+
                      ' ORDER BY cutoff_utc,recorded_at_utc,id', (universe_id, origin) if origin else (universe_id,)).fetchall()
    return [json.loads(r[0]) for r in rows]


def observe(db, universe, dataset, bars, provenance, *, origin):
    if origin not in ['RECORDED', 'RECONSTRUCTED']:
        raise ValueError('Explicit RECORDED or RECONSTRUCTED origin required')
    # Never merge reconstructed observations into genuinely recorded memory.
    prior = history(db, universe['id'], origin)
    result = calculate(universe, dataset, bars, prior)
    source_input_hash = digest({'inputs': provenance['inputs'], 'schedule': provenance['schedule']})
    # Schema stays unchanged. New calculation policies cannot resolve to a v1
    # observation through the existing unique input key.
    input_hash = digest({'source_input_hash':source_input_hash,'calculation_identity':result['comparison_key']})
    revision = digest(validate_universe(universe))
    duplicate = db.execute('SELECT payload_json FROM observations WHERE universe_id=? AND revision=? AND origin=? AND cutoff_utc=? AND input_hash=?',
        (universe['id'], revision, origin, dataset.as_of_utc.isoformat(), input_hash)).fetchone()
    if duplicate:return json.loads(duplicate[0])
    packages = {}
    for name in ['hdw-market-data', 'hdw-crypto-data', 'hdw-stock-data', 'hdw-ta', 'pandas', 'numpy']:
        try:packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:packages[name] = None
    import hdw_market_data, hdw_ta
    artifacts = {}
    for package in ['hdw-market-data','hdw-crypto-data','hdw-stock-data','hdw-ta']:
        try:
            direct = importlib.metadata.distribution(package).read_text('direct_url.json')
            artifacts[package] = json.loads(direct) if direct else None
        except importlib.metadata.PackageNotFoundError:artifacts[package] = None
    record = {'id': uuid.uuid4().hex, 'universe_id': universe['id'], 'revision': revision,
              'comparison_key': result['comparison_key'], 'origin': origin,
              'recorded_at_utc': datetime.now(timezone.utc).isoformat(), 'cutoff_utc': dataset.as_of_utc.isoformat(),
              'universe': universe, 'analytics': result, 'provenance': provenance, 'input_hash': input_hash,
              'calculation_version': CALCULATION_VERSION, 'source_input_hash':source_input_hash, 'packages': packages, 'package_artifacts':artifacts,
              'module_paths': {'hdw_market_data': hdw_market_data.__file__, 'hdw_ta': hdw_ta.__file__}}
    with db:
        save_universe(db, universe)
        db.execute('INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)',
                   (record['id'], universe['id'], revision, record['comparison_key'], origin,
                    record['cutoff_utc'], record['recorded_at_utc'], input_hash, json.dumps(plain(record), allow_nan=False)))
    return record
