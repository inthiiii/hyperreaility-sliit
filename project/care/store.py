"""Local SQLite storage for care records, under the git-ignored results/local_runs/.

Parameterised SQL only; every write is one transaction. Records are scoped by scenario.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from project.care.schemas import CareRequest, CareUpdate

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    site_id TEXT NOT NULL,
    group_ref TEXT NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE (scenario_id, site_id, group_ref)
);
CREATE TABLE IF NOT EXISTS updates (
    update_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES requests(request_id),
    at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS updates_by_request ON updates(request_id, at);
"""


def db_path(root) -> Path:
    return Path(root) / 'results' / 'local_runs' / 'community_care.sqlite'


@contextmanager
def connect(root):
    path = db_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as conn:
        conn.execute('PRAGMA foreign_keys = ON')
        conn.executescript(SCHEMA)
        yield conn


def find_group(conn, scenario_id, site_id, group_ref) -> CareRequest | None:
    row = conn.execute('SELECT payload FROM requests WHERE scenario_id = ? AND site_id = ? AND group_ref = ?',
                       (scenario_id, site_id, group_ref)).fetchone()
    return CareRequest.model_validate_json(row[0]) if row else None


def get_request(conn, request_id) -> CareRequest | None:
    row = conn.execute('SELECT payload FROM requests WHERE request_id = ?', (request_id,)).fetchone()
    return CareRequest.model_validate_json(row[0]) if row else None


def list_requests(conn, scenario_id) -> list[CareRequest]:
    rows = conn.execute('SELECT payload FROM requests WHERE scenario_id = ? ORDER BY rowid', (scenario_id,))
    return [CareRequest.model_validate_json(r[0]) for r in rows]


def list_updates(conn, request_id) -> list[CareUpdate]:
    rows = conn.execute('SELECT payload FROM updates WHERE request_id = ? ORDER BY at, rowid', (request_id,))
    return [CareUpdate.model_validate_json(r[0]) for r in rows]


def save(conn, request: CareRequest, update: CareUpdate | None = None):
    """Insert or replace the request and append the update, in one transaction."""
    with conn:
        conn.execute('INSERT INTO requests (request_id, scenario_id, site_id, group_ref, payload) VALUES (?, ?, ?, ?, ?) '
                     'ON CONFLICT(request_id) DO UPDATE SET payload = excluded.payload',
                     (request.request_id, request.scenario_id, request.site_id, request.group_ref,
                      request.model_dump_json()))
        if update is not None:
            conn.execute('INSERT INTO updates (update_id, request_id, at, payload) VALUES (?, ?, ?, ?)',
                         (update.update_id, update.request_id, update.at.isoformat(), update.model_dump_json()))
