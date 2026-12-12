"""System Trigger Bot, adapted from the user's Movie Night Discord bot.

Retains guild-scoped pages, persistent buttons, ephemeral replies, and editing
stored dashboard messages. Movie lists and picker rotation are replaced by
Systems and trigger records; no Movie Night settings or data are imported.
"""

import asyncio
from collections import defaultdict
import logging
import secrets
import sqlite3
import time
from dataclasses import dataclass

import discord
from discord import app_commands

import database as db
from cards import build_card, paginate
from directory_guide import HEADER_KEY, COMMANDS_KEY, build_header_embed, build_commands_embed
from settings import load_settings

settings = load_settings()
log = logging.getLogger("system_trigger")
guild_locks = defaultdict(asyncio.Lock)
CLEAR_CODE_TTL = 300


@dataclass(frozen=True)
class ClearChallenge:
    code: str
    expires: float
    revision: str


pending_clears = {}


def system_card(guild_id, letter, requested_page=None):
    system = db.get_system(guild_id, letter)
    key = db.page_key(letter)
    layout = system["layout"] or settings.card_layout
    saved_page = db.get_page(guild_id, key)
    page = paginate(
        db.get_triggers(guild_id, letter),
        saved_page if requested_page is None else requested_page,
        settings.entries_per_page,
        letter=db.card_letter(system["card_number"]), layout=layout,
    )
    if requested_page is None and page.index != saved_page:
        db.set_page(guild_id, key, page.index)
    return build_card(system, page, layout), page


async def send_private(interaction, text):
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


class DashboardPageButton(discord.ui.Button):
    def __init__(self, guild_id, letter, direction, label):
        super().__init__(
            label=label,
            style=discord.ButtonStyle.secondary,
            custom_id=f"system_trigger:{guild_id}:{letter}:{direction}",
        )
        self.delta = -1 if direction == "prev" else 1

    async def callback(self, interaction: discord.Interaction):
        view = self.view
        try:
            if interaction.guild_id != view.guild_id:
                await send_private(interaction, "This card belongs to a different server.")
                return
            if view.owner_id is not None:
                if interaction.user.id != view.owner_id:
                    await send_private(interaction, "Open your own private card with /directory.")
                    return
                _, page = system_card(view.guild_id, view.letter, view.private_page)
                next_page = (page.index + self.delta) % page.count
                embed, page = system_card(view.guild_id, view.letter, next_page)
                view.private_page = page.index
                await interaction.response.edit_message(embed=embed, view=view)
                return

            stored = db.get_dashboard_message(view.guild_id, db.page_key(view.letter))
            if stored is None or interaction.message is None or interaction.message.id != stored[1]:
                await send_private(interaction, "This card is no longer the registered directory message. Use /directory.")
                return
            # Acknowledge before network work; serialize each public page change
            # with edits and refreshes so late responses cannot overwrite it.
            await interaction.response.defer(ephemeral=True)
            async with guild_locks[view.guild_id]:
                _, page = system_card(view.guild_id, view.letter)
                db.move_page(view.guild_id, db.page_key(view.letter), self.delta, page.count)
                await refresh_dashboard_message(view.guild_id, view.letter)
        except ValueError as error:
            await send_private(interaction, str(error))
        except discord.HTTPException:
            log.exception("Could not change directory page in guild %s", view.guild_id)
            await send_private(interaction, "I could not update that card. Check my channel access, then use /refresh_directory.")


class DashboardPageView(discord.ui.View):
    def __init__(self, guild_id, letter, owner_id=None):
        # Public views persist across restarts; private views last 15 minutes.
        super().__init__(timeout=None if owner_id is None else 900)
        self.guild_id = guild_id
        self.letter = db.card_letter(db.card_number(letter))
        self.owner_id = owner_id
        self.private_page = 0
        self.add_item(DashboardPageButton(guild_id, self.letter, "prev", "Previous"))
        self.add_item(DashboardPageButton(guild_id, self.letter, "next", "Next"))


class TriggerClient(discord.Client):
    async def setup_hook(self):
        # Movie Night registered persistent views at module scope. Register
        # them inside the running loop, and rebuild from this bot's database.
        for system in db.get_all_systems():
            letter = db.card_letter(system["card_number"])
            stored = db.get_dashboard_message(system["guild_id"], db.page_key(letter))
            if stored is not None:
                self.add_view(DashboardPageView(system["guild_id"], letter), message_id=stored[1])
        if settings.test_guild_id:
            guild = discord.Object(id=settings.test_guild_id)
            tree.copy_global_to(guild=guild)
            await tree.sync(guild=guild)
        else:
            await tree.sync()


client = TriggerClient(intents=discord.Intents.default(), allowed_mentions=discord.AllowedMentions.none())
tree = app_commands.CommandTree(client)


async def get_channel(channel_id):
    # Adapted from Movie Night; Forbidden is surfaced rather than being
    # mistaken for a deleted message and causing a duplicate directory card.
    channel = client.get_channel(channel_id)
    if channel is not None:
        return channel
    try:
        return await client.fetch_channel(channel_id)
    except discord.NotFound:
        return None


def embed_state(embed):
    # Compare the fields this bot controls; Discord can add transport metadata
    # such as flags/type that must not force another identical message edit.
    data = embed.to_dict()
    return {key: data[key] for key in ("title", "description", "color", "footer", "fields") if key in data and data[key] != []}


def component_state(components):
    result = []
    for component in components:
        data = component if isinstance(component, dict) else component.to_dict()
        state = {key: value for key, value in data.items() if key != "id" and value is not None}
        if state.get("type") == 2:
            state.setdefault("disabled", False)
        if "components" in state:
            state["components"] = component_state(state["components"])
        result.append(state)
    return result


async def edit_directory_message(message, embed, view):
    existing = getattr(message, "embeds", [])
    same_embed = len(existing) == 1 and embed_state(existing[0]) == embed_state(embed)
    expected_components = view.to_components() if view is not None else []
    same_components = component_state(getattr(message, "components", [])) == component_state(expected_components)
    if not getattr(message, "content", "") and same_embed and same_components:
        if view is not None:
            # A recovered/reordered message can already display the right
            # buttons even when startup registered its old message mapping.
            client.add_view(view, message_id=message.id)
        return False
    await message.edit(content=None, embed=embed, view=view)
    return True


async def refresh_dashboard_message(guild_id, letter, create_missing=False):
    key = db.page_key(letter)
    stored = db.get_dashboard_message(guild_id, key)
    message = None
    if stored is not None:
        channel = await get_channel(stored[0])
        if channel is None:
            raise ValueError("A directory channel no longer exists. Check the directory channel configuration.")
        try:
            message = await channel.fetch_message(stored[1])
        except discord.NotFound:
            pass
    embed, _ = system_card(guild_id, letter)
    view = DashboardPageView(guild_id, letter)
    if message is not None:
        changed = await edit_directory_message(message, embed, view)
        return "updated" if changed else "unchanged"
    if not create_missing:
        return "missing"
    channel_id = db.get_dashboard_channel(guild_id)
    if channel_id is None:
        return "missing"
    channel = await get_channel(channel_id)
    if channel is None or getattr(channel, "guild", None) is None or channel.guild.id != guild_id:
        raise ValueError("The directory channel is unavailable. Use /set_directory_channel.")
    message = await channel.send(embed=embed, view=view)
    db.set_dashboard_message(guild_id, key, channel.id, message.id)
    return "created"


async def refresh_dashboard_for_guild(guild_id, create_missing=True):
    counts = {"updated": 0, "created": 0, "missing": 0, "unchanged": 0}
    channel_id = db.get_dashboard_channel(guild_id)
    systems = db.get_systems(guild_id)
    if channel_id is None:
        counts["missing"] = len(systems) + 2
        return counts
    channel = await get_channel(channel_id)
    if channel is None or getattr(channel, "guild", None) is None or channel.guild.id != guild_id:
        raise ValueError("The directory channel is unavailable. Use /set_directory_channel.")

    posts = [(HEADER_KEY, build_header_embed(), None)]
    for system in systems:
        letter = db.card_letter(system["card_number"])
        embed, _ = system_card(guild_id, letter)
        posts.append((db.page_key(letter), embed, DashboardPageView(guild_id, letter)))
    posts.append((COMMANDS_KEY, build_commands_embed(), None))

    # Message positions cannot be inserted ahead of the old first card. Reuse
    # ordered message slots, then append only the additional slots required.
    # Temporary aliases preserve every slot if a Discord request fails midway.
    messages = {}
    for _, stored_channel, message_id in db.get_dashboard_messages(guild_id):
        if stored_channel != channel_id:
            raise ValueError("Directory messages are registered in another channel.")
        if message_id in messages:
            continue
        try:
            messages[message_id] = await channel.fetch_message(message_id)
        except discord.NotFound:
            pass
    slots = [messages[message_id] for message_id in sorted(messages)]
    if not create_missing:
        # Read-only reconciliation mode: do not repurpose slots when missing
        # cards cannot be created to finish the ordered directory.
        for key, embed, view in posts:
            stored = db.get_dashboard_message(guild_id, key)
            if stored is None or stored[1] not in messages:
                counts["missing"] += 1
                continue
            changed = await edit_directory_message(messages[stored[1]], embed, view)
            counts["updated" if changed else "unchanged"] += 1
        return counts

    for message_id in messages:
        db.set_dashboard_message(guild_id, f"directory:slot:{message_id}", channel_id, message_id)
    assigned = []
    for index, (key, embed, view) in enumerate(posts):
        if index < len(slots):
            message = slots[index]
            changed = await edit_directory_message(message, embed, view)
            counts["updated" if changed else "unchanged"] += 1
        else:
            message = await channel.send(embed=embed, view=view)
            counts["created"] += 1
        db.set_dashboard_message(guild_id, key, channel_id, message.id)
        assigned.append((key, channel_id, message.id))
    db.replace_dashboard_messages(guild_id, assigned)
    return counts


@client.event
async def on_ready():
    log.info("Logged in as %s. System Trigger slash commands synced.", client.user)
    # Reconcile saved changes and add the guide cards after upgrading.
    for guild in client.guilds:
        try:
            async with guild_locks[guild.id]:
                await refresh_dashboard_for_guild(guild.id)
        except (discord.HTTPException, ValueError):
            log.exception("Could not refresh directory for guild %s on startup", guild.id)


async def apply_change(interaction, change, success_message):
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with guild_locks[interaction.guild_id]:
        try:
            result = change()
        except ValueError as error:
            await send_private(interaction, str(error))
            return
        text = success_message(result)
        try:
            counts = await refresh_dashboard_for_guild(interaction.guild_id)
            if counts["missing"]:
                text += " Use /post_directory to publish the System cards."
        except (discord.HTTPException, ValueError):
            log.exception("Saved change but could not refresh guild %s", interaction.guild_id)
            text += " Saved to the database, but a card could not be updated. Check my channel permissions and use /refresh_directory."
        await send_private(interaction, text)


def admin_command(name, description):
    def decorate(callback):
        callback = app_commands.checks.has_permissions(manage_guild=True)(callback)
        callback = app_commands.default_permissions(manage_guild=True)(callback)
        callback = app_commands.guild_only()(callback)
        return tree.command(name=name, description=description)(callback)
    return decorate


class TriggerEditModal(discord.ui.Modal):
    def __init__(self, guild_id, owner_id, row):
        self.reference = f"{db.card_letter(row['card_number'])}{row['reference_number']}"
        super().__init__(title=f"Edit entry {self.reference}", timeout=900)
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.original = dict(row)
        self.trigger_input = discord.ui.TextInput(label="Trigger", default=row["trigger"], max_length=300)
        self.member_input = discord.ui.TextInput(label="Member", default=row["member"], max_length=300)
        self.subsystem_input = discord.ui.TextInput(
            label="SubSystem", default=row["subsystem"] or "", required=False,
            placeholder="Leave blank for None", max_length=300,
        )
        for field in (self.trigger_input, self.member_input, self.subsystem_input):
            self.add_item(field)

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or interaction.user.id != self.owner_id:
            await send_private(interaction, "Open your own edit form with /edit_trigger and the entry ID.")
            return False
        if not interaction.permissions.manage_guild:
            await send_private(interaction, "You need Manage Server to edit entries.")
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction):
        await apply_change(
            interaction,
            lambda: db.edit_trigger(
                self.guild_id, self.reference,
                trigger=self.trigger_input.value, member=self.member_input.value,
                subsystem=self.subsystem_input.value.strip() or "None",
                changed_by=interaction.user.id, expected_record=self.original,
            ),
            lambda _: f"Updated {self.reference}.",
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        log.error("Edit form failed in guild %s", self.guild_id, exc_info=(type(error), error, error.__traceback__))
        await send_private(interaction, "The edit could not finish. Check the bot console before retrying.")


class CardEditModal(discord.ui.Modal):
    def __init__(self, guild_id, owner_id, system):
        self.letter = db.card_letter(system["card_number"])
        super().__init__(title=f"Edit Card {self.letter}", timeout=900)
        self.guild_id, self.owner_id = guild_id, owner_id
        self.original = dict(system)
        self.name_input = discord.ui.TextInput(label="System name", default=system["name"], max_length=100)
        self.emoji_input = discord.ui.TextInput(
            label="Emoji (blank removes it)", default=system["emoji"],
            placeholder="Type or paste from your keyboard", required=False, max_length=32,
        )
        self.add_item(self.name_input)
        self.add_item(self.emoji_input)

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or interaction.user.id != self.owner_id:
            await send_private(interaction, "Open your own card form with /edit_card.")
            return False
        if not interaction.permissions.manage_guild:
            await send_private(interaction, "You need Manage Server to edit cards.")
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction):
        await apply_change(
            interaction,
            lambda: db.rename_system(
                self.guild_id, self.letter, self.name_input.value,
                self.emoji_input.value.strip() or "none", expected_record=self.original,
            ),
            lambda _: f"Updated Card {self.letter}.",
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        log.error("Card form failed in guild %s", self.guild_id, exc_info=(type(error), error, error.__traceback__))
        await send_private(interaction, "The card edit could not finish. Check the bot console before retrying.")


@admin_command("add_system", "Create a System and assign its card letter.")
@app_commands.describe(emoji="Optional emoji: type or paste one from your phone keyboard")
async def add_system(interaction: discord.Interaction, name: str, emoji: str | None = None):
    await apply_change(
        interaction, lambda: db.add_system(interaction.guild_id, name, emoji if emoji is not None else "🖥️"),
        lambda row: f"Created System card {db.card_letter(row['card_number'])}.",
    )


@admin_command("rename_system", "Update a System name, emoji, or both while keeping its card letter.")
@app_commands.describe(emoji="Type or paste a keyboard emoji; use none to remove it")
async def rename_system(interaction: discord.Interaction, card: str, name: str | None = None, emoji: str | None = None):
    await apply_change(interaction, lambda: db.rename_system(interaction.guild_id, card, name, emoji), lambda _: "System updated.")


@admin_command("edit_card", "Edit a System card's name and keyboard emoji in a prefilled form.")
@app_commands.describe(card="Card letter, for example A; use /edit_trigger to edit an individual row")
async def edit_card(interaction: discord.Interaction, card: str):
    system = db.get_system(interaction.guild_id, card)
    await interaction.response.send_modal(CardEditModal(interaction.guild_id, interaction.user.id, system))


@admin_command("add_trigger", "Add a trigger, member, and optional SubSystem to a System card.")
@app_commands.describe(card="Card letter, for example A", subsystem="Omit for None")
async def add_trigger(interaction: discord.Interaction, card: str, trigger: str, member: str, subsystem: str | None = None):
    await apply_change(
        interaction,
        lambda: db.add_trigger(interaction.guild_id, card, trigger, member, subsystem, interaction.user.id),
        lambda reference: f"Added trigger {reference}.",
    )


@admin_command("edit_trigger", "Open an edit form using only the entry ID, such as A1.")
@app_commands.describe(
    reference="Entry ID only, for example A1 or B1; no System or trigger name needed",
    subsystem="Use None to clear the SubSystem; omit to keep it",
)
async def edit_trigger(interaction: discord.Interaction, reference: str, trigger: str | None = None, member: str | None = None, subsystem: str | None = None):
    if trigger is None and member is None and subsystem is None:
        row = db.get_trigger(interaction.guild_id, reference)
        await interaction.response.send_modal(TriggerEditModal(interaction.guild_id, interaction.user.id, row))
        return
    await apply_change(
        interaction,
        lambda: db.edit_trigger(interaction.guild_id, reference, trigger, member, subsystem, interaction.user.id),
        lambda _: f"Updated {reference.upper()}.",
    )


@admin_command("remove_trigger", "Remove a trigger using its reference, such as A1.")
async def remove_trigger(interaction: discord.Interaction, reference: str):
    await apply_change(
        interaction, lambda: db.remove_trigger(interaction.guild_id, reference, interaction.user.id),
        lambda _: f"Removed {reference.upper()}.",
    )


@admin_command("undo", "Undo the latest trigger add, edit, or removal in this server.")
async def undo(interaction: discord.Interaction):
    await apply_change(interaction, lambda: db.undo_last_action(interaction.guild_id), lambda _: "Undid the latest trigger change.")


@tree.command(name="directory", description="View a System card privately, or update its persistent public card.")
@app_commands.guild_only()
async def directory(interaction: discord.Interaction, card: str, show: bool = False):
    letter = db.card_letter(db.card_number(card))
    if show:
        if not interaction.permissions.manage_guild:
            await send_private(interaction, "You need Manage Server to publish directory cards.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with guild_locks[interaction.guild_id]:
            db.get_system(interaction.guild_id, letter)
            counts = await refresh_dashboard_for_guild(interaction.guild_id)
            if counts["missing"]:
                await send_private(interaction, "Set a directory channel with /set_directory_channel first.")
                return
            channel_id, message_id = db.get_dashboard_message(interaction.guild_id, db.page_key(letter))
        await send_private(interaction, f"Directory card: https://discord.com/channels/{interaction.guild_id}/{channel_id}/{message_id}")
        return
    embed, _ = system_card(interaction.guild_id, letter, 0)
    await interaction.response.send_message(
        embed=embed, view=DashboardPageView(interaction.guild_id, letter, interaction.user.id), ephemeral=True,
    )


@tree.command(name="systems", description="Privately list this server's System names and card letters.")
@app_commands.guild_only()
async def systems(interaction: discord.Interaction):
    rows = db.get_systems(interaction.guild_id)
    if not rows:
        await send_private(interaction, "No Systems yet. An administrator can use /add_system.")
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    lines = [f"Card {db.card_letter(row['card_number'])}: {discord.utils.escape_markdown(row['name'])}" for row in rows]
    chunk = ""
    for line in lines:
        if len(chunk) + len(line) + 1 > 1900:
            await send_private(interaction, chunk)
            chunk = ""
        chunk += line + "\n"
    if chunk:
        await send_private(interaction, chunk)


@admin_command("set_directory_channel", "Choose the channel for this server's persistent System cards.")
async def set_directory_channel(interaction: discord.Interaction, channel: discord.TextChannel):
    if channel.guild.id != interaction.guild_id:
        await send_private(interaction, "Choose a channel in this server.")
        return
    permissions = channel.permissions_for(interaction.guild.me)
    if not all((permissions.view_channel, permissions.send_messages, permissions.embed_links, permissions.read_message_history)):
        await send_private(interaction, "I need View Channel, Send Messages, Embed Links, and Read Message History in that channel.")
        return
    async with guild_locks[interaction.guild_id]:
        # Preserve existing message locations. Moving cards is a separate
        # operation and must not silently leave duplicate public directories.
        stored = db.get_dashboard_messages(interaction.guild_id)
        if any(row[1] != channel.id for row in stored):
            await send_private(interaction, "Directory cards already exist in another channel. Use that channel to keep the persistent messages together.")
            return
        db.set_dashboard_channel(interaction.guild_id, channel.id)
    await send_private(interaction, f"Directory channel set to {channel.mention}. Use /post_directory to publish the cards.")


@admin_command("create_directory_channel", "Create a read-only system-trigger-directory channel.")
async def create_directory_channel(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with guild_locks[interaction.guild_id]:
        if db.get_dashboard_channel(interaction.guild_id) is not None:
            await send_private(interaction, "A directory channel is already configured. Use /post_directory.")
            return
        guild = interaction.guild
        existing = discord.utils.get(guild.text_channels, name="system-trigger-directory")
        if existing is not None:
            await send_private(interaction, "That channel already exists. Use /set_directory_channel to select it.")
            return
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(send_messages=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, read_message_history=True),
        }
        channel = await guild.create_text_channel("system-trigger-directory", overwrites=overwrites)
        db.set_dashboard_channel(guild.id, channel.id)
    await send_private(interaction, f"Created {channel.mention}. Use /post_directory to publish the cards.")


@admin_command("post_directory", "Create missing System cards and update existing messages in place.")
async def post_directory(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with guild_locks[interaction.guild_id]:
        if db.get_dashboard_channel(interaction.guild_id) is None:
            await send_private(interaction, "Set a channel with /set_directory_channel or /create_directory_channel first.")
            return
        counts = await refresh_dashboard_for_guild(interaction.guild_id)
    await send_private(interaction, f"Directory ready: {counts['created']} cards created, {counts['updated']} updated, {counts['unchanged']} already current.")


@admin_command("refresh_directory", "Refresh persistent System cards and restore missing messages.")
async def refresh_directory(interaction: discord.Interaction):
    await post_directory.callback(interaction)


async def delete_directory_posts(guild_id):
    """Resolve all registered posts before deleting; never purge a channel."""
    resolved = []
    seen = set()
    for _, channel_id, message_id in db.get_dashboard_messages(guild_id):
        if (channel_id, message_id) in seen:
            continue
        seen.add((channel_id, message_id))
        channel = await get_channel(channel_id)
        if channel is None:
            continue
        if getattr(channel, "guild", None) is None or channel.guild.id != guild_id:
            raise ValueError("A registered directory message is outside this server; clearing was stopped.")
        try:
            message = await channel.fetch_message(message_id)
        except discord.NotFound:
            continue
        if client.user is not None and message.author.id != client.user.id:
            raise ValueError("A registered message was not posted by this bot; clearing was stopped.")
        resolved.append(message)
    for message in resolved:
        try:
            await message.delete()
        except discord.NotFound:
            pass


@admin_command("clear_directory", "Fully clear this server's directory after typing back a confirmation code.")
@app_commands.describe(confirmation_code="Leave blank to get a code, then run this command again with that code")
async def clear_directory(interaction: discord.Interaction, confirmation_code: str | None = None):
    await interaction.response.defer(ephemeral=True, thinking=True)
    key = (interaction.guild_id, interaction.user.id)
    async with guild_locks[interaction.guild_id]:
        if confirmation_code is None:
            snapshot = db.directory_snapshot(interaction.guild_id)
            code = "CLEAR-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
            pending_clears[key] = ClearChallenge(code, time.monotonic() + CLEAR_CODE_TTL, snapshot["revision"])
            await send_private(interaction,
                f"This will permanently remove **{snapshot['systems']} Systems, {snapshot['entries']} entries, and "
                f"{snapshot['messages']} directory messages**, including the notice and command guide. "
                "Saved pages, undo history, and the directory channel setting will also be reset. "
                "The Discord channel and unrelated messages stay in place. **This cannot be undone.**\n\n"
                f"Type this code back within 5 minutes:\n`/clear_directory confirmation_code:{code}`\n"
                "The code only works for you in this server."
            )
            return
        challenge = pending_clears.get(key)
        if challenge is None or time.monotonic() >= challenge.expires:
            pending_clears.pop(key, None)
            await send_private(interaction, "No active confirmation code. Run /clear_directory without a code to get a new one.")
            return
        if not secrets.compare_digest(confirmation_code.strip().encode("utf-8"), challenge.code.encode("utf-8")):
            await send_private(interaction, "That confirmation code does not match. Nothing was cleared.")
            return
        pending_clears.pop(key)
        if db.directory_snapshot(interaction.guild_id)["revision"] != challenge.revision:
            await send_private(interaction, "The directory changed since that code was issued. Nothing was cleared. Run /clear_directory again for a new code.")
            return
        try:
            await delete_directory_posts(interaction.guild_id)
            db.clear_directory(interaction.guild_id, expected_revision=challenge.revision)
        except (discord.HTTPException, ValueError, sqlite3.Error) as error:
            log.error("Directory clear stopped in guild %s", interaction.guild_id, exc_info=(type(error), error, error.__traceback__))
            await send_private(interaction,
                "The clear could not finish. Directory data is still saved; some cards may already have been removed. "
                "Check my channel access and use /refresh_directory to restore them, or request a new clear code."
            )
            return
        await send_private(interaction,
            "Directory fully cleared. The channel and unrelated messages remain. "
            "Use /add_system and /set_directory_channel when you are ready to start again."
        )


@tree.command(name="help", description="Show System Trigger Bot commands privately.")
@app_commands.guild_only()
async def help_command(interaction: discord.Interaction):
    await interaction.response.send_message(embed=build_commands_embed(), ephemeral=True)


@tree.error
async def command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.CheckFailure):
        await send_private(interaction, "Use this command inside a server with the required permissions (Manage Server for changes).")
        return
    cause = getattr(error, "original", error)
    if isinstance(cause, ValueError):
        await send_private(interaction, str(cause))
        return
    log.error("Command failed in guild %s", interaction.guild_id, exc_info=(type(cause), cause, cause.__traceback__))
    if isinstance(cause, discord.HTTPException):
        await send_private(interaction, "Discord could not complete the card update. Check my channel permissions and use /refresh_directory.")
    else:
        await send_private(interaction, "The command could not finish. Check the bot console before retrying.")


def main():
    if not settings.token or settings.token.lower() in {"put-your-token-here", "paste_token_here"}:
        raise SystemExit("Set SYSTEM_TRIGGER_BOT_TOKEN in this project's .env to the NEW bot's token before starting.")
    db.initialize_database()
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(name)s: %(message)s")
    client.run(settings.token, log_handler=None)


if __name__ == "__main__":
    main()
