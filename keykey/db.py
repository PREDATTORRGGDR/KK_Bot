"""SQLite access layer (aiosqlite, no ORM) with schema_version migrations."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Iterable

import aiosqlite

logger = logging.getLogger("keykey.db")

# Each item is one migration. Never edit an applied migration: append a new one.
MIGRATIONS: list[str] = [
    # v1: core, archive (module 1), autoreply (module 3), tag tables used by the registry.
    """
    CREATE TABLE settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE business_connections (
        id           TEXT PRIMARY KEY,
        user_id      INTEGER NOT NULL,
        user_chat_id INTEGER,
        can_reply    INTEGER NOT NULL DEFAULT 0,
        can_delete   INTEGER NOT NULL DEFAULT 0,
        is_enabled   INTEGER NOT NULL DEFAULT 1,
        updated_at   INTEGER NOT NULL
    );

    CREATE TABLE contacts (
        user_id    INTEGER PRIMARY KEY,
        first_name TEXT,
        last_name  TEXT,
        username   TEXT,
        is_bot     INTEGER NOT NULL DEFAULT 0,
        first_seen INTEGER,
        last_seen  INTEGER
    );
    CREATE INDEX idx_contacts_username ON contacts(username COLLATE NOCASE);

    CREATE TABLE messages (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        connection_id  TEXT,
        chat_id        INTEGER NOT NULL,
        message_id     INTEGER NOT NULL,
        sender_id      INTEGER,
        is_outgoing    INTEGER NOT NULL DEFAULT 0,
        msg_type       TEXT NOT NULL,
        text           TEXT,
        file_id        TEXT,
        file_unique_id TEXT,
        media_path     TEXT,
        date           INTEGER NOT NULL,
        edited_at      INTEGER,
        deleted_at     INTEGER,
        UNIQUE (chat_id, message_id)
    );
    CREATE INDEX idx_messages_chat_date ON messages(chat_id, date);
    CREATE INDEX idx_messages_date ON messages(date);

    CREATE TABLE message_edits (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id    INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        old_text   TEXT,
        new_text   TEXT,
        edited_at  INTEGER NOT NULL
    );
    CREATE INDEX idx_edits_msg ON message_edits(chat_id, message_id);

    CREATE TABLE events (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        kind       TEXT NOT NULL,
        chat_id    INTEGER,
        created_at INTEGER NOT NULL
    );
    CREATE INDEX idx_events_kind_date ON events(kind, created_at);

    CREATE TABLE tags (
        id   INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE
    );
    CREATE TABLE contact_tags (
        user_id    INTEGER NOT NULL,
        tag_id     INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (user_id, tag_id)
    );
    CREATE TABLE notes (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id    INTEGER NOT NULL,
        text       TEXT NOT NULL,
        created_at INTEGER NOT NULL
    );
    CREATE INDEX idx_notes_user ON notes(user_id);

    CREATE TABLE autoreply_modes (
        mode    TEXT PRIMARY KEY,
        text    TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE autoreply_log (
        chat_id      INTEGER PRIMARY KEY,
        last_sent_at INTEGER NOT NULL
    );
    CREATE TABLE blacklist (
        user_id    INTEGER PRIMARY KEY,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE mode_schedule (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        mode     TEXT NOT NULL,
        start_hm TEXT NOT NULL,
        end_hm   TEXT NOT NULL
    );

    INSERT INTO autoreply_modes (mode, text, enabled) VALUES
        ('work',  'Здравствуйте! Сейчас я работаю и не могу ответить сразу. Напишу, как только освобожусь.', 1),
        ('sleep', 'Здравствуйте! Я сейчас сплю. Отвечу утром.', 1),
        ('busy',  'Здравствуйте! Я сейчас занят. Отвечу чуть позже.', 1),
        ('off',   '', 0);
    """,
    # v2: tag spam -> quiet, old mute (no pushes) -> quiet; new mute = purge; bot deletions; vanish queue.
    """
    ALTER TABLE messages ADD COLUMN deleted_by_bot INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE messages ADD COLUMN via_bot INTEGER NOT NULL DEFAULT 0;
    CREATE INDEX idx_messages_sender ON messages(sender_id);

    ALTER TABLE business_connections ADD COLUMN can_delete_all INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE business_connections ADD COLUMN can_delete_sent INTEGER NOT NULL DEFAULT 0;

    CREATE TABLE bot_deleted (
        chat_id    INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        reason     TEXT NOT NULL DEFAULT 'command',
        created_at INTEGER NOT NULL,
        PRIMARY KEY (chat_id, message_id)
    );
    CREATE INDEX idx_bot_deleted_reason ON bot_deleted(reason, created_at);

    CREATE TABLE pending_deletes (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        connection_id TEXT NOT NULL,
        chat_id       INTEGER NOT NULL,
        message_id    INTEGER NOT NULL,
        delete_at     INTEGER NOT NULL
    );

    INSERT OR IGNORE INTO tags (name) VALUES ('quiet');
    INSERT OR IGNORE INTO contact_tags (user_id, tag_id, created_at)
        SELECT ct.user_id, (SELECT id FROM tags WHERE name = 'quiet'), ct.created_at
        FROM contact_tags ct JOIN tags t ON t.id = ct.tag_id
        WHERE t.name IN ('spam', 'mute');
    DELETE FROM contact_tags WHERE tag_id IN (SELECT id FROM tags WHERE name IN ('spam', 'mute'));
    DELETE FROM tags WHERE name IN ('spam', 'mute');
    """,
    # v3: per-chat backup, contact profile + name history, rescued one-time media, notification toggle.
    """
    ALTER TABLE contacts ADD COLUMN is_premium INTEGER;
    ALTER TABLE contacts ADD COLUMN language_code TEXT;
    ALTER TABLE contacts ADD COLUMN phone TEXT;
    ALTER TABLE messages ADD COLUMN rescued_at INTEGER;

    CREATE TABLE contact_history (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id    INTEGER NOT NULL,
        first_name TEXT,
        last_name  TEXT,
        username   TEXT,
        seen_at    INTEGER NOT NULL
    );
    CREATE INDEX idx_history_user ON contact_history(user_id, id);
    INSERT INTO contact_history (user_id, first_name, last_name, username, seen_at)
        SELECT user_id, first_name, last_name, username, COALESCE(first_seen, last_seen, 0)
        FROM contacts WHERE first_name IS NOT NULL;

    CREATE TABLE backup_chats (
        chat_id    INTEGER PRIMARY KEY,
        enabled_at INTEGER NOT NULL
    );
    CREATE TABLE backup_messages (
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        is_outgoing INTEGER NOT NULL DEFAULT 0,
        msg_type    TEXT NOT NULL,
        text        TEXT,
        file        TEXT,
        file_uid    TEXT,
        history     TEXT,
        date        INTEGER NOT NULL,
        edited_at   INTEGER,
        deleted_at  INTEGER,
        PRIMARY KEY (chat_id, message_id)
    );

    CREATE TABLE notices (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id    INTEGER NOT NULL,
        compact    TEXT NOT NULL,
        expanded   TEXT NOT NULL,
        created_at INTEGER NOT NULL
    );
    """,
    # v4: «не беспокоить»: who has already been told, and whom the owner is talking to.
    """
    CREATE TABLE dnd_chats (
        chat_id         INTEGER PRIMARY KEY,
        warn_message_id INTEGER,
        media_group_id  TEXT,
        owner_talks     INTEGER NOT NULL DEFAULT 0
    );
    """,
    # v5: the owner's saved texts.
    """
    CREATE TABLE templates (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        name       TEXT NOT NULL UNIQUE,
        text       TEXT NOT NULL,
        created_at INTEGER NOT NULL
    );
    """,
    # v6: «.напомни».
    """
    CREATE TABLE reminders (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id    INTEGER,
        text       TEXT NOT NULL DEFAULT '',
        quote      TEXT,
        due_at     INTEGER NOT NULL,
        created_at INTEGER NOT NULL
    );
    """,
    # v7: autoreply menu tree (numbered options, any depth) and where each chat is in it.
    """
    CREATE TABLE ar_nodes (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        parent_id     INTEGER REFERENCES ar_nodes(id) ON DELETE CASCADE,
        position      INTEGER NOT NULL DEFAULT 0,
        title         TEXT NOT NULL,
        text          TEXT NOT NULL DEFAULT '',
        media_kind    TEXT,
        media_file_id TEXT,
        created_at    INTEGER NOT NULL
    );
    CREATE INDEX idx_ar_nodes_parent ON ar_nodes(parent_id, position);
    CREATE TABLE ar_state (
        chat_id    INTEGER PRIMARY KEY,
        node_id    INTEGER,
        misses     INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL
    );
    """,
    # v8: «Отметить все» in «ждут ответа»: the chat stays off the list until a newer incoming message.
    """
    CREATE TABLE unanswered_seen (
        chat_id INTEGER PRIMARY KEY,
        last_id INTEGER NOT NULL
    );
    """,
]


def _py_lower(value: Any) -> Any:
    """Unicode-aware lower() for SQL (SQLite LIKE ignores case only for ASCII)."""
    return value.lower() if isinstance(value, str) else value


class Database:
    """Thin async wrapper around one aiosqlite connection."""

    def __init__(self, path: Path, migrations: list[str] | None = None) -> None:
        self.path = path
        self.migrations = MIGRATIONS if migrations is None else migrations
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected")
        return self._conn

    async def connect(self) -> None:
        """Open the DB file and apply pending migrations."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.execute("PRAGMA busy_timeout=5000")
        await self._conn.create_function("py_lower", 1, _py_lower, deterministic=True)
        await self._migrate()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def _migrate(self) -> None:
        await self.conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        async with self.conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version") as cur:
            row = await cur.fetchone()
        current = int(row[0]) if row else 0
        for version, sql in enumerate(self.migrations, start=1):
            if version <= current:
                continue
            logger.info("Applying DB migration v%s", version)
            await self.conn.executescript(f"BEGIN;\n{sql}\nINSERT INTO schema_version (version) VALUES ({version});\nCOMMIT;")
        await self.conn.commit()

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Run a write statement, commit, return lastrowid (or rowcount for UPDATE/DELETE)."""
        async with self.conn.execute(sql, tuple(params)) as cur:
            result = cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount
        await self.conn.commit()
        return int(result or 0)

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        async with self.conn.execute(sql, tuple(params)) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        async with self.conn.execute(sql, tuple(params)) as cur:
            return list(await cur.fetchall())

    async def fetchval(self, sql: str, params: Iterable[Any] = (), default: Any = None) -> Any:
        row = await self.fetchone(sql, params)
        return row[0] if row is not None and row[0] is not None else default

    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        return await self.fetchval("SELECT value FROM settings WHERE key = ?", (key,), default)

    async def set_setting(self, key: str, value: str) -> None:
        await self.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    async def log_event(self, kind: str, chat_id: int | None, ts: int) -> None:
        """Counter for stats: deleted / edited / autoreply."""
        await self.execute("INSERT INTO events (kind, chat_id, created_at) VALUES (?, ?, ?)", (kind, chat_id, ts))
