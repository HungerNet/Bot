import discord
from mapres import res


HUNGERNET_COLOR = 0xC82828
HUNGERNET_FOOTER = 'HungerNet · Automated system'


def branded_embed(title, fields=None, description=None, color=HUNGERNET_COLOR):
    embed = discord.Embed(title=res(title), description=description, color=color)
    if fields:
        for name, value in fields.items():
            inline = False
            if isinstance(value, tuple):
                value, inline = value
            if isinstance(value, str):
                value = res(value)
            embed.add_field(name=name, value=value or '\u200b', inline=inline)
    embed.set_footer(text=HUNGERNET_FOOTER)
    return embed


def status_emoji(online):
    return res(':status_online:') if online else res(':status_offline:')


def truncate(value, limit):
    value = str(value)
    if len(value) <= limit:
        return value
    return value[:limit - 1] + '…'
