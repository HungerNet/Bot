import asyncio
import uuid
from types import SimpleNamespace

import discord
import pytest
import yaml
from discord.ext import commands
from fastapi.testclient import TestClient

from hungernetbot.commands import registerCommands
from hungernetbot.database import Database, GuildSettings
from hungernetbot.feastandfamine import (
    DEFAULT_STATE_EMBEDS,
    FeastAndFamineSettings,
    migrateFeastAndFamineConfig,
    parseFeastAndFamineConfig,
    stateChangedEmbed,
    worldStatusEmbed,
)
from hungernetbot.settings import SettingsManager
from hungernetbot.webhooks import createBridgeWebhook


# Bodies as the mod's WebhookPayloads builds them (schema 3).
def payload(event, state_id='famine_1', name='Famine I', stage=1, tier=None, faf_id='smp', event_id=None, **extra):
    return {
        'event': event,
        'schema_version': 3,
        'event_id': event_id or str(uuid.uuid4()),
        'faf_id': faf_id,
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


def statePayload(state_id='famine_1', name='Famine I', stage=1, faf_id='smp', cause='evaluation', actor=None, **extra):
    return payload(
        'faf_state_changed', state_id, name, stage, faf_id=faf_id, cause=cause, actor=actor,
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
        self.worlds = {}

    async def setFafWorld(self, bot_id, world, event=None, updated_at=0):
        self.worlds[bot_id] = {'world': world, 'event': event, 'updated_at': updated_at}

    async def listServerFafChannels(self, bot_id):
        return [d for d in self.destinations if d['bot_id'] == bot_id]

    async def listServerOxideChannels(self, bot_id):
        return []

    async def getGuildSettings(self, guild_id):
        return GuildSettings(guild_id, owner_user_id=self.owner_user_id)


def createBot(enabled=True, owner_user_id=None, notify=None):
    channel = FakeChannel(10)
    server = SimpleNamespace(name='smp', bot_id='smp', display_name='SMP', oxide_id=None, faf_id='smp')
    settings = SimpleNamespace(
        webhook_port=30005,
        webhook_host='127.0.0.1',
        bridge_webhook_token='bridge-secret',
        servers=[server],
        feast_and_famine=parseFeastAndFamineConfig({'enabled': enabled, 'notify': notify}),
    )
    bot = SimpleNamespace(
        settings=settings,
        database=FakeDatabase([{'bot_id': 'smp', 'guild_id': 1, 'channel_id': 10}], owner_user_id),
        get_channel=lambda channel_id: channel if channel_id == 10 else None,
    )
    return bot, channel


# --- configuration -------------------------------------------------------------------------------

def testDisabledByDefault():
    assert parseFeastAndFamineConfig(False).enabled is False
    assert parseFeastAndFamineConfig(None).enabled is False
    assert parseFeastAndFamineConfig({}).enabled is False


def testEnabledConfigMergesPerStateOverrides():
    settings = parseFeastAndFamineConfig({
        'enabled': True,
        'show-effects': False,
        'mention-owner-on': ['famine_3', 'blight'],
        'states': {'famine_1': {'title': '{state} hits {server}', 'color': '#123456'}},
    })
    assert settings.enabled is True
    assert settings.show_effects is False
    assert settings.mention_owner_on == {'famine_3', 'blight'}
    assert settings.states['famine_1'].title == '{state} hits {server}'
    assert settings.states['famine_1'].color == 0x123456
    assert settings.states['famine_1'].description == DEFAULT_STATE_EMBEDS['famine_1']['description']
    assert settings.states['blight'].color == DEFAULT_STATE_EMBEDS['blight']['color']


@pytest.mark.parametrize('value', [
    'yes',
    {'enabled': 'yes'},
    {'enabled': True, 'states': {'drought': {}}},
    {'enabled': True, 'states': {'blight': {'color': 'not-a-color'}}},
    {'enabled': True, 'states': {'blight': {'colour': '#000000'}}},
    {'enabled': True, 'mention-owner-on': ['famine_9']},
    {'enabled': True, 'notify': ['warnings']},
    {'enabled': True, 'notify': {'warning': True}},
    {'enabled': True, 'notify': {'warnings': 'yes'}},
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


def testSettingsLoadFeastAndFamineAndFafId(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _writeConfig(data_directory, 'feast-and-famine:\n  enabled: true\n')
    (data_directory / 'server.yaml').write_text(SERVER_YAML, encoding='utf-8')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    settings = SettingsManager()

    assert settings.feast_and_famine.enabled is True
    assert settings.servers[0].faf_id == 'smp'


def testExistingConfigWithoutTheKeyStaysDisabled(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _writeConfig(data_directory)
    (data_directory / 'server.yaml').write_text(SERVER_YAML, encoding='utf-8')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    assert SettingsManager().feast_and_famine.enabled is False


def testDuplicateFafIdIsRejected(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _writeConfig(data_directory)
    second = SERVER_YAML.split('servers:\n', 1)[1].replace('bot-id: smp', 'bot-id: other')
    (data_directory / 'server.yaml').write_text(SERVER_YAML + second, encoding='utf-8')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    with pytest.raises(ValueError, match='faf-id is duplicated'):
        SettingsManager()


# --- embeds --------------------------------------------------------------------------------------

def testStateChangedEmbed():
    settings = parseFeastAndFamineConfig({'enabled': True})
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
    settings = FeastAndFamineSettings(enabled=True)
    embed = stateChangedEmbed(settings, {'event': 'faf_state_changed', 'world': {'state': {'id': 'future_state'}}, 'extra': 1}, 'SMP')
    assert 'future_state' in embed.title


# --- webhook consumption through HungerCore's WebhookServer ------------------------------------

def testStateChangeWebhookIsDeliveredToTheConfiguredChannel():
    bot, channel = createBot()
    client = TestClient(createBridgeWebhook(bot).app)

    response = client.post('/webhook', json=statePayload(), headers={'x-webhook-token': 'bridge-secret'})

    assert response.status_code == 200
    assert len(channel.sent) == 1
    sent = channel.sent[0]
    assert sent['content'] is None
    assert 'Famine I' in sent['embed'].title


def testWrongTokenIsRejected():
    bot, channel = createBot()
    client = TestClient(createBridgeWebhook(bot).app)

    response = client.post('/webhook', json=statePayload(), headers={'x-webhook-token': 'wrong'})

    assert response.status_code == 401
    assert channel.sent == []


def testUnknownFafIdIsIgnored():
    bot, channel = createBot()
    client = TestClient(createBridgeWebhook(bot).app)

    response = client.post('/webhook', json=statePayload(faf_id='creative'), headers={'x-webhook-token': 'bridge-secret'})

    assert response.status_code == 200
    assert channel.sent == []


def testBlightMentionsTheAlertOwner():
    bot, channel = createBot(owner_user_id=1234)
    client = TestClient(createBridgeWebhook(bot).app)

    client.post('/webhook', json=statePayload('blight', 'Blight', 4), headers={'x-webhook-token': 'bridge-secret'})
    client.post('/webhook', json=statePayload(), headers={'x-webhook-token': 'bridge-secret'})

    assert channel.sent[0]['content'] == '<@1234>'
    assert channel.sent[1]['content'] is None


def testWebhookTestEvent():
    bot, channel = createBot()
    client = TestClient(createBridgeWebhook(bot).app)

    client.post('/webhook', json=payload('faf_webhook_test', 'balance', 'Balance', 0, actor='Admin'),
                headers={'x-webhook-token': 'bridge-secret'})

    embed = channel.sent[0]['embed']
    assert 'webhook received' in embed.title
    assert {field.name: field.value for field in embed.fields}['Current state'] == 'Balance'


def _post(bot, *bodies):
    client = TestClient(createBridgeWebhook(bot).app)
    for body in bodies:
        assert client.post('/webhook', json=body, headers={'x-webhook-token': 'bridge-secret'}).status_code == 200


def testTiersAndWarningsAreStoredButNotPostedByDefault():
    bot, channel = createBot()
    _post(bot, tierPayload(), payload('faf_transition_warning', 'balance', 'Balance', 0, message='The air shifts.'))
    assert channel.sent == []
    assert bot.database.worlds['smp']['event'] == 'faf_transition_warning'
    assert bot.database.worlds['smp']['world']['state']['id'] == 'balance'


def testTierAndWarningEmbeds():
    bot, channel = createBot(owner_user_id=1234, notify={'tier-changes': True, 'warnings': True})
    _post(bot, tierPayload(), payload('faf_transition_warning', 'balance', 'Balance', 0, message='The air shifts.'))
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
    bot, channel = createBot()
    _post(
        bot,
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
    bot, channel = createBot()
    _post(bot, surge, ended, bounty)
    titles = [sent['embed'].title for sent in channel.sent]
    assert len(titles) == 2 and 'begins on SMP' in titles[0] and 'is over' in titles[1]

    bot, channel = createBot(notify={'scourges': False, 'surges': False, 'bounties': True})
    _post(bot, surge, _scourge('faf_scourge_appeared'), bounty)
    (sent,) = channel.sent
    assert {field.name: field.value for field in sent['embed'].fields} == {'Player': 'Alex', 'Bounty': 'Cull the Blighted'}


def testScourgeWithMissingFieldsIsStillPosted():
    bot, channel = createBot()
    _post(bot, payload('faf_scourge_defeated', 'blight', 'Blight', 0, players='oops'))
    assert 'A Scourge was defeated' in channel.sent[0]['embed'].title


def testStateChangesCanBeTurnedOff():
    bot, channel = createBot(notify={'state-changes': False})
    _post(bot, statePayload('blight', 'Blight', 0))
    assert channel.sent == []
    assert bot.database.worlds['smp']['world']['state']['id'] == 'blight'


def testARetriedEventIsPostedOnce():
    bot, channel = createBot()
    body = statePayload(event_id='same')
    _post(bot, body, body, statePayload(event_id='other'))
    assert len(channel.sent) == 2


def testAnEventThatFailedCanBeRetried():
    bot, channel = createBot()
    working = bot.database.setFafWorld

    async def broken(*args, **kwargs):
        raise RuntimeError('database is locked')

    client = TestClient(createBridgeWebhook(bot).app, raise_server_exceptions=False)
    body = statePayload()
    bot.database.setFafWorld = broken
    first = client.post('/webhook', json=body, headers={'x-webhook-token': 'bridge-secret'})
    bot.database.setFafWorld = working
    client.post('/webhook', json=body, headers={'x-webhook-token': 'bridge-secret'})
    assert first.status_code >= 500
    assert len(channel.sent) == 1


def testStatesFromOldModVersionsAreStillUnderstood():
    old = {'event': 'faf_state_changed', 'schema_version': 1, 'faf_id': 'smp', 'cause': 'command',
           'state': {'id': 'blight', 'name': 'Blight', 'famine_stage': 0}}
    bot, channel = createBot()
    _post(bot, old)
    assert 'Blight' in channel.sent[0]['embed'].title


def testStatusEmbed():
    settings = parseFeastAndFamineConfig({'enabled': True})
    assert 'has not reported' in worldStatusEmbed(settings, None, 'SMP').fields[0].value
    embed = worldStatusEmbed(settings, {'world': tierPayload()['world'], 'event': 'x', 'updated_at': 1_700_000_000.5}, 'SMP')
    assert embed.title == 'Balance on SMP'
    fields = {field.name: field.value for field in embed.fields}
    assert fields == {'State': 'Balance', 'Tier': 'Restless', 'Had lasted': '1h 4m', 'Reported': '<t:1700000000:R>'}


def testDisabledIntegrationRegistersNothing():
    bot, channel = createBot(enabled=False)
    server = createBridgeWebhook(bot)

    assert 'faf_state_changed' not in server._eventHandlers
    response = TestClient(server.app).post('/webhook', json=statePayload(), headers={'x-webhook-token': 'bridge-secret'})
    assert response.status_code == 200
    assert channel.sent == []


# --- commands and persistence ------------------------------------------------------------------

def _commandBot(enabled):
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(description='SMP', name='smp', bot_id='smp', calagoapi_enabled=False, oxide_id=None,
                          faf_id='smp', display_name='SMP', minecraft_server=False)
    bot.settings = SimpleNamespace(servers=[smp], feast_and_famine=parseFeastAndFamineConfig({'enabled': enabled}))
    bot.servers = {'smp': object()}
    bot.bot_server = None
    registerCommands(bot)
    return {command.name for command in bot.tree.get_command('smp').commands}


def testFafCommandsOnlyWhenEnabled():
    assert 'faf' in _commandBot(True)
    assert 'faf' not in _commandBot(False)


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

            assert await database.getFafWorld('smp') is None
            await database.setFafWorld('SMP', {'state': {'id': 'plenty'}}, event='a', updated_at=1.5)
            await database.setFafWorld('smp', {'state': {'id': 'blight'}}, event='b', updated_at=2.5)
            assert await database.getFafWorld('smp') == {'world': {'state': {'id': 'blight'}}, 'event': 'b', 'updated_at': 2.5}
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

    config.write_text('feast-and-famine: false\n')
    migrateFeastAndFamineConfig(config)
    assert config.read_text() == 'feast-and-famine: false\n'
