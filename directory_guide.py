"""The public command card and /help share the same command descriptions."""

import discord

HEADER_KEY = "directory:header"
COMMANDS_KEY = "directory:commands"
HEADER_TEXT = "## Basic Command List At Bottom - Or Use /help"

# name, usage, explanation, requires Manage Server
COMMANDS = [
    ("systems", "/systems", "List System names and card letters privately.", False),
    ("directory", "/directory card", "View a System card privately; use Previous/Next to browse.", False),
    ("help", "/help", "Show this command guide privately.", False),
    ("add_system", "/add_system name emoji", "Create a System; type or paste an optional emoji from your keyboard.", True),
    ("rename_system", "/rename_system card name emoji", "Update the name, emoji, or both. Use emoji:none to remove the icon.", True),
    ("edit_card", "/edit_card card", "Open a prefilled form for a System card's name and keyboard emoji.", True),
    ("add_trigger", "/add_trigger card trigger member subsystem", "Add an entry; omit SubSystem for None.", True),
    ("edit_trigger", "/edit_trigger reference", "Open a prefilled edit form using only its ID, such as A1. Optional fields also allow direct edits.", True),
    ("remove_trigger", "/remove_trigger reference", "Remove an entry using its ID.", True),
    ("undo", "/undo", "Undo this server's latest trigger addition, edit, or removal.", True),
    ("set_directory_channel", "/set_directory_channel channel", "Choose the directory channel before posting.", True),
    ("create_directory_channel", "/create_directory_channel", "Create a read-only directory channel.", True),
    ("post_directory", "/post_directory", "Publish the header, System cards, and command guide in order.", True),
    ("refresh_directory", "/refresh_directory", "Update the directory and restore missing cards.", True),
    ("clear_directory", "/clear_directory confirmation_code", "Get a private code, then type it back to permanently clear this server's directory.", True),
]


def build_header_embed():
    return discord.Embed(description=HEADER_TEXT, color=discord.Color.teal())


def build_commands_embed():
    sections = []
    for admin, heading in ((False, "Everyone"), (True, "Administrators — Manage Server")):
        lines = [f"**{heading}**"]
        lines.extend(f"`{usage}` — {description}" for _, usage, description, restricted in COMMANDS if restricted == admin)
        sections.append("\n".join(lines))
    sections.append(
        "`/directory card show:True` publishes or updates the public directory (Manage Server required).\n"
        "Entry IDs stay fixed. Clearing SubSystem in the edit form displays None; direct edits use subsystem:None.\n"
        "Cards show the complete entry text so you can see what to put behind spoiler tags."
    )
    return discord.Embed(title="Basic Command List", description="\n\n".join(sections), color=discord.Color.teal())
