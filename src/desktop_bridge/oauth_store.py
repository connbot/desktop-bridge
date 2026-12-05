"""Durable OAuth client and grant state for a single gateway process.

Only what a restarted gateway needs to keep honouring access it already
issued is stored: dynamic client registrations, grants, and SHA-256 digests of
live access and refresh tokens. Raw tokens, authorization codes and owner UI
sessions are never written.

The file is bound to the owner token and the public origin. Rotating
BRIDGE_OWNER_TOKEN or changing BRIDGE_PUBLIC_URL discards every stored grant,
so a restart never restores access the owner meant to revoke.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from pathlib import Path

log = logging.getLogger(__name__)

SCHEMA_VERSION = "1"
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}

_TABLES = (
    "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS clients "
    "(client_id TEXT PRIMARY KEY, metadata TEXT NOT NULL, created_at REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS grants (grant_id TEXT PRIMARY KEY, client_id TEXT NOT NULL, "
    "resource TEXT NOT NULL, scope TEXT NOT NULL, expires_at REAL NOT NULL, "
    "refresh_expires_at REAL NOT NULL, current_refresh TEXT)",
    "CREATE TABLE IF NOT EXISTS access_tokens "
    "(digest TEXT PRIMARY KEY, grant_id TEXT NOT NULL, expires_at REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS refresh_tokens (digest TEXT PRIMARY KEY, grant_id TEXT NOT NULL)",
)
_DATA_TABLES = ("clients", "grants", "access_tokens", "refresh_tokens")


def _binding(owner_token: str, base_url: str, salt: bytes) -> str:
    # A slow, salted KDF: the file must not become an offline oracle for a
    # short owner token, even though raw tokens are never stored.
    material = f"{base_url}\n{owner_token}".encode()
    return hashlib.scrypt(material, salt=salt, **_SCRYPT).hex()


def _private_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    os.close(descriptor)
    os.chmod(path, 0o600)


class OAuthStore:
    """Snapshot persistence. Callers serialise access with their own lock."""

    def __init__(self, path: Path, owner_token: str, base_url: str):
        self.path = Path(path)
        try:
            self.db = self._open(owner_token, base_url)
        except sqlite3.DatabaseError:
            # Never crash-loop on a damaged file and never trust its contents.
            moved = self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}")
            log.warning("OAuth state file was unreadable; starting empty (kept as %s)", moved.name)
            os.replace(self.path, moved)
            self.db = self._open(owner_token, base_url)

    def _open(self, owner_token: str, base_url: str) -> sqlite3.Connection:
        _private_file(self.path)
        db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        for statement in _TABLES:
            db.execute(statement)
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        salt_hex = meta.get("salt")
        expected = None
        if salt_hex and meta.get("schema") == SCHEMA_VERSION:
            expected = _binding(owner_token, base_url, bytes.fromhex(salt_hex))
        if not expected or not hmac.compare_digest(expected, meta.get("binding", "")):
            if meta:
                log.info("Owner token or public URL changed; stored OAuth grants were discarded")
            salt = secrets.token_bytes(16)
            db.execute("BEGIN IMMEDIATE")
            for table in _DATA_TABLES + ("meta",):
                db.execute(f"DELETE FROM {table}")
            db.executemany(
                "INSERT INTO meta VALUES (?, ?)",
                [
                    ("schema", SCHEMA_VERSION),
                    ("salt", salt.hex()),
                    ("binding", _binding(owner_token, base_url, salt)),
                ],
            )
            db.execute("COMMIT")
        return db

    def load(self):
        clients, created = {}, {}
        for client_id, metadata, created_at in self.db.execute(
            "SELECT client_id, metadata, created_at FROM clients"
        ):
            clients[client_id] = json.loads(metadata)
            created[client_id] = created_at
        grants = {
            row[0]: {
                "client_id": row[1],
                "resource": row[2],
                "scope": row[3],
                "expires_at": row[4],
                "refresh_expires_at": row[5],
                "current_refresh": row[6],
            }
            for row in self.db.execute(
                "SELECT grant_id, client_id, resource, scope, expires_at, "
                "refresh_expires_at, current_refresh FROM grants"
            )
        }
        tokens = {
            row[0]: (row[1], row[2])
            for row in self.db.execute("SELECT digest, grant_id, expires_at FROM access_tokens")
        }
        refresh = dict(self.db.execute("SELECT digest, grant_id FROM refresh_tokens").fetchall())
        return clients, created, grants, tokens, refresh

    def save(self, clients, created, grants, tokens, refresh) -> None:
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            for table in _DATA_TABLES:
                db.execute(f"DELETE FROM {table}")
            db.executemany(
                "INSERT INTO clients VALUES (?, ?, ?)",
                [
                    (cid, json.dumps(data, sort_keys=True), created.get(cid, time.time()))
                    for cid, data in clients.items()
                ],
            )
            db.executemany(
                "INSERT INTO grants VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        gid,
                        g.client_id,
                        g.resource,
                        g.scope,
                        g.expires_at,
                        g.refresh_expires_at,
                        g.current_refresh,
                    )
                    for gid, g in grants.items()
                ],
            )
            db.executemany(
                "INSERT INTO access_tokens VALUES (?, ?, ?)",
                [(key, value[0], value[1]) for key, value in tokens.items()],
            )
            db.executemany("INSERT INTO refresh_tokens VALUES (?, ?)", list(refresh.items()))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self.db.close()
