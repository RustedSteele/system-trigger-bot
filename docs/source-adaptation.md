# Movie Night foundation

Source: `C:\Bot Projects\MovieNight Discord Bot`.

Copied before editing: `bot.py`, `database.py`, `requirements.txt`, `Procfile`,
`setup_database.py`, and `.gitignore`.

The original `.env`, `config.json`, databases, archives, backups, and Python caches
were not copied or used as runtime state. New configuration and an environment
template were created here. No original token was read or displayed.

| Original foundation | System Trigger adaptation |
| --- | --- |
| Guild-scoped SQLite storage | Independent schema, still scoped by guild. |
| `dashboard` mappings and `pages` table | Retained with one `system:<letter>` key per System. |
| Database channel/message/page helper functions | Copied from `database.py`; emoji setting helpers removed. |
| `DashboardPageButton` / `DashboardPageView` | Adapted for System cards, a new custom-ID namespace, and separate private pages. |
| Previous/Next modulo movement | Retained, with page clamping after deletions. |
| Fetch stored message and call `message.edit` | Retained; repeat publication updates instead of deleting/reposting. |
| Ephemeral confirmations | Retained, including deferring before network work. |
| Stable numeric record IDs | Adapted to stored per-System references such as A1. |
| Undo action log | Adapted to trigger additions, edits, and removals. |
| Local environment loader | Anchored to this project and restricted to `SYSTEM_TRIGGER_*` settings. |

Persistent views are registered in `setup_hook` inside the running event loop.
Message IDs and pages load on restart. Per-guild locks serialize mutations,
public pagination, and message refreshes. Reference allocation uses a single
SQLite transaction.

Database version 2 adopts the approved full-width row layout on first startup.
Only older per-System layout settings and the schema marker change; the migration
preserves all records, references, undo history, saved pages, and message IDs.
Current page counts are computed from the complete formatted entry text and clamp
saved page positions when necessary.

Version 3 adds free-text emoji to Systems, using 🖥️ for existing rows. Complete
entry values now appear on the cards, and the separate lookup command is removed.
The ordered directory includes two additional unlettered embeds: a header and a
command guide shared with `/help`. On the first upgrade, existing message slots
are reused in chronological order and extra slots are appended. This can change
which message belongs to a System, but entry IDs and data remain stable. Routine
updates preserve the assigned message mapping. Temporary slot aliases allow an
interrupted ordering update to be retried without losing track of existing posts.

Card metadata can now be edited with a private prefilled `/edit_card` form. Layout
selection has been removed from commands. A fully clearing command uses a
single-use, five-minute, administrator-and-server-bound typed confirmation code.
It preflights registered messages, deletes only the bot's own directory posts,
then resets that server's data transactionally. A directory snapshot prevents a
confirmation from applying to data changed since the code was issued. Internal
SQLite IDs are not recycled, so old edit forms cannot overwrite new Systems or
entries after a clear. No database schema upgrade is needed for these commands.

Directory refreshes now compare controlled embed fields and button components
against fetched messages. Unchanged posts do not issue PATCH requests. Server
component IDs and embed metadata are excluded from the comparison; persistent
views are still registered when an edit is skipped. Actual content/button changes
and missing buttons are repaired normally. The bot uses the root logging handler
and disables the library's additional handler to avoid duplicate console lines.

Private local audit records captured relative paths and SHA-256 hashes before
copying, including the original database. These audit records are excluded from
the public repository. No original source file was executed or imported during
inspection. Only adapted workspace files are executed by setup and tests.
