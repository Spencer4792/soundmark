"""SQLite-backed fingerprint store."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager


SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    title   TEXT NOT NULL,
    artist  TEXT,
    num_hashes INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fingerprints (
    hash      TEXT NOT NULL,
    song_id   INTEGER NOT NULL,
    offset    INTEGER NOT NULL,
    FOREIGN KEY (song_id) REFERENCES songs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_fp_hash ON fingerprints(hash);
"""


class FingerprintDB:
    def __init__(self, path: str = "fingerprints.db"):
        self.path = path
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def add_song(self, title: str, artist: str, hashes) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO songs (title, artist, num_hashes) VALUES (?, ?, ?)",
                (title, artist, len(hashes)),
            )
            song_id = cur.lastrowid
            c.executemany(
                "INSERT INTO fingerprints (hash, song_id, offset) VALUES (?, ?, ?)",
                [(h, song_id, off) for h, off in hashes],
            )
        return song_id

    def lookup(self, hash_value: str):
        with self._conn() as c:
            rows = c.execute(
                "SELECT song_id, offset FROM fingerprints WHERE hash = ?",
                (hash_value,),
            ).fetchall()
        return [(r["song_id"], r["offset"]) for r in rows]

    def lookup_many(self, hashes):
        """Batch lookup -> dict hash -> [(song_id, offset), ...]. Faster for queries."""
        if not hashes:
            return {}
        out: dict[str, list] = {h: [] for h in hashes}
        uniq = list(set(hashes))
        with self._conn() as c:
            # chunk to stay under SQLite's variable limit
            CHUNK = 500
            for i in range(0, len(uniq), CHUNK):
                chunk = uniq[i : i + CHUNK]
                q = "SELECT hash, song_id, offset FROM fingerprints WHERE hash IN (%s)" % (
                    ",".join("?" * len(chunk))
                )
                for r in c.execute(q, chunk):
                    out[r["hash"]].append((r["song_id"], r["offset"]))
        return out

    def get_song(self, song_id: int):
        with self._conn() as c:
            r = c.execute("SELECT * FROM songs WHERE id = ?", (song_id,)).fetchone()
        return dict(r) if r else None

    def list_songs(self):
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, title, artist, num_hashes FROM songs ORDER BY id"
            ).fetchall()
        return [dict(r) for r in rows]

    def clear(self):
        with self._conn() as c:
            c.execute("DELETE FROM fingerprints")
            c.execute("DELETE FROM songs")
