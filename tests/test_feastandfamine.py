import asyncio
from types import SimpleNamespace

import discord
import pytest
import yaml
from aiohttp import web
from discord.ext import commands

from hungernetbot.commands import registerCommands
from hungernetbot.commands.feastandfamine import registerFeastAndFamineCommands
from hungernetbot.database import Database, GuildSettings
from hungernetbot.feastandfamine import (
    CONFIG_COMMENT,
    DEFAULT_STATE_EMBEDS,
    NEWS_AGE_SECONDS,
    Answer,
    FeastAndFamineNews,
    FeastAndFamineSettings,
    News,
    fetchFeastAndFamine,
    migrateFeastAndFamineConfig,
    migrateServerConfig,
    parseFeastAndFamineConfig,
    stateChangedEmbed,
    worldStatusEmbed,
)
from hungernetbot.hungernet import HungerNetSettings, HungerNetUnavailable, newSession
from hungernetbot.settings import SettingsManager


TOKEN = 'hnmb_' + 'x' * 32
NOW = 1_800_000_000.0


# News as the mod's WebhookPayloads builds it (schema 3); HungerNet passes it on.
def payload(event, state_id='famine_1', name='Famine I', stage=1, tier=None, **extra):
    return {
        'event': event,
        'schema_version': 3,
        'event_id': 'some-id',
        'timestamp': '2026-12-10T12:00:00Z',
        'world': {
            'state': {'id': state_id, 'name': name, 'famine_stage': stage, 'is_famine': 1 <= stage <= 3},
            'tier': tier,
            'state_age_seconds': 3840,
            'pending': False,
        },
        'actor': None,
        'message': None,
        'server': {'minecraft_version': '26.3', 'mod_version': '1.0-dev.8', 'players_online': 3},
        **extra,
    }


def statePayload(state_id='famine_1', name='Famine I', stage=1, cause='evaluation', actor=None, **extra):
    return payload(
        'faf_state_changed', state_id, name, stage, cause=cause, actor=actor,
        previous_state={'id': 'balance', 'name': 'Balance', 'famine_stage': 0, 'is_famine': False},
        previous_state_lasted_seconds=8100,
        direction='worsened',
        effects={
            'exhaustion_multiplier': 1.2,
            'hunger_drain_per_minute': 0.5,
            'nutrition_multiplier': 0.9,
            'saturation_multiplier': 0.8,
            'regeneration_multiplier': 1.0,
            'potion_effects': [{'effect': 'minecraft:weakness', 'amplifier': 0}],
        },
        **extra,
    )


def tierPayload(**extra):
    return payload(
        'faf_tier_changed', 'balance', 'Balance', 0, tier={'id': 'tier_2', 'name': 'Restless', 'number': 2},
        previous_tier={'id': 'tier_1', 'name': 'Settled', 'number': 1}, cause='age',
        **{'message': 'Prices waver at the market.', **extra},
    )


class FakeChannel(discord.abc.Messageable):
    def __init__(self, channel_id):
        self.id = channel_id
        self.sent = []

    async def _get_channel(self):
        return self

    async def send(self, content=None, **kwargs):
        self.sent.append({'content': content, **kwargs})


class FakeDatabase:
    def __init__(self, destinations, owner_user_id=None):
        self.destinations = destinations
        self.owner_user_id = owner_user_id
        self.known = {}

    async def setFeastAndFamine(self, bot_id, last, installed):
        self.known[bot_id] = {'last': last, 'installed': installed}

    async def getFeastAndFamine(self, bot_id):
        return self.known.get(bot_id)

    async def listServerFafChannels(self, bot_id):
        return [d for d in self.destinations if d['bot_id'] == bot_id]

    async def getGuildSettings(self, guild_id):
        return GuildSettings(guild_id, owner_user_id=self.owner_user_id)


class FakeHungerNet:
    '''One server's news, as HungerNet hands it out: 50 at once.'''

    def __init__(self):
        self.installed = True
        self.news = []
        self.asked = []
        self.problem = None

    def add(self, *bodies, age=0):
        for body in bodies:
            self.news.append(News(len(self.news) + 1, NOW - age, body))

    async def ask(self, server, after=None):
        self.asked.append(after)
        if self.problem:
            raise HungerNetUnavailable('unavailable', self.problem)
        found = [] if after is None else [news for news in self.news if news.id > after][:50]
        last = found[-1].id if found else (len(self.news) if after is None else after)
        return Answer(self.installed, True, [], None, last, found)


def createNews(owner_user_id=None, notify=None, found=None):
    '''The news of one server, past its first poll, with a channel for it.'''
    channel = FakeChannel(10)
    server = SimpleNamespace(name='smp', bot_id='smp', display_name='SMP', hungernet=HungerNetSettings(TOKEN))
    other = SimpleNamespace(name='lobby', bot_id='lobby', display_name='Lobby', hungernet=None)
    bot = SimpleNamespace(
        settings=SimpleNamespace(servers=[server, other], feast_and_famine=parseFeastAndFamineConfig({'notify': notify})),
        database=FakeDatabase([{'bot_id': 'smp', 'guild_id': 1, 'channel_id': 10}], owner_user_id),
        get_channel=lambda channel_id: channel if channel_id == 10 else None,
    )
    bot.database.known['smp'] = {'last': 0, 'installed': True}
    news = FeastAndFamineNews(bot, found)
    news.clock = lambda: NOW
    news.api = FakeHungerNet()
    news.ask = news.api.ask
    return news, channel


def _poll(news):
    return asyncio.run(news.poll(news.servers[0]))


def _post(news, *bodies):
    news.api.add(*bodies)
    assert _poll(news) is True


# --- configuration -------------------------------------------------------------------------------

def testEverySettingIsOptional():
    for value in (None, {}):
        settings = parseFeastAndFamineConfig(value)
        assert settings.show_effects is True and settings.mention_owner_on == {'blight'}
        assert settings.notify['state-changes'] is True and settings.notify['bounties'] is False


def testConfigMergesPerStateOverrides():
    settings = parseFeastAndFamineConfig({
        'show-effects': False,
        'mention-owner-on': ['famine_3', 'blight'],
        'states': {'famine_1': {'title': '{state} hits {server}', 'color': '#123456'}},
    })
    assert settings.show_effects is False
    assert settings.mention_owner_on == {'famine_3', 'blight'}
    assert settings.states['famine_1'].title == '{state} hits {server}'
    assert settings.states['famine_1'].color == 0x123456
    assert settings.states['famine_1'].description == DEFAULT_STATE_EMBEDS['famine_1']['description']
    assert settings.states['blight'].color == DEFAULT_STATE_EMBEDS['blight']['color']


@pytest.mark.parametrize('value', [
    'yes',
    True,
    {'states': {'drought': {}}},
    {'states': {'blight': {'color': 'not-a-color'}}},
    {'states': {'blight': {'colour': '#000000'}}},
    {'mention-owner-on': ['famine_9']},
    {'notify': ['warnings']},
    {'notify': {'warning': True}},
    {'notify': {'warnings': 'yes'}},
])
def testInvalidConfigIsRejected(value):
    with pytest.raises(ValueError):
        parseFeastAndFamineConfig(value)


def _writeConfig(data_directory, feast_and_famine=None):
    text = '''calagoapi: false
bot:
  bot-token: test-token
webhook-secrets:
  hungercore: bridge-webhook
  github: github-webhook
'''
    if feast_and_famine is not None:
        text += feast_and_famine
    (data_directory / 'config.yaml').write_text(text, encoding='utf-8')


SERVER_YAML = '''servers:
  - bot-id: smp
    display-name: SMP
    calagoapi-enabled: false
    faf-id: smp
    minecraft-server:
      server-ip: smp.example.test
      server-port: 25565
      hungerbridge:
        url: https://smp.example.test
        token-id: bridge-token
        token-secret: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
'''


def _settings(monkeypatch, tmp_path, server_yaml, feast_and_famine=None):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _writeConfig(data_directory, feast_and_famine)
    (data_directory / 'server.yaml').write_text(server_yaml, encoding='utf-8')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))
    return SettingsManager(), data_directory


def testFilesOfAnEarlierVersionAreMigratedOnStart(monkeypatch, tmp_path):
    settings, folder = _settings(
        monkeypatch, tmp_path, SERVER_YAML,
        'feast-and-famine:\n  enabled: true\n  notify:\n    champions: false\n',
    )
    assert settings.feast_and_famine.notify['scourges'] is False
    assert 'enabled:' not in (folder / 'config.yaml').read_text().split('feast-and-famine')[1]
    assert (folder / 'server.yaml').read_text() == SERVER_YAML.replace('    faf-id: smp\n', '')


@pytest.mark.parametrize('old', [None, 'feast-and-famine: false\n'])
def testWithoutSettingsTheDefaultsApply(monkeypatch, tmp_path, old):
    settings, folder = _settings(monkeypatch, tmp_path, SERVER_YAML, old)
    assert settings.feast_and_famine == parseFeastAndFamineConfig(None)
    assert 'feast-and-famine' not in (folder / 'config.yaml').read_text()


# --- embeds --------------------------------------------------------------------------------------

def testStateChangedEmbed():
    settings = parseFeastAndFamineConfig(None)
    embed = stateChangedEmbed(settings, statePayload(), 'SMP')
    assert 'Famine I' in embed.title
    assert 'SMP' in embed.title
    assert embed.color.value == DEFAULT_STATE_EMBEDS['famine_1']['color']
    fields = {field.name: field.value for field in embed.fields}
    assert fields['State'] == 'Famine I (stage 1)'
    assert fields['Previous'] == 'Balance, lasted 2h 15m'
    assert fields['Cause'] == 'The world itself'
    assert 'Exhaustion x1.2' in fields['Effects']
    assert 'Hunger drain 0.5/min' in fields['Effects']
    assert 'Weakness 1' in fields['Effects']
    assert 'Regeneration' not in fields['Effects']

    command = stateChangedEmbed(settings, statePayload(cause='admin-set', actor='Admin'), 'SMP')
    assert {field.name: field.value for field in command.fields}['Cause'] == 'Set by Admin'


def testEmbedToleratesMissingAndUnknownFields():
    settings = FeastAndFamineSettings()
    embed = stateChangedEmbed(settings, {'event': 'faf_state_changed', 'world': {'state': {'id': 'future_state'}}, 'extra': 1}, 'SMP')
    assert 'future_state' in embed.title


# --- news from HungerNet ---------------------------------------------------------------------------

def testAStateChangeIsPostedToTheChosenChannel():
    news, channel = createNews()
    _post(news, statePayload())
    (sent,) = channel.sent
    assert sent['content'] is None
    assert 'Famine I' in sent['embed'].title
    assert news.bot.database.known['smp'] == {'last': 1, 'installed': True}
    _post(news)
    assert len(channel.sent) == 1
    assert news.api.asked == [0, 1, 1]


def testABotThatIsNewHerePostsOnlyWhatComesNext():
    news, channel = createNews()
    news.bot.database.known.clear()
    _post(news, statePayload())
    assert channel.sent == [] and news.bot.database.known['smp']['last'] == 1
    _post(news, statePayload('blight', 'Blight', 0))
    assert len(channel.sent) == 1


def testALongQueueIsPostedInOneGo():
    news, channel = createNews()
    _post(news, *[statePayload(name=f'State {number}') for number in range(120)])
    assert [sent['embed'].title.split(' on ')[0].split('State ')[1].split()[0] for sent in channel.sent] == [str(n) for n in range(120)]


def testOldNewsIsSkipped():
    news, channel = createNews()
    news.api.add(statePayload(), age=NEWS_AGE_SECONDS + 1)
    news.api.add(statePayload('blight', 'Blight', 0), age=NEWS_AGE_SECONDS - 1)
    _poll(news)
    (sent,) = channel.sent
    assert 'Blight' in sent['embed'].title


def testWhatFailsDoesNotHoldUpTheRest():
    news, channel = createNews()
    working = channel.send

    async def refuse(**kwargs):
        channel.send = working
        raise discord.HTTPException(SimpleNamespace(status=500, reason='no'), 'no')

    channel.send = refuse
    _post(news, statePayload(), {'event': 'faf_from_the_future'}, {}, statePayload('blight', 'Blight', 0))
    assert len(channel.sent) == 1 and news.bot.database.known['smp']['last'] == 4


def testHungerNetBeingAwayIsLoggedOnceAndNothingIsLost(caplog):
    caplog.set_level('INFO')
    news, channel = createNews()
    news.api.problem = 'HungerNet did not answer in time.'
    news.api.add(statePayload())
    assert _poll(news) is False and _poll(news) is False
    assert caplog.text.count('did not answer') == 1
    news.api.problem = None
    assert _poll(news) is True
    assert 'working again' in caplog.text and len(channel.sent) == 1


def testOnlyServersWithATokenAreAsked():
    news, _ = createNews()
    assert [server.bot_id for server in news.servers] == ['smp']


def testTheModIsFoundOnce():
    seen = []

    async def found(server):
        seen.append(server.bot_id)

    news, _ = createNews(found=found)
    news.api.installed = False
    _poll(news)
    assert seen == []
    news.api.installed = True
    _poll(news)
    _poll(news)
    assert seen == ['smp']


def testAtTheStartWhatWasKnownCountsWhenHungerNetIsAway():
    for known, problem, expected in ((True, 'away', {'smp'}), (False, 'away', set()), (False, None, {'smp'})):
        news, _ = createNews()
        news.bot.database.known['smp']['installed'] = known
        news.api.problem = problem
        asyncio.run(news.prepare())
        assert news.installed == expected


def testBlightMentionsTheAlertOwner():
    news, channel = createNews(owner_user_id=1234)
    _post(news, statePayload('blight', 'Blight', 4), statePayload())
    assert channel.sent[0]['content'] == '<@1234>'
    assert channel.sent[1]['content'] is None


def testTestEvent():
    news, channel = createNews()
    _post(news, payload('faf_webhook_test', 'balance', 'Balance', 0, actor='Admin'))
    embed = channel.sent[0]['embed']
    assert 'test received' in embed.title
    assert {field.name: field.value for field in embed.fields}['Current state'] == 'Balance'


def _answer(**changes):
    return {'installed': True, 'live': True, 'states': [{'id': 'balance', 'name': 'Balance'}], 'world': None, 'last': 7,
            'events': [{'id': 7, 'at': '2026-12-10T12:00:00Z', 'data': {'event': 'x'}}], **changes}


def testAskingHungerNet():
    asked = []

    async def scenario(answer):
        async def handler(request):
            asked.append((dict(request.query), request.headers['Authorization']))
            return web.json_response(answer)

        app = web.Application()
        app.router.add_get('/api/v1/minecraft/bot/feast-and-famine', handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with newSession() as session:
                return await fetchFeastAndFamine(session, HungerNetSettings(TOKEN, f'http://127.0.0.1:{port}/api/v1'), 0)
        finally:
            await runner.cleanup()

    answer = asyncio.run(scenario(_answer()))
    assert asked == [({'after': '0'}, f'Bearer {TOKEN}')]
    assert answer.installed and answer.last == 7
    assert answer.news == [News(7, 1_796_904_000.0, {'event': 'x'})]
    for broken in ({'installed': None}, {'last': 'x'}, {'events': [{'id': 1}]}, {'world': []}, {'states': None}):
        with pytest.raises(HungerNetUnavailable):
            asyncio.run(scenario(_answer(**broken)))


def testTiersAndWarningsAreNotPostedByDefault():
    news, channel = createNews()
    _post(news, tierPayload(), payload('faf_transition_warning', 'balance', 'Balance', 0, message='The air shifts.'))
    assert channel.sent == [] and news.bot.database.known['smp']['last'] == 2


def testTierAndWarningEmbeds():
    news, channel = createNews(owner_user_id=1234, notify={'tier-changes': True, 'warnings': True})
    _post(news, tierPayload(), payload('faf_transition_warning', 'balance', 'Balance', 0, message='The air shifts.'))
    tier, warning = (sent['embed'] for sent in channel.sent)
    assert tier.title.endswith('Balance on SMP: Restless')
    assert tier.description == 'Prices waver at the market.'
    fields = {field.name: field.value for field in tier.fields}
    assert fields == {'Previous': 'Settled', 'Cause': 'Time passing', 'Lasted so far': '1h 4m'}
    assert 'A change is coming' in warning.title
    assert warning.description == 'The air shifts.'
    assert channel.sent[1]['content'] is None


def _scourge(event, **extra):
    return payload(event, 'blight', 'Blight', 0, scourge={'id': 'hollow', 'name': 'The Hollow', 'color': 'purple'}, **extra)


def testScourgeEmbeds():
    news, channel = createNews()
    _post(
        news,
        _scourge('faf_scourge_warning', seconds_left=120, message='The Hollow will appear at the world spawn in 2m.'),
        _scourge('faf_scourge_appeared', message='The Hollow is looking at you.'),
        _scourge('faf_scourge_defeated', players=['Steve_', 'Alex'], weapon='Voidrender'),
        _scourge('faf_scourge_defeated', players=['Alex'], weapon=None),
    )
    coming, here, defeated, no_weapon = (sent['embed'] for sent in channel.sent)
    assert coming.title.endswith('The Hollow is coming to SMP')
    assert coming.description == 'The Hollow will appear at the world spawn in 2m.'
    assert {field.name: field.value for field in coming.fields} == {'Arrives in': '2m', 'Where': 'The world spawn'}
    assert here.title.endswith('The Hollow has appeared on SMP')
    assert defeated.title.endswith('The Hollow was defeated on SMP')
    assert {field.name: field.value for field in defeated.fields} == {'Defeated by': 'Steve\\_, Alex', 'Left behind': 'Voidrender'}
    assert 'Left behind' not in {field.name for field in no_weapon.fields}
    assert coming.color.value == here.color.value == 0x9B59B6
    assert all(sent['content'] is None for sent in channel.sent)


def testSurgesAndBounties():
    surge = payload('faf_surge_started', 'blight', 'Blight', 0, message='The Blight surges.')
    ended = payload('faf_surge_ended', 'blight', 'Blight', 0)
    bounty = payload('faf_bounty_completed', 'blight', 'Blight', 0, player='Alex', bounty={'id': 'cull', 'name': 'Cull the Blighted'})
    news, channel = createNews()
    _post(news, surge, ended, bounty)
    titles = [sent['embed'].title for sent in channel.sent]
    assert len(titles) == 2 and 'begins on SMP' in titles[0] and 'is over' in titles[1]

    news, channel = createNews(notify={'scourges': False, 'surges': False, 'bounties': True})
    _post(news, surge, _scourge('faf_scourge_appeared'), bounty)
    (sent,) = channel.sent
    assert {field.name: field.value for field in sent['embed'].fields} == {'Player': 'Alex', 'Bounty': 'Cull the Blighted'}


def testScourgeWithMissingFieldsIsStillPosted():
    news, channel = createNews()
    _post(news, payload('faf_scourge_defeated', 'blight', 'Blight', 0, players='oops'))
    assert 'A Scourge was defeated' in channel.sent[0]['embed'].title


def testStateChangesCanBeTurnedOff():
    news, channel = createNews(notify={'state-changes': False})
    _post(news, statePayload('blight', 'Blight', 0))
    assert channel.sent == []


def _status(**changes):
    values = {'installed': True, 'live': True, 'states': [{'id': 'balance', 'name': 'Balance'}], 'world': None, 'last': 0, 'news': []}
    embed = worldStatusEmbed(parseFeastAndFamineConfig(None), Answer(**{**values, **changes}), 'SMP')
    return embed.title, {field.name: field.value for field in embed.fields}


def testStatusEmbed():
    world = {'state': 'balance', 'tier': 'Restless', 'age_seconds': 3840, 'change_coming': False, 'surge': False,
             'champions': [], 'paused': False}
    assert _status(world=world) == ('Balance on SMP', {'Tier': 'Restless', 'Has lasted': '1h 4m'})
    title, fields = _status(world={'state': 'blight', 'change_coming': True, 'surge': True, 'champions': ['The Hollow'], 'paused': True})
    assert title == 'blight on SMP'
    assert set(fields) == {'Soon', 'Blight Surge', 'Scourges here', 'Paused'}
    assert 'It may be off' in _status(live=False)[1]['Status']
    assert 'does not share' in _status()[1]['Status']


# --- commands and persistence ------------------------------------------------------------------

def _commandBot(installed, hungernet=HungerNetSettings(TOKEN)):
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(description='SMP', name='smp', bot_id='smp', calagoapi_enabled=False, oxide_id=None,
                          display_name='SMP', minecraft_server=False, hungernet=hungernet)
    bot.settings = SimpleNamespace(servers=[smp], feast_and_famine=parseFeastAndFamineConfig(None))
    bot.feast_and_famine = SimpleNamespace(installed={'smp'} if installed else set())
    bot.servers = {'smp': object()}
    bot.bot_server = None
    registerCommands(bot)
    return bot, smp


def testFafCommandsOnlyWhereTheModRuns():
    def names(bot):
        return {command.name for command in bot.tree.get_command('smp').commands}

    assert 'faf' in names(_commandBot(True)[0])
    bot, smp = _commandBot(False)
    assert 'faf' not in names(bot)
    # The mod is installed later, while development guilds have copies of the commands.
    guild = discord.Object(id=5)
    bot.tree.copy_global_to(guild=guild)
    bot.tree.clear_commands(guild=None)
    registerFeastAndFamineCommands(bot.tree.get_command('smp', guild=guild), bot, smp)
    faf = bot.tree.get_command('smp', guild=guild).get_command('faf')
    assert {command.name for command in faf.commands} == {'channel', 'clear', 'status'}


def testFafChannelsArePersistedPerGuildAndServer(tmp_path):
    async def scenario():
        database = Database(tmp_path / 'bot.sqlite3')
        await database.connect()
        try:
            await database.setServerFafChannel(1, 'SMP', 10)
            await database.setServerFafChannel(2, 'smp', 20)
            await database.setServerFafChannel(1, 'smp', 11)
            assert await database.getServerFafChannel(1, 'smp') == 11
            assert sorted(d['channel_id'] for d in await database.listServerFafChannels('smp')) == [11, 20]
            await database.clearServerFafChannel(2, 'smp')
            assert await database.listServerFafChannels('smp') == [{'guild_id': 1, 'channel_id': 11}]
            assert await database.listServerOxideChannels('smp') == []

            assert await database.getFeastAndFamine('smp') is None
            await database.setFeastAndFamine('SMP', 3, True)
            await database.setFeastAndFamine('smp', 5, False)
            assert await database.getFeastAndFamine('smp') == {'last': 5, 'installed': False}
        finally:
            await database.close()

    asyncio.run(scenario())


def testTheOldNameInConfigIsReplaced(tmp_path):
    config = tmp_path / 'config.yaml'
    config.write_text(
        '# my champions: all of them\nchampions: 3\nfeast-and-famine:\n  enabled: true\n  notify:\n'
        '    champions: false   # not these\n    surges: true\n'
    )
    migrateFeastAndFamineConfig(config)
    text = config.read_text()
    assert text.startswith('# my champions: all of them\nchampions: 3\n')
    assert '    scourges: false   # not these\n' in text
    assert parseFeastAndFamineConfig(yaml.safe_load(text)['feast-and-famine']).notify['scourges'] is False
    migrateFeastAndFamineConfig(config)
    assert config.read_text() == text


OLD_COMMENT = '''# Feast and Famine world-state notifications (optional). false disables the integration:
# no webhook handlers, no /<bot-id> faf commands. To enable, replace false with a mapping:
# feast-and-famine:
#   enabled: true
# Then give each server a faf-id in server.yaml (server-id in the mod's webhooks.yaml).
'''


@pytest.mark.parametrize('newline', ['\n', '\r\n'])
@pytest.mark.parametrize('before, after', [
    ('a: 1\n' + OLD_COMMENT + 'feast-and-famine: false\n', 'a: 1\n' + CONFIG_COMMENT),
    ('feast-and-famine: false  # no\nenabled: true\n', 'enabled: true\n'),
    ('a: 1\nfeast-and-famine: false', 'a: 1\n'),
    (OLD_COMMENT + 'feast-and-famine:\n  enabled: true # on\n  # mine\n  show-effects: false\nb: 2\n',
     CONFIG_COMMENT + 'feast-and-famine:\n  # mine\n  show-effects: false\nb: 2\n'),
    ('x:\n  enabled: true\nfeast-and-famine:\n  enabled: true\n', 'x:\n  enabled: true\nfeast-and-famine:\n'),
    ('feast-and-famine: {enabled: true, show-effects: false}\n', 'feast-and-famine: {show-effects: false}\n'),
    ('feast-and-famine: {enabled: true}\n', 'feast-and-famine: {}\n'),
    ('a: 1\n', 'a: 1\n'),
])
def testTheSwitchLeavesConfig(tmp_path, before, after, newline):
    config = tmp_path / 'config.yaml'
    config.write_bytes(before.replace('\n', newline).encode())
    for _ in range(2):
        migrateFeastAndFamineConfig(config)
        assert config.read_bytes().decode() == after.replace('\n', newline)


@pytest.mark.parametrize('before, after', [
    ('servers:\n  - bot-id: a\n    faf-id: a # x\n    # faf-id: a  # old hint\n    # mine\n  - faf-id: b\n    bot-id: b\n',
     'servers:\n  - bot-id: a\n    # mine\n  - bot-id: b\n'),
    ('servers: [{bot-id: a, faf-id: "a"}, {faf-id: b, bot-id: b}]\n', 'servers: [{bot-id: a, }, {bot-id: b}]\n'),
    ('servers:\n  - bot-id: a\n', 'servers:\n  - bot-id: a\n'),
    ('servers: nonsense\n', 'servers: nonsense\n'),
])
def testFafIdLeavesServerYaml(tmp_path, before, after):
    path = tmp_path / 'server.yaml'
    path.write_text(before)
    migrateServerConfig(path)
    assert path.read_text() == after
    assert 'faf-id' not in str(yaml.safe_load(after))
