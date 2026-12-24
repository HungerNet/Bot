import re
from datetime import date, datetime, time, timedelta, timezone

import discord
from discord import app_commands

from ..embeds import brandedEmbed
from ..hungernet import HungerNetUnavailable, newSession, request, unreadable


SHOWN = 10
BOARDS = {
    'playtime': 'Time played',
    'player-kills': 'Player kills',
    'mob-kills': 'Mob kills',
    'deaths': 'Deaths',
    'distance': 'Distance travelled',
    'blocks-mined': 'Blocks mined',
    'villager-trades': 'Villager trades',
}
PERIODS = {'week': 'This week', 'month': 'This month', 'all': 'All time'}
UNITS = ('count', 'duration', 'distance')

# Names Discord would format in the text of a link, such as "_Sam_".
FORMATTED_IN_LINK = re.compile(r'_.+_\b|__.+__|[^\w.]', re.ASCII)


async def fetchLeaderboard(session, settings, board, period):
    '''The top players of a leaderboard. Raises HungerNetUnavailable unless the whole answer is sound.'''
    data = await request(
        session, settings, f'/minecraft/bot/leaderboards/{board}', {'period': period, 'limit': str(SHOWN)},
    )
    try:
        span = data['period']
        return {
            'unit': UNITS[UNITS.index(data['board']['unit'])],
            'total': int(data['total']),
            'url': _link(data.get('url')),
            'start': date.fromisoformat(span['start']) if span else None,
            'end': date.fromisoformat(span['end']) if span else None,
            'counted_from': date.fromisoformat(span['counted_from']) if span and span.get('counted_from') else None,
            'entries': [
                (int(entry['rank']), str(entry['name']), int(entry['value']), _link(entry.get('url')))
                for entry in data['entries'][:SHOWN]
            ],
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise unreadable() from exc


def _link(url):
    '''The address if Discord can use it in a message; one it cannot would make it refuse the whole message.'''
    usable = isinstance(url, str) and url.startswith(('https://', 'http://')) and len(url) <= 250
    return url if usable and not set(url) & set(' ()<>') else None


# Text

def _day(value):
    return f'{value:%b} {value.day}'


def _number(value, digits=0):
    text = f'{value:,.{digits}f}'
    return text.rstrip('0').rstrip('.') if digits else text


def formatValue(value, unit):
    '''The number the way hungersmp.com shows it: "1 d 1 h", "12.3 km", "1,234".'''
    if unit == 'distance':  # In centimetres.
        metres = value / 100
        if metres < 1000:
            return f'{_number(metres)} m'
        return f'{_number(metres / 1000, 0 if metres >= 100_000 else 1)} km'
    if unit == 'duration':  # In seconds.
        minutes = value // 60
        hours, days = minutes // 60, minutes // 1440
        if days:
            return f'{_number(days)} d {hours % 24} h' if hours % 24 else f'{_number(days)} d'
        if hours:
            return f'{hours} h {minutes % 60} min' if minutes % 60 else f'{hours} h'
        return f'{minutes} min'
    return _number(value)


def _periodText(leaderboard):
    '''The dates and when it starts over; None for all time. The days are UTC days, the same for everyone.'''
    start, end = leaderboard['start'], leaderboard['end']
    if start is None:
        return None
    ends_at = datetime.combine(end + timedelta(days=1), time(), timezone.utc)
    text = f'{_day(start)} to {_day(end)}, starts over <t:{int(ends_at.timestamp())}:R>'
    if leaderboard['counted_from'] is not None:
        text += f'\nCounted since {_day(leaderboard["counted_from"])}'
    return text


def _nameText(name, url):
    if not url or set(name) & set('`[]'):
        return discord.utils.escape_markdown(name)
    # In the text of a link Discord shows the backslashes of escaped Markdown, but it leaves code alone.
    return f'[`{name}`]({url})' if FORMATTED_IN_LINK.search(name) else f'[{name}]({url})'


def _entryText(rank, name, value, url, unit):
    return f'**{rank}.** {_nameText(name, url)} · {formatValue(value, unit)}'


def leaderboardEmbed(display_name, board, period, leaderboard):
    parts = [_periodText(leaderboard)]
    if leaderboard['entries']:
        parts.append('\n'.join(_entryText(*entry, leaderboard['unit']) for entry in leaderboard['entries']))
    else:
        parts.append('Nobody yet.')
    total, url = leaderboard['total'], leaderboard['url']
    if url and total > len(leaderboard['entries']):
        parts.append(f'[See all {_number(total)} players]({url})')
    embed = brandedEmbed(
        f':stats_blue: {display_name}: {BOARDS[board]}, {PERIODS[period].lower()}',
        description='\n\n'.join(part for part in parts if part),
    )
    embed.url = url
    return embed


# Command

def registerTopCommand(group, server_config):
    '''Adds /<bot-id> top; only called for servers with `hungernet` in server.yaml.'''
    display_name = server_config.display_name

    @group.command(name='top', description=f'Show the top players on {display_name}.')
    @app_commands.describe(
        board='What to compare (time played by default)',
        period='This week by default',
        ephemeral='Show it only to you',
    )
    @app_commands.choices(
        board=[app_commands.Choice(name=label, value=key) for key, label in BOARDS.items()],
        period=[app_commands.Choice(name=label, value=key) for key, label in PERIODS.items()],
    )
    async def top(
        interaction: discord.Interaction, board: str = 'playtime', period: str = 'week', ephemeral: bool = False,
    ):
        await interaction.response.defer(thinking=True, ephemeral=ephemeral)
        try:
            async with newSession() as session:
                leaderboard = await fetchLeaderboard(session, server_config.hungernet, board, period)
        except HungerNetUnavailable as exc:
            embed = brandedEmbed(':circle_alert: Leaderboard unavailable', {'Reason': exc.problem.text})
        else:
            embed = leaderboardEmbed(display_name, board, period, leaderboard)
        await interaction.followup.send(embed=embed, ephemeral=ephemeral)
