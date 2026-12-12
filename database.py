"""System Trigger storage, adapted from Movie Night's guild-scoped SQLite store.

Connections and message/page persistence remain local to this bot. All writes
involving reference allocation or undo use a single SQLite transaction.
"""

import json
import hashlib
import re
import sqlite3
from contextlib import contextmanager

from settings import load_settings

DATABASE_PATH = load_settings().database_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS system_trigger_schema (version INTEGER NOT NULL);
INSERT INTO system_trigger_schema SELECT 3 WHERE NOT EXISTS (SELECT 1 FROM system_trigger_schema);
CREATE TABLE IF NOT EXISTS systems (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    card_number INTEGER NOT NULL,
    next_reference INTEGER NOT NULL DEFAULT 1,
    layout TEXT,
    emoji TEXT NOT NULL DEFAULT '🖥️',
    UNIQUE (guild_id, card_number),
    UNIQUE (guild_id, name_key)
);
CREATE TABLE IF NOT EXISTS triggers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    system_id INTEGER NOT NULL REFERENCES systems(id),
    reference_number INTEGER NOT NULL,
    trigger TEXT NOT NULL,
    member TEXT NOT NULL,
    subsystem TEXT,
    UNIQUE (system_id, reference_number)
);
CREATE TABLE IF NOT EXISTS dashboard (
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    message_id INTEGER,
    channel_id INTEGER,
    PRIMARY KEY (guild_id, name)
);
CREATE TABLE IF NOT EXISTS pages (
    guild_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    current_page INTEGER DEFAULT 0,
    PRIMARY KEY (guild_id, category)
);
CREATE TABLE IF NOT EXISTS undo_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    action_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATABASE_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


@contextmanager
def transaction(write=False):
    db = get_db()
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize_database():
    with transaction() as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and "system_trigger_schema" not in tables:
            raise ValueError("This is not a System Trigger database. Choose a new, empty database file.")
        if "system_trigger_schema" in tables:
            version = db.execute("SELECT version FROM system_trigger_schema").fetchone()[0]
            if version not in {1, 2, 3}:
                raise ValueError("Unsupported System Trigger database version.")
        else:
            version = 3
        db.executescript(SCHEMA)
        columns = {row[1] for row in db.execute("PRAGMA table_info(systems)")}
        if "emoji" not in columns:
            db.execute("ALTER TABLE systems ADD COLUMN emoji TEXT NOT NULL DEFAULT '🖥️'")
        if version == 1:
            # One-time adoption of the approved mobile layout, preserving all
            # records, IDs, undo history, page keys, and message locations.
            db.execute("UPDATE systems SET layout='rows' WHERE layout IN ('inline', 'table')")
        db.execute("UPDATE system_trigger_schema SET version=3")


def card_letter(number):
    if number < 1:
        raise ValueError("Card numbers start at 1.")
    result = ""
    while number:
        number, digit = divmod(number - 1, 26)
        result = chr(65 + digit) + result
    return result


def card_number(letter):
    letter = letter.strip().upper()
    if not re.fullmatch(r"[A-Z]{1,8}", letter):
        raise ValueError("Use a card letter, for example A or AB.")
    result = 0
    for character in letter:
        result = result * 26 + ord(character) - 64
    return result


def parse_reference(reference):
    match = re.fullmatch(r"([A-Za-z]{1,8})([1-9][0-9]{0,8})", reference.strip())
    if not match:
        raise ValueError("Use a trigger reference such as A1 or AB12.")
    return card_number(match[1]), int(match[2])


def clean_text(value, label, limit=300):
    value = " ".join(value.split())
    if not value or len(value) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters.")
    return value


def record_undo_action(db, guild_id, action_type, payload, created_by=None):
    db.execute(
        "INSERT INTO undo_actions (guild_id, action_type, payload, created_by) VALUES (?, ?, ?, ?)",
        (guild_id, action_type, json.dumps(payload), created_by),
    )


def get_systems(guild_id):
    with transaction() as db:
        return db.execute("SELECT * FROM systems WHERE guild_id=? ORDER BY card_number", (guild_id,)).fetchall()


def get_all_systems():
    with transaction() as db:
        return db.execute("SELECT * FROM systems ORDER BY guild_id, card_number").fetchall()


def get_system(guild_id, letter):
    number = card_number(letter)
    with transaction() as db:
        row = db.execute("SELECT * FROM systems WHERE guild_id=? AND card_number=?", (guild_id, number)).fetchone()
    if row is None:
        raise ValueError(f"Card {letter.upper()} does not exist in this server.")
    return row


def clean_emoji(value):
    value = value.strip()
    if value.casefold() == "none":
        return ""
    if not value or any(character.isspace() or ord(character) < 32 for character in value):
        raise ValueError("Type or paste an emoji without spaces, or use none to remove it.")
    if len(value.encode("utf-16-le")) // 2 > 32:
        raise ValueError("The emoji must fit within 32 characters.")
    return value


def add_system(guild_id, name, emoji="🖥️"):
    name = clean_text(name, "System name", 100)
    emoji = clean_emoji(emoji)
    try:
        with transaction(write=True) as db:
            number = db.execute("SELECT COALESCE(MAX(card_number), 0)+1 FROM systems WHERE guild_id=?", (guild_id,)).fetchone()[0]
            new_id = db.execute(
                "INSERT INTO systems (guild_id, name, name_key, card_number, emoji) VALUES (?, ?, ?, ?, ?)",
                (guild_id, name, name.casefold(), number, emoji),
            ).lastrowid
            return db.execute("SELECT * FROM systems WHERE id=?", (new_id,)).fetchone()
    except sqlite3.IntegrityError as error:
        raise ValueError("A System with that name already exists in this server.") from error


def rename_system(guild_id, letter, name=None, emoji=None, *, expected_record=None):
    system = get_system(guild_id, letter)
    if name is None and emoji is None:
        raise ValueError("Supply a new name, an emoji, or both.")
    name = clean_text(name, "System name", 100) if name is not None else None
    emoji = clean_emoji(emoji) if emoji is not None else None
    try:
        with transaction(write=True) as db:
            current = db.execute("SELECT * FROM systems WHERE guild_id=? AND id=?", (guild_id, system["id"])).fetchone()
            if current is None or (expected_record is not None and any(
                current[key] != expected_record[key] for key in ("id", "name", "emoji")
            )):
                raise ValueError("This card changed after you opened the form. Run /edit_card again to load its latest values.")
            new_name = name if name is not None else current["name"]
            new_emoji = emoji if emoji is not None else current["emoji"]
            db.execute("UPDATE systems SET name=?, name_key=?, emoji=? WHERE id=?", (new_name, new_name.casefold(), new_emoji, system["id"]))
    except sqlite3.IntegrityError as error:
        raise ValueError("A System with that name already exists in this server.") from error


def set_layout(guild_id, letter, layout):
    if layout not in {"rows", "inline", "table"}:
        raise ValueError("Choose rows, inline, or table layout.")
    system = get_system(guild_id, letter)
    with transaction(write=True) as db:
        db.execute("UPDATE systems SET layout=? WHERE id=?", (layout, system["id"]))


def get_triggers(guild_id, letter):
    system = get_system(guild_id, letter)
    with transaction() as db:
        return db.execute("SELECT * FROM triggers WHERE system_id=? ORDER BY reference_number", (system["id"],)).fetchall()


def _find_trigger(db, guild_id, reference):
    number, sequence = parse_reference(reference)
    row = db.execute(
        "SELECT t.*, s.card_number, s.name AS system_name FROM triggers t JOIN systems s ON s.id=t.system_id "
        "WHERE s.guild_id=? AND s.card_number=? AND t.reference_number=?",
        (guild_id, number, sequence),
    ).fetchone()
    if row is None:
        raise ValueError(f"Trigger {reference.upper()} does not exist in this server.")
    return row


def get_trigger(guild_id, reference):
    with transaction() as db:
        return _find_trigger(db, guild_id, reference)


def add_trigger(guild_id, letter, trigger, member, subsystem=None, created_by=None):
    system = get_system(guild_id, letter)
    trigger = clean_text(trigger, "Trigger")
    member = clean_text(member, "Member")
    subsystem = clean_text(subsystem, "SubSystem") if subsystem else None
    with transaction(write=True) as db:
        sequence = db.execute("SELECT next_reference FROM systems WHERE id=?", (system["id"],)).fetchone()[0]
        new_id = db.execute(
            "INSERT INTO triggers (system_id, reference_number, trigger, member, subsystem) VALUES (?, ?, ?, ?, ?)",
            (system["id"], sequence, trigger, member, subsystem),
        ).lastrowid
        db.execute("UPDATE systems SET next_reference=next_reference+1 WHERE id=?", (system["id"],))
        record_undo_action(db, guild_id, "add_trigger", {"id": new_id, "card": letter.upper()}, created_by)
    return f"{card_letter(system['card_number'])}{sequence}"


def edit_trigger(guild_id, reference, trigger=None, member=None, subsystem=None, changed_by=None, *, expected_record=None):
    if trigger is None and member is None and subsystem is None:
        raise ValueError("Supply at least one field to change.")
    with transaction(write=True) as db:
        old = dict(_find_trigger(db, guild_id, reference))
        if expected_record is not None and any(
            old[key] != expected_record[key] for key in ("id", "trigger", "member", "subsystem")
        ):
            raise ValueError("This entry changed after you opened the form. Run /edit_trigger again to load its latest values.")
        new_trigger = clean_text(trigger, "Trigger") if trigger is not None else old["trigger"]
        new_member = clean_text(member, "Member") if member is not None else old["member"]
        new_subsystem = old["subsystem"]
        if subsystem is not None:
            new_subsystem = None if subsystem.strip().casefold() == "none" else clean_text(subsystem, "SubSystem")
        db.execute("UPDATE triggers SET trigger=?, member=?, subsystem=? WHERE id=?", (new_trigger, new_member, new_subsystem, old["id"]))
        record_undo_action(db, guild_id, "edit_trigger", old, changed_by)


def remove_trigger(guild_id, reference, removed_by=None):
    with transaction(write=True) as db:
        old = dict(_find_trigger(db, guild_id, reference))
        db.execute("DELETE FROM triggers WHERE id=?", (old["id"],))
        record_undo_action(db, guild_id, "remove_trigger", old, removed_by)


def undo_last_action(guild_id):
    with transaction(write=True) as db:
        action = db.execute("SELECT * FROM undo_actions WHERE guild_id=? ORDER BY id DESC LIMIT 1", (guild_id,)).fetchone()
        if action is None:
            raise ValueError("There is nothing to undo in this server.")
        old = json.loads(action["payload"])
        kind = action["action_type"]
        if kind == "add_trigger":
            db.execute("DELETE FROM triggers WHERE id=?", (old["id"],))
            letter = old["card"]
        elif kind in {"edit_trigger", "remove_trigger"}:
            db.execute(
                "INSERT INTO triggers (id, system_id, reference_number, trigger, member, subsystem) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET trigger=excluded.trigger, member=excluded.member, subsystem=excluded.subsystem",
                tuple(old[k] for k in ("id", "system_id", "reference_number", "trigger", "member", "subsystem")),
            )
            letter = card_letter(old["card_number"])
        else:
            raise ValueError("This action cannot be undone.")
        db.execute("DELETE FROM undo_actions WHERE id=?", (action["id"],))
    return letter


def page_key(letter):
    return f"system:{card_letter(card_number(letter))}"


def _directory_snapshot(connection, guild_id):
    systems = [dict(row) for row in connection.execute("SELECT * FROM systems WHERE guild_id=? ORDER BY id", (guild_id,))]
    triggers = [dict(row) for row in connection.execute(
        "SELECT t.* FROM triggers t JOIN systems s ON s.id=t.system_id WHERE s.guild_id=? ORDER BY t.id", (guild_id,)
    )]
    dashboard = [dict(row) for row in connection.execute("SELECT * FROM dashboard WHERE guild_id=? ORDER BY name", (guild_id,))]
    history = [dict(row) for row in connection.execute("SELECT * FROM undo_actions WHERE guild_id=? ORDER BY id", (guild_id,))]
    encoded = json.dumps([systems, triggers, dashboard, history], sort_keys=True, ensure_ascii=False).encode("utf-8")
    message_ids = {(row["channel_id"], row["message_id"]) for row in dashboard if row["message_id"] is not None}
    return {
        "revision": hashlib.sha256(encoded).hexdigest(),
        "systems": len(systems), "entries": len(triggers), "messages": len(message_ids),
    }


def directory_snapshot(guild_id):
    with transaction() as connection:
        return _directory_snapshot(connection, guild_id)


def clear_directory(guild_id, *, expected_revision):
    """Reset only one server, after the command's typed-code confirmation."""
    with transaction(write=True) as connection:
        if _directory_snapshot(connection, guild_id)["revision"] != expected_revision:
            raise ValueError("The directory changed after the confirmation code was issued. Run /clear_directory again.")
        connection.execute("DELETE FROM triggers WHERE system_id IN (SELECT id FROM systems WHERE guild_id=?)", (guild_id,))
        connection.execute("DELETE FROM systems WHERE guild_id=?", (guild_id,))
        connection.execute("DELETE FROM undo_actions WHERE guild_id=?", (guild_id,))
        connection.execute("DELETE FROM pages WHERE guild_id=?", (guild_id,))
        connection.execute("DELETE FROM dashboard WHERE guild_id=?", (guild_id,))



def set_dashboard_channel(guild_id, channel_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        INSERT INTO dashboard (guild_id, name, channel_id, message_id)
        VALUES (?, 'dashboard_channel', ?, NULL)
        ON CONFLICT(guild_id, name) DO UPDATE SET channel_id = excluded.channel_id
        """,
        (guild_id, channel_id),
    )
    db.commit()
    db.close()


def get_dashboard_channel(guild_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        SELECT channel_id
        FROM dashboard
        WHERE guild_id = ? AND name = 'dashboard_channel'
        """,
        (guild_id,),
    )
    row = cursor.fetchone()
    db.close()
    return None if row is None else row[0]


def set_dashboard_message(guild_id, name, channel_id, message_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        INSERT INTO dashboard (guild_id, name, channel_id, message_id)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(guild_id, name) DO UPDATE SET
            channel_id = excluded.channel_id,
            message_id = excluded.message_id
        """,
        (guild_id, name, channel_id, message_id),
    )
    db.commit()
    db.close()


def get_dashboard_message(guild_id, name):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        SELECT channel_id, message_id
        FROM dashboard
        WHERE guild_id = ? AND name = ?
        """,
        (guild_id, name),
    )
    row = cursor.fetchone()
    db.close()
    return row


def get_dashboard_messages(guild_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        SELECT name, channel_id, message_id
        FROM dashboard
        WHERE guild_id = ?
            AND name NOT IN ('dashboard_channel', 'dashboard_use_emojis')
        """,
        (guild_id,),
    )
    rows = cursor.fetchall()
    db.close()
    return rows


def replace_dashboard_messages(guild_id, messages):
    """Commit a complete ordered-directory mapping after successful updates."""
    with transaction(write=True) as db:
        db.execute("DELETE FROM dashboard WHERE guild_id=? AND name NOT IN ('dashboard_channel', 'dashboard_use_emojis')", (guild_id,))
        db.executemany(
            "INSERT INTO dashboard (guild_id, name, channel_id, message_id) VALUES (?, ?, ?, ?)",
            [(guild_id, name, channel_id, message_id) for name, channel_id, message_id in messages],
        )


def clear_dashboard_messages(guild_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        DELETE FROM dashboard
        WHERE guild_id = ?
            AND name NOT IN ('dashboard_channel', 'dashboard_use_emojis')
        """,
        (guild_id,),
    )
    db.commit()
    db.close()


def get_page(guild_id, category):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        SELECT current_page
        FROM pages
        WHERE guild_id = ? AND category = ?
        """,
        (guild_id, category),
    )
    row = cursor.fetchone()
    db.close()
    return 0 if row is None else max(0, row[0] or 0)


def set_page(guild_id, category, current_page):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        """
        INSERT INTO pages (guild_id, category, current_page)
        VALUES (?, ?, ?)
        ON CONFLICT(guild_id, category) DO UPDATE SET current_page = excluded.current_page
        """,
        (guild_id, category, max(0, current_page)),
    )
    db.commit()
    db.close()


def move_page(guild_id, category, delta, page_count):
    current_page = get_page(guild_id, category)
    page_count = max(1, page_count)
    next_page = (current_page + delta) % page_count
    set_page(guild_id, category, next_page)
    return next_page
