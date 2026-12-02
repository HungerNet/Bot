import re

import discord
from mapres import res


HUNGERNET_COLOR = 0xC82828
HUNGERNET_FOOTER = 'HungerNet · Automated system'
_EMOJI_TOKEN = re.compile(r'(?<![<a]):([A-Za-z][A-Za-z0-9_]*):')


def resolve_emojis(value):
    return _EMOJI_TOKEN.sub(
        lambda match: res(f':{match.group(1)}:', passes=1),
        str(value),
    )


def branded_embed(title, fields=None, description=None, color=HUNGERNET_COLOR):
    embed = discord.Embed(title=resolve_emojis(title), description=description, color=color)
    if fields:
        for name, value in fields.items():
            inline = False
            if isinstance(value, tuple):
                value, inline = value
            if isinstance(value, str):
                value = resolve_emojis(value)
            embed.add_field(name=resolve_emojis(name), value=value or '\u200b', inline=inline)
    embed.set_footer(text=HUNGERNET_FOOTER)
    return embed


def status_emoji(online):
    return ':status_online:' if online else ':status_offline:'


def truncate(value, limit):
    value = str(value)
    if len(value) <= limit:
        return value
    return value[:limit - 1] + '…'
