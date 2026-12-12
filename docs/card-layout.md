# Card appearance and full-width rows

The user approved replacing rigid three-column cards with compact full-width
rows after finding the columns cramped on mobile. This update supersedes the
original requirement for three side-by-side `inline=True` fields. It preserves
the Trigger ┃ Member ┃ SubSystem relationship within each entry.

Status: offline tests pass. The user confirms the row layout looks good on
mobile. The new guide cards and emoji inputs still need a live check.

## Current structure

Each System retains its own persistent embed with a prominent System name,
a card letter directly above the page count, decorative dividers, entry counts, and Previous/Next
buttons. The description contains a header and one logical row per entry:

An unlettered embed appears first, with the description
`## Basic Command List At Bottom - Or Use /help`. The last embed is an
unlettered Basic Command List, shared with `/help`. These do not consume System
letters or entry IDs. New Systems are inserted before the command guide by
reusing message positions and appending the extra slot required.

```text
🖥️ SYSTEM NAME

━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Trigger ┃ Member ┃ SubSystem
A1 · Door knock ┃ Alex ┃ Core
A2 · Thunder ┃ Morgan ┃ North
A3 · Raised voices ┃ Sam ┃ None

━━━━━━━━━━━━━━━━━━━━━━━━━━━━
(Card A)
Page 1 of 3 | 47 Entries

[Previous] [Next]
```

This is a structural example. Actual cards use normal wrapping description text,
not a monospaced code block or padded table. Entry IDs are formatted distinctly
with inline code. The three values stay in the required order in each row, with
`None` for a missing SubSystem. Field labels are not repeated for every record.
Heavy `┃` separators make the divisions clearer without increasing row spacing.

## Capacity and readability

- Target 40 entries per page by default, configurable from 1 to 40.
- Pack consecutive records in their stored order, starting a new page when the
  count target or Discord's description/field character limits are reached.
- Use the available description space; the old 1,800-unit readability budget
  has been removed. Validate complete payloads, including Unicode and Markdown.
- Use smaller pages for long entries rather than squeezing three independent
  columns or shrinking text.
- Display the complete Trigger, Member, and SubSystem values. Start a new page
  when necessary; never shorten an entry or require a lookup for its context.
- `/edit_trigger reference:A1` opens a prefilled form using only the separate ID.
- Never truncate or renumber entry IDs when paging or editing.
- Treat card line counts and wrapping as client-dependent. Do not claim exact
  alignment or completed desktop/mobile validation from offline payload tests.

## Persistence and upgrade

The one-time version 1 → 2 database upgrade converts old per-System inline/table
settings to rows. Default configuration and local environment settings now use
rows and a 40-entry target. Existing entries, references, undo history, page keys,
and message locations are preserved. The bot clamps out-of-range saved pages and
edits its existing messages on startup.

The layout-switching slash command has been removed. Older inline/table values
remain supported internally for stored-data compatibility, with a 12-entry
ceiling and earlier pagination to keep complete values within field limits.

Version 3 adds a stored System emoji, defaulting to 🖥️ for existing Systems.
`/add_system name emoji` and `/rename_system card name emoji` accept a free-text
keyboard emoji. Joined emoji, flags, and skin tones remain intact. There are no
preset emoji choices; `emoji:none` removes an icon.

`/edit_card card:A` opens a prefilled name-and-emoji form for that System card.
Entry editing stays separate through `/edit_trigger reference:A1`. Neither form
changes card letters or entry references.

`/clear_directory` first issues a private, expiring confirmation code. Only a
second invocation with that code clears the current server's Systems, entries,
pages, undo history, message registrations, channel setting, and posted directory
cards. It preserves the channel and unrelated messages. The code is bound to the
requesting administrator and server; changing the directory invalidates it.
