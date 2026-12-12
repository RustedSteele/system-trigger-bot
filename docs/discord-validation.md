# Live Discord validation

Status: **live checks pending**. Offline tests pass, and the user reports the bot
is connected and working, and confirms the full-width rows look good on mobile.
The new guide cards, full-context entries, and emoji inputs need live checks.

Use a test server and the new application/token, configuration, and database.

## Appearance

Perform these on both desktop and an actual mobile client, including a narrow
desktop window and realistic long names/Unicode values:

- [ ] The title shows the System emoji and name; its card letter appears in the
      footer directly above the page count, with horizontal dividers retained.
- [ ] Each page has a Trigger ┃ Member ┃ SubSystem header.
- [ ] Each full-width row reads ID · Trigger ┃ Member ┃ SubSystem, with no
      independently squeezed columns, fixed-width padding, or code block.
- [ ] Long rows wrap legibly across the available card width.
- [ ] Heavy separators clearly distinguish values in the mobile font.
- [ ] Missing SubSystems display None within their correct row.
- [ ] References remain readable on every page.
- [ ] The page size is comfortable; lower it if needed.
- [ ] Forty short or medium-length records fit when their complete text fits
      Discord's limits; long rows paginate earlier, without shortening text.
- [ ] All values appear in full on the cards without shortened previews or
      lookup instructions. Long entries paginate earlier instead of losing text.
- [ ] Page and entry counts are correct; Previous/Next update the same message.
- [ ] The first card has no letter and shows the requested large `##` notice.
- [ ] System cards follow in letter order; the unlettered command guide is last.
- [ ] Phone-keyboard emoji can be typed/pasted in the emoji field, including
      flags, skin-tone variants, and joined emoji, without a preset menu.
- [ ] Record wrapping and Unicode issues on both clients; do not claim exact
      alignment, predictable line counts, or completed live tests from payloads.

## Behavior

- [ ] Post twice; existing message IDs remain unchanged.
- [ ] Refreshing again without changes reports the cards as already current,
      without updating their edit timestamps.
- [ ] Editing one System updates that card while other cards and guides keep
      their existing edit timestamps.
- [ ] After restarting with unchanged cards, persistent buttons still work.
- [ ] Any rate-limit warning appears once and the library retries after the
      requested wait; genuine batches of changes can still need pauses.
- [ ] On the first upgrade, old message positions are reused for the ordered
      notice, Systems, and command guide; entry IDs remain unchanged.
- [ ] Adding a System keeps the command guide at the bottom.
- [ ] `/help` privately shows the same commands and descriptions as that guide.
- [ ] The layout command is absent after command sync, including in `/help` and
      the public command guide.
- [ ] `/edit_card card:A` opens a prefilled name-and-emoji form; saving updates
      only that System card, while its letter and entries stay fixed.
- [ ] On a disposable test directory, `/clear_directory` first shows its scope
      and an expiring private code. It removes nothing until the administrator
      types that code back into the command's confirmation_code field.
- [ ] Wrong, expired, other-user, and other-server clear codes remove nothing.
- [ ] Confirmed clearing removes the test directory and its saved data, while
      the channel and unrelated messages remain. Restarting does not repost it.
- [ ] A simulated message-deletion failure keeps directory data saved and
      permits restoration through `/refresh_directory`.
- [ ] Add/edit/remove a trigger; the card updates in place.
- [ ] Delete the only entry on a last page; the saved page clamps correctly.
- [ ] Edit, remove, and undo entries; references remain stable.
- [ ] `/edit_trigger reference:A1` opens a prefilled form without asking for a
      System, trigger name, or member name to identify the entry.
- [ ] The form contains Trigger, Member, and SubSystem values only; the separate
      entry ID appears in its title. Submitting keeps the same ID and updates
      its persistent card. Cancelling does not change data.
- [ ] Restart; public pages and persistent buttons still work.
- [ ] Delete one card message and refresh; only that message is recreated.
- [ ] Deny Read Message History temporarily; refresh fails without duplicating
      the card. Restore permission and refresh again.
- [ ] Default `/directory` responses are private and pagination leaves public
      page positions unchanged.
- [ ] Confirmations and errors are ephemeral.
- [ ] Members without Manage Server cannot change or publish records.
- [ ] Directory channel visibility matches the administrator's intent.
- [ ] A second server has independent Systems, entries, references, and pages.

Record client versions, screenshots, and results here after performing checks.
