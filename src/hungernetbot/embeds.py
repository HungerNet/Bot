import discord
from mapres import res


HUNGERNET_COLOR = 0xC82828
HUNGERNET_FOOTER = 'HungerNet · Automated system'
FIELD_VALUE_LIMIT = 1024  # Discord rejects the whole message when a field value is longer.


def brandedEmbed(title, fields=None, description=None, color=HUNGERNET_COLOR):
    embed = discord.Embed(title=res(str(title), passes=1), description=description, color=color)
    if fields:
        for name, value in fields.items():
            inline = False
            if isinstance(value, tuple):
                value, inline = value
            if isinstance(value, str):
                value = truncate(res(str(value), passes=1), FIELD_VALUE_LIMIT)
            embed.add_field(name=res(str(name), passes=1), value=value or '\u200b', inline=inline)
    embed.set_footer(text=HUNGERNET_FOOTER)
    return embed


def statusEmoji(online):
    return ':status_online:' if online else ':status_offline:'


def truncate(value, limit):
    value = str(value)
    if len(value) <= limit:
        return value
    return value[:limit - 1] + '…'
