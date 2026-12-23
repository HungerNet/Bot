import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest
from aiohttp import web
from discord.ext import commands

from hungernetbot.commands import registerCommands
from hungernetbot.commands.top import BOARDS, PERIODS, formatValue
from hungernetbot.configclasses.server import ServerSettings
from hungernetbot.hungernet import HungerNetSettings
from hungernetbot.permissions import PermissionManager


TOKEN = 'hnmb_' + 'x' * 43
SITE = 'https://hungersmp.com'


def _entry(rank, name, value, url=True):
    return {'rank': rank, 'name': name, 'value': value, 'url': f'{SITE}/players/{name}' if url else None}


def _answer(**changes):
    return {
        'server': 'Hunger SMP',
        'board': {'key': 'playtime', 'label': 'Time played', 'unit': 'duration'},
        'period': {
            'kind': 'week', 'start': '2026-12-21', 'end': '2026-12-27',
            'previous': None, 'next': None, 'counted_from': None,
        },
        'total': 3,
        'url': f'{SITE}/leaderboards?board=playtime&period=week',
        'entries': [_entry(1, 'Alex', 90_000), _entry(2, 'Sam_Plays_', 7_260), _entry(2, 'Steve', 7_260)],
        **changes,
    }


def _command(api_url='http://127.0.0.1:9/api/v1', hungernet=True):
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.settings = SimpleNamespace(servers=[ServerSettings(
        name='smp', bot_id='smp', display_name='SMP', description='A server',
        hungernet=HungerNetSettings(TOKEN, api_url) if hungernet else None,
    )])
    bot.servers = {'smp': object()}
    bot.bot_server = None
    bot.linked_roles = None
    registerCommands(bot)
    return bot, bot.tree.get_command('smp').get_command('top')


def _use(answer=None, status=200, text=None, **arguments):
    '''Runs the command against a web server that answers with `answer`; returns its request and the embed.'''
    async def scenario():
        seen = []

        async def board(request):
            seen.append(request)
            if text is not None:
                return web.Response(text=text, content_type='application/json')
            return web.json_response(_answer() if answer is None else answer, status=status)

        app = web.Application()
        app.router.add_get('/api/v1/minecraft/bot/leaderboards/{board}', board)
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, '127.0.0.1', 0).start()
        interaction = SimpleNamespace(
            response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()),
        )
        try:
            _, command = _command(f'http://127.0.0.1:{runner.addresses[0][1]}/api/v1')
            await command.callback(interaction, **arguments)
        finally:
            await runner.cleanup()
        ephemeral = arguments.get('ephemeral', False)
        interaction.response.defer.assert_awaited_once_with(thinking=True, ephemeral=ephemeral)
        interaction.followup.send.assert_awaited_once()
        sent = interaction.followup.send.call_args.kwargs
        assert sent['ephemeral'] is ephemeral
        return seen[0], sent['embed']

    return asyncio.run(scenario())


def testTheCommandExistsOnlyWithAToken():
    bot, command = _command()
    options = {option['name']: option for option in command.to_dict(bot.tree)['options']}
    assert command.qualified_name == 'smp top'
    assert [choice['value'] for choice in options['board']['choices']] == list(BOARDS)
    assert [choice['value'] for choice in options['period']['choices']] == list(PERIODS)
    assert not any(option.get('required') for option in options.values())
    assert _command(hungernet=False)[1] is None


def testShowsThisWeeksMostActivePlayers():
    request, embed = _use()

    assert request.match_info['board'] == 'playtime'
    assert dict(request.query) == {'period': 'week', 'limit': '10'}
    assert request.headers['Authorization'] == f'Bearer {TOKEN}'
    assert embed.title.endswith(' SMP: Time played, this week')
    assert embed.url == f'{SITE}/leaderboards?board=playtime&period=week'
    assert embed.description == (
        'Dec 21 to Dec 27, starts over <t:1798416000:R>\n\n'
        f'**1.** [Alex]({SITE}/players/Alex) · 1 d 1 h\n'
        f'**2.** [`Sam_Plays_`]({SITE}/players/Sam_Plays_) · 2 h 1 min\n'
        f'**2.** [Steve]({SITE}/players/Steve) · 2 h 1 min'
    )


def testAnotherLeaderboardOnlyForYou():
    answer = _answer(board={'key': 'deaths', 'label': 'Deaths', 'unit': 'count'}, period=None, total=1234)
    request, embed = _use(answer, board='deaths', period='all', ephemeral=True)

    assert request.match_info['board'] == 'deaths' and request.query['period'] == 'all'
    assert embed.title.endswith(' SMP: Deaths, all time')
    assert embed.description.startswith('**1.** [Alex]') and '· 90,000\n' in embed.description
    assert embed.description.endswith(f'\n\n[See all 1,234 players]({answer["url"]})')


def testSaysWhenAPeriodIsIncompleteOrEmpty():
    answer = _answer(entries=[], total=0)
    answer['period']['counted_from'] = '2026-12-23'
    _, embed = _use(answer)
    assert embed.description.endswith(':R>\nCounted since Dec 23\n\nNobody yet.')


def testWorksForAServerWithoutASite():
    _, embed = _use(_answer(url=None, entries=[_entry(1, '*Alex*', 60, url=False)], total=30))
    assert embed.url is None
    assert embed.description.endswith('\n\n**1.** \\*Alex\\* · 1 min')


@pytest.mark.parametrize('name, text', [
    ('SWIllZ__', 'SWIllZ__'), ('YaBoi_Benji', 'YaBoi_Benji'), ('_Sam', '_Sam'), ('xX_Sam_Xx', 'xX_Sam_Xx'), ('.Sam_1', '.Sam_1'),
    # Discord would make these italic or underlined.
    ('_Sam_', '`_Sam_`'), ('a_b_', '`a_b_`'), ('x____', '`x____`'), ('__Sam__Plays', '`__Sam__Plays`'), ('*Sam*', '`*Sam*`'),
])
def testLinkedNamesAreShownAsTheyAre(name, text):
    '''Discord shows backslashes in the text of a link, so escaping does not work there.'''
    _, embed = _use(_answer(entries=[_entry(1, name, 60)], total=1))
    assert embed.description.endswith(f'\n\n**1.** [{text}]({SITE}/players/{name}) · 1 min')


@pytest.mark.parametrize('url', ['javascript:alert(1)', 'https://example.com/a) b', 'https://example.com/' + 'a' * 300, 5])
def testAddressesDiscordWouldRefuseAreLeftOut(url):
    _, embed = _use(_answer(url=url, entries=[{**_entry(1, 'Alex', 60), 'url': url}]))
    assert embed.url is None
    assert embed.description.endswith('\n\n**1.** Alex · 1 min')


def testALongAnswerStaysWithinDiscordsLimit():
    url = 'https://example.com/' + 'a' * 230
    entries = [{'rank': rank, 'name': '_' * 32, 'value': 10 ** 15, 'url': url} for rank in range(1, 40)]
    _, embed = _use(_answer(url=url, entries=entries, total=39))
    assert embed.description.count('**') == 20
    assert len(embed.description) < 4096


@pytest.mark.parametrize('status, reason', [
    (401, 'refused the token'), (404, 'may need an update'), (503, 'HTTP 503'),
])
def testSaysWhyThereIsNoLeaderboard(status, reason):
    _, embed = _use(status=status)
    assert embed.title.endswith(' Leaderboard unavailable')
    assert reason in embed.fields[0].value and 'xxxx' not in embed.fields[0].value


@pytest.mark.parametrize('text', [
    '', '[]', '{}', '{"entries": []}',
    '{"board": {"unit": "parsecs"}, "period": null, "total": 0, "url": null, "entries": []}',
    '{"board": {"unit": "count"}, "period": {"start": "soon"}, "total": 0, "url": null, "entries": []}',
    '{"board": {"unit": "count"}, "period": null, "total": 1, "url": null, "entries": [{"rank": 1}]}',
    '{"board": {"unit": "count"}, "period": null, "total": 1, "url": null, "entries": null}',
])
def testAStrangeAnswerIsNotShown(text):
    _, embed = _use(text=text)
    assert embed.fields[0].value == 'HungerNet sent an answer the bot cannot read.'


def testAnUnreachableApiIsExplained():
    interaction = SimpleNamespace(
        response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()),
    )
    asyncio.run(_command()[1].callback(interaction))
    assert 'could not be reached' in interaction.followup.send.call_args.kwargs['embed'].fields[0].value


@pytest.mark.parametrize('value, unit, text', [
    (0, 'count', '0'), (1234567, 'count', '1,234,567'),
    (59, 'duration', '0 min'), (3_600, 'duration', '1 h'), (3_660, 'duration', '1 h 1 min'),
    (86_400, 'duration', '1 d'), (90_060, 'duration', '1 d 1 h'), (86_400_000, 'duration', '1,000 d'),
    (0, 'distance', '0 m'), (99_900, 'distance', '999 m'), (100_000, 'distance', '1 km'),
    (1_234_500, 'distance', '12.3 km'), (123_456_700, 'distance', '1,235 km'),
])
def testNumbersReadLikeOnTheSite(value, unit, text):
    assert formatValue(value, unit) == text


def testMembersCanBeAllowedToUseIt(tmp_path):
    path = tmp_path / 'permissions.yaml'
    path.write_text('roles:\n  "1":\n    - smp.top\n', encoding='utf-8')
    permissions = PermissionManager(path)
    # Discord's @everyone role has the server's own ID, and every member has it.
    member = SimpleNamespace(id=5, roles=[SimpleNamespace(id=1)], guild_permissions=discord.Permissions.none())
    interaction = SimpleNamespace(guild=SimpleNamespace(id=1, owner_id=9), user=member)
    assert permissions.allows(interaction, 'smp.top')
    assert not permissions.allows(interaction, 'smp.linked-role.set')
