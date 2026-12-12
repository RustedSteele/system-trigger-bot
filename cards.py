"""Full-context spoiler directory cards with stable entry references."""

from dataclasses import dataclass
import unicodedata

import discord

from database import card_letter

DIVIDER = "━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
HEADERS = ("Trigger", "Member", "SubSystem")
TABLE_WIDTHS = (24, 16, 16)
ROW_SEPARATOR = " ┃ "
ROW_HEADER = f"{DIVIDER}\n**{ROW_SEPARATOR.join(HEADERS)}**\n"


def text_length(text):
    return len(text.encode("utf-16-le")) // 2


def display_width(text):
    return sum(
        0 if unicodedata.combining(c) or unicodedata.category(c) == "Cf"
        else 2 if unicodedata.east_asian_width(c) in {"W", "F"} else 1
        for c in text
    )


def display_text(value):
    """Keep complete text on one logical row, without injected separators."""
    value = " ".join(value.split())
    return "".join(c for c in value if unicodedata.category(c) not in {"Cc", "Cs"}).replace("┃", "¦")


def entry_values(row):
    return tuple(display_text(value) for value in (row["trigger"], row["member"], row["subsystem"] or "None"))


def format_row(letter, row):
    values = [discord.utils.escape_markdown(value) for value in entry_values(row)]
    return f"`{letter}{row['reference_number']}` · " + ROW_SEPARATOR.join(values)


def card_body(letter, rows, layout):
    if layout == "rows":
        description = ROW_HEADER + "\n".join(format_row(letter, row) for row in rows)
        if not rows:
            description += "No triggers have been added to this System."
        return description, []
    cells = [(f"{letter}{row['reference_number']} {entry_values(row)[0]}", *entry_values(row)[1:]) for row in rows]
    if layout == "inline":
        columns = []
        for index in range(3):
            if index == 0:
                values = [f"`{letter}{row['reference_number']}` · {discord.utils.escape_markdown(entry_values(row)[0])}" for row in rows]
            else:
                values = [discord.utils.escape_markdown(row[index]) for row in cells]
            columns.append("\n".join(values) or "—")
        return DIVIDER, columns
    if layout != "table":
        raise ValueError("Choose rows, inline, or table layout.")

    def table_line(values):
        # Values remain complete even when wider than the legacy table padding.
        safe = [value.replace("`", "ʼ").replace("|", "¦") for value in values]
        return " | ".join(value + " " * max(0, width - display_width(value)) for value, width in zip(safe, TABLE_WIDTHS))

    lines = [table_line(HEADERS), "-+-".join("-" * width for width in TABLE_WIDTHS)]
    lines.extend(table_line(row) for row in cells)
    return DIVIDER + "\n```text\n" + "\n".join(lines) + "\n```", []


@dataclass
class CardPage:
    rows: list
    index: int
    count: int
    total: int


def paginate(rows, requested_page=0, entries_per_page=40, *, letter="A", layout="rows"):
    if not 1 <= entries_per_page <= 40:
        raise ValueError("Choose 1–40 entries per page.")
    if layout not in {"rows", "inline", "table"}:
        raise ValueError("Choose rows, inline, or table layout.")
    rows = list(rows)
    target = entries_per_page if layout == "rows" else min(entries_per_page, 12)
    pages, current = [], []
    for row in rows:
        description, columns = card_body(letter, current + [row], layout)
        fits = text_length(description) <= 4096 and all(text_length(column) <= 1024 for column in columns)
        if current and (len(current) >= target or not fits):
            pages.append(current)
            current = []
            description, columns = card_body(letter, [row], layout)
            fits = text_length(description) <= 4096 and all(text_length(column) <= 1024 for column in columns)
        if not fits:
            raise ValueError("An entry is too large for a Discord card.")
        current.append(row)
    if current:
        pages.append(current)
    pages = pages or [[]]
    index = max(0, min(requested_page, len(pages) - 1))
    return CardPage(pages[index], index, len(pages), len(rows))


def build_card(system, page, layout="rows"):
    letter = card_letter(system["card_number"])
    name = discord.utils.escape_markdown(system["name"])
    emoji = system["emoji"] if "emoji" in system.keys() else "🖥️"
    prefix = f"{emoji} " if emoji else ""
    embed = discord.Embed(title=f"{prefix}{name}", color=discord.Color.blurple())
    embed.description, columns = card_body(letter, page.rows, layout)
    for name, value in zip(HEADERS, columns):
        embed.add_field(name=name, value=value, inline=True)
    embed.set_footer(text=f"{DIVIDER}\n(Card {letter})\nPage {page.index + 1} of {page.count} | {page.total} Entries")
    size = text_length(embed.title + embed.description + embed.footer.text)
    size += sum(text_length(field.name) + text_length(field.value) for field in embed.fields)
    if text_length(embed.title) > 256 or text_length(embed.description) > 4096 or size > 6000:
        raise ValueError("This card is too large for a Discord embed.")
    if any(text_length(field.value) > 1024 for field in embed.fields):
        raise ValueError("A card column is too large for Discord.")
    return embed
