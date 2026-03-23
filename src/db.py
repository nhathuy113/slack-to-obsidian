"""SQLite database for message deduplication."""

import sqlite3
from pathlib import Path
from typing import List


class SeenDB:
    """Tracks seen message timestamps to avoid reprocessing."""

    def __init__(self, db_path: str = "seen.db"):
        self.db_path = Path(db_path)
        self.conn = sqlite3.connect(self.db_path)
        self._init_table()

    def _init_table(self) -> None:
        """Create the seen messages table if not exists."""
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS seen_messages (
                channel_id TEXT,
                ts TEXT,
                PRIMARY KEY (channel_id, ts)
            )
        """)
        self.conn.commit()

    def is_seen(self, channel_id: str, ts: str) -> bool:
        """Check if a message has been seen."""
        cursor = self.conn.execute(
            "SELECT 1 FROM seen_messages WHERE channel_id = ? AND ts = ?",
            (channel_id, ts)
        )
        return cursor.fetchone() is not None

    def mark_seen(self, channel_id: str, ts: str) -> None:
        """Mark a single message as seen."""
        self.conn.execute(
            "INSERT OR IGNORE INTO seen_messages (channel_id, ts) VALUES (?, ?)",
            (channel_id, ts)
        )
        self.conn.commit()

    def mark_many_seen(self, channel_id: str, timestamps: List[str]) -> None:
        """Mark multiple messages as seen."""
        self.conn.executemany(
            "INSERT OR IGNORE INTO seen_messages (channel_id, ts) VALUES (?, ?)",
            [(channel_id, ts) for ts in timestamps]
        )
        self.conn.commit()

    def filter_unseen(self, channel_id: str, timestamps: List[str]) -> List[str]:
        """Return only timestamps that haven't been seen."""
        return [ts for ts in timestamps if not self.is_seen(channel_id, ts)]

    def close(self) -> None:
        """Close the database connection."""
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
