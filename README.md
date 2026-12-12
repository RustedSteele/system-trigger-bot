# System Trigger Bot

A Discord bot for a spoiler directory, adapted from the author's Movie Night
bot. It uses its own token, configuration, and database.

Each System has one persistent message with a card letter and compact, full-width
rows in **Trigger ┃ Member ┃ SubSystem** order. Each row looks like
`A1` · Door knock ┃ Alex ┃ Core, and uses the card's available width. References
such as `A1` remain stable across pagination, edits, deletions, and restarts.
The title shows the System's emoji and name. Its `(Card A)` label appears in the
footer directly above the page count.
This is a spoiler directory: cards show the complete entries so members know
what to put behind spoiler tags. There are no shortened previews or lookup step.

The directory is ordered as an unlettered notice, System cards A/B/C, then an
unlettered command guide. The notice reads:
`## Basic Command List At Bottom - Or Use /help`. `/help` shows the same command
guide privately.

## Setup

Requires Python 3.10 or later.

```powershell
git clone https://github.com/RustedSteele/system-trigger-bot.git
cd system-trigger-bot
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Create a **separate Discord application and bot**, then put its new token in
this project's `.env` as `SYSTEM_TRIGGER_BOT_TOKEN`. Do not reuse the Movie Night
token. Keep the new token in the ignored `.env`, never in `.env.example`.
The new bot does not read `MOVIE_NIGHT_*` environment variables or the original
configuration, and the original bot's credentials have not been copied.

Install the new application in the intended server with the `bot` and
`applications.commands` scopes. Directory channels need View Channel, Send
Messages, Embed Links, and Read Message History permissions for this bot.
Creating a channel additionally requires Manage Channels. Privileged Message
Content and Server Members intents are not required.

```powershell
python setup_database.py
python bot.py
```

The default database is `database/system_trigger.db` inside this project,
regardless of the shell's current directory. Startup initializes a new database
when needed or opens existing data. Runtime data and `.env` are ignored by Git.
Use persistent storage when hosting.

## First directory

1. Run `/add_system name:Example System emoji:🌙` to create Card A. The emoji
   field is optional and accepts typing or pasting from your phone keyboard.
2. Run `/add_trigger card:A trigger:Trigger One member:Member One subsystem:SubSystem A`.
3. Add more triggers; omit `subsystem` to display `None`.
4. Choose a channel with `/set_directory_channel`, or create
   `#system-trigger-directory` with `/create_directory_channel`.
5. Run `/post_directory`. It posts the notice, one message per System, and the
   command guide. Repeating it edits existing messages and creates missing ones.

Changes automatically refresh the directory. Public Previous/Next buttons update
the existing message, store the page in SQLite, and wrap at the first/last page,
as in the original bot. Restarting restores button handlers and refreshes existing
cards without reposting them.

Refreshes compare the existing text and buttons before editing. Cards already
up to date are skipped, so a change to one System does not rewrite every card.
The refresh confirmation reports how many cards were created, updated, or already
current. Startup uses the same comparison and restores persistent buttons even
when no edit is needed.

Discord can still rate-limit a batch of genuinely changed cards. A 429 warning
with a retry delay means the Discord library is waiting before retrying; it is
not a signal to repeatedly restart or refresh. Console logging uses one handler
so the same warning is not printed twice.

## Commands

| Command | Behavior |
| --- | --- |
| `/systems` | Privately list System names and card letters. |
| `/directory card show` | Private paginated card by default. `show:True` publishes/updates its persistent public card and replies privately with its link. |
| `/help` | Privately show commands. |
| `/add_system name emoji` | Assign the next card letter: A–Z, then AA, AB, etc. Type/paste an optional emoji. |
| `/rename_system card name emoji` | Update the name, emoji, or both while keeping the letter and entry IDs. |
| `/edit_card card` | Open a prefilled form for that System card's name and keyboard emoji. |
| `/add_trigger card trigger member subsystem` | Add a record and allocate its next reference. |
| `/edit_trigger reference` | Open a prefilled edit form using only an entry ID such as A1. Optional command fields still support direct updates. |
| `/remove_trigger reference` | Remove an entry without renumbering others. |
| `/undo` | Undo this server's latest trigger addition, edit, or removal. |
| `/set_directory_channel channel` | Choose a channel before publishing cards. |
| `/create_directory_channel` | Create a channel with sending disabled for the default role. Visibility inherits server permissions. |
| `/post_directory` | Publish the notice, System cards, and command guide in order. |
| `/refresh_directory` | Refresh cards and recover individually deleted messages. |
| `/clear_directory confirmation_code` | Issue a private confirmation code, then type it back to permanently clear this server's directory. |

Changes, publication, and channel management require Manage Server, enforced
at runtime and in default command permissions. Members can use private read
commands and browse accessible public cards. Configure directory visibility with
Discord channel permissions. Private pagination is independent of public pages,
restricted to its requesting user, and lasts 15 minutes. Command confirmations
and errors are ephemeral.

Systems, records, numbering, undo history, pages, and message IDs are separated by
server. References are not recycled after removal or undo; gaps are expected.
Undo covers trigger data changes, not System names, layouts, or channel settings.

### Editing an individual card

Run `/edit_card card:A` in Discord. Its prefilled form lets you change the
System name and paste an emoji from your keyboard. Leaving emoji blank removes
it. Saving updates that card without changing its letter or its entries.
Use `/edit_trigger reference:A1` to edit an individual entry within the card.
Card forms expire after 15 minutes and reject stale values if the card was
changed or replaced while the form was open.

Layout selection has been removed from slash commands and the command guide.

### System emojis

The `emoji` parameter is a free-text input, with no dropdown or preset choices.
Standard phone-keyboard emoji, including flags, skin tones, and joined emoji,
are preserved. Examples in Discord:

- `/add_system name:My System emoji:🌙`
- `/rename_system card:A emoji:👩🏽‍💻` changes only the icon.
- `/rename_system card:A name:New Name emoji:🦋` changes both.
- `/rename_system card:A emoji:none` removes the icon.

Omitting emoji while creating a System uses 🖥️; omitting it during an update
preserves the current icon. Emoji text accepts up to 32 UTF-16 units without
spaces, enough for standard joined keyboard emoji.

### Editing by entry ID

In Discord, run `/edit_trigger reference:A1` to open the entry's prefilled form.
The reference is the only identifier needed: no System name, trigger text, or
member name is required. Edit Trigger, Member, or SubSystem, then submit. Leave
SubSystem blank in the form to clear it. The ID is separate from the stored text
and cannot be edited in the form. Directory cards display it distinctly as
`A1` · Trigger text ┃ Member ┃ SubSystem in one full-width row.

You can also update one field directly, for example
`/edit_trigger reference:A1 member:New Name`. Omitted fields remain unchanged;
use `subsystem:None` to clear a SubSystem in a direct command. Cancelling a form
makes no changes. If another edit changes the record while a form is open, the
form asks you to reopen it rather than overwriting the newer values.

### Fully clearing a directory

Run `/clear_directory` without a code. The bot privately shows the number of
Systems, entries, and registered messages that will be removed, and issues a
random confirmation code. Run the command again, placing that exact code in
the `confirmation_code` field. Nothing is removed by the initial request.

The code expires in five minutes, works only for the requesting administrator
in that server, and can be used once. Bot restarts invalidate pending codes.
If the directory changes after the code was issued, request a new code so the
confirmation describes the current data. Manage Server is required at both
steps.

A confirmed clear permanently removes this server's Systems, entries, saved
pages, undo history, directory message registrations, and directory channel
setting. It deletes the bot's registered notice, System cards, and command guide.
The Discord channel and unrelated messages remain. This operation cannot be
undone. New Systems start at Card A and entries at A1 again.

The bot checks access to all registered messages before deleting any, and clears
the database only after the message deletions succeed. If Discord fails partway
through deletion, the data remains saved; `/refresh_directory` can restore the
missing posts. A failed attempt consumes its code, so request a new one to retry.
After a successful clear, `/add_system` and `/set_directory_channel` start a new
directory. The old directory stays cleared across restarts.

After installing this code change, stop the running bot with Ctrl+C in its
PowerShell window and run `python bot.py` again. The bot upgrades the layout
settings automatically and refreshes the directory on startup. The first upgrade
reuses existing message positions to place the notice above the Systems and the
guide below them, appending only the extra messages needed. System message links
may change during this one-time reordering; entry IDs and data stay fixed.
Adding a System keeps the command guide last. Later routine updates edit the
same messages. Interrupted ordering repairs can be retried with
`/refresh_directory` without duplicating cards.

## Layout and readability

The default targets **40 entries per page**, configurable from 1 to 40. Cards
use a single full-width description with a Trigger ┃ Member ┃ SubSystem header
on every page. Rows use normal wrapping text without fixed-width padding or
code blocks, so each entry can use the card's available width on a phone. Heavy
`┃` separators distinguish the values without adding blank lines or padding.

Pagination packs records in their stored order. It starts a new page at the
40-entry target or Discord's text limits, whichever is reached first. The old
1,800-unit readability budget has been removed so entries can fill the available
description space. Forty short or medium-length entries can fit on one page;
long entries produce smaller pages before the 4,096-character description limit.
Unicode and Markdown formatting are included in the payload measurement. The
6,000-character total embed limit is also checked before posting. Totals and
Previous/Next reflect the resulting page boundaries.

All three values are displayed completely; there is no separate lookup command.
Long entries produce smaller pages rather than losing text. Entry IDs remain
visible for editing and removal. System names accept up to 100
characters; trigger, member, and SubSystem accept up to 300 each. Whitespace
is normalized to keep entries on one logical line; Discord may wrap that line.

This replaces the earlier rigid-column requirement with the approved row
layout after mobile readability feedback. Older version-1 per-System inline/table
choices adopt rows on upgrade, preserving records, references, undo history, and
page keys. Saved page numbers clamp to the current page count.
The row layout is the normal presentation. Older inline/table settings are
retained internally for compatibility, with a 12-entry ceiling and earlier
pagination to keep full values within field limits. There is no command for
switching layouts.
Actual desktop/mobile wrapping still needs checking; see
[live validation](docs/discord-validation.md).

## Configuration

This project's `config.json` is independent. Environment variables override it.
The token is read only from `SYSTEM_TRIGGER_BOT_TOKEN`, never from JSON.

| Environment variable | Default / purpose |
| --- | --- |
| `SYSTEM_TRIGGER_BOT_TOKEN` | Required new bot token; no default. |
| `SYSTEM_TRIGGER_DATABASE_PATH` | `database/system_trigger.db`, relative to this project. |
| `SYSTEM_TRIGGER_ENTRIES_PER_PAGE` | `40`, allowed range 1–40; long rows produce smaller pages when they reach text limits. |
| `SYSTEM_TRIGGER_CARD_LAYOUT` | `rows` by default; `inline` and `table` are legacy options. Per-System choices override this default. |
| `SYSTEM_TRIGGER_TEST_GUILD_ID` | Optional development server ID for server-specific rather than global command sync. |

Database paths inside the original Movie Night folder are rejected. Existing
databases without the System Trigger schema marker are rejected without migration.
Moving already-posted cards between channels is not implemented: the channel
command refuses to leave existing cards behind. An individually deleted card is
recreated by `/refresh_directory`; recovery after deletion of the entire channel
is not yet implemented.

## Verification and scope

```powershell
python -m unittest discover -s tests -v
```

The offline tests use temporary databases and mocked Discord calls. They cover
storage isolation, concurrent allocation, stable references, ordered rows,
adaptive page boundaries, complete entry text, payload limits, sanitization,
emoji migration, joined keyboard emoji, ordered guide cards, interrupted ordering
recovery, card edit forms, typed clear confirmations, expiry and ownership,
clear failure recovery, server isolation, undo, ephemeral replies, restart
registration, skipped unchanged cards, button repairs, and selective message edits.
They do not verify
Discord's desktop/mobile rendering. The user reports the bot is connected and
working and the row layout looks good on mobile. The newly added guide cards and
emoji inputs have been verified offline; their live appearance still needs a check.

The bot keeps the Movie Night foundation's pagination, stable numbering,
ephemeral commands, and persistent updates, adapted for the spoiler directory
described in this chat. Members and SubSystems are text values.

See [card requirements](docs/card-layout.md) and
[source adaptation notes](docs/source-adaptation.md).
