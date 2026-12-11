import asyncio
from types import SimpleNamespace

import discord
import pytest
from discord.ext import commands
from fastapi.testclient import TestClient

from hungernetbot.commands import registerCommands
from hungernetbot.database import Database, GuildSettings
from hungernetbot.feastandfamine import (
    DEFAULT_STATE_EMBEDS,
    FeastAndFamineSettings,
    parseFeastAndFamineConfig,
    stateChangedEmbed,
)
from hungernetbot.settings import SettingsManager
from hungernetbot.webhooks import createBridgeWebhook


# A faf_state_changed body exactly as the mod's WebhookPayloads builds it.
def statePayload(state_id='famine_1', name='Famine I', stage=1, faf_id='smp', cause='roll', actor=None):
    return {
        'event': 'faf_state_changed',
        'schema_version': 1,
        'event_id': '0b6f2c1e-1111-2222-3333-444455556666',
        'faf_id': faf_id,
        'timestamp': '2026-12-10T12:00:00Z',
        'state': {'id': state_id, 'name': name, 'famine_stage': stage, 'is_famine': 1 <= stage <= 3},
        'previous_state': {'id': 'balance', 'name': 'Balance', 'famine_stage': 0, 'is_famine': False},
        'direction': 'worsened',
        'cause': cause,
        'actor': actor,
        'roll': {'index': 41, 'rolls_in_previous_state': 3, 'interval_seconds': 1800, 'next_roll_in_seconds': 1800, 'scheduler_active': True},
        'effects': {
            'exhaustion_multiplier': 1.2,
            'hunger_drain_per_minute': 0.5,
            'nutrition_multiplier': 0.9,
            'saturation_multiplier': 0.8,
            'regeneration_multiplier': 1.0,
            'potion_effects': [{'effect': 'minecraft:weakness', 'amplifier': 0}],
        },
        'server': {'minecraft_version': '26.3', 'mod_version': '1.0-dev.1', 'players_online': 3},
        'generated_config': {'loaded': True, 'generator_version': '1.0.0', 'sha256': 'abc'},
    }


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

    async def listServerFafChannels(self, bot_id):
        return [d for d in self.destinations if d['bot_id'] == bot_id]

    async def listServerOxideChannels(self, bot_id):
        return []

    async def getGuildSettings(self, guild_id):
        return GuildSettings(guild_id, owner_user_id=self.owner_user_id)


def createBot(enabled=True, owner_user_id=None):
    channel = FakeChannel(10)
    server = SimpleNamespace(name='smp', bot_id='smp', display_name='SMP', oxide_id=None, faf_id='smp')
    settings = SimpleNamespace(
        webhook_port=30005,
        webhook_host='127.0.0.1',
        bridge_webhook_token='bridge-secret',
        servers=[server],
        feast_and_famine=parseFeastAndFamineConfig({'enabled': enabled}),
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
    assert fields['Previous'] == 'Balance'
    assert fields['Cause'] == 'Scheduled roll'
    assert fields['Next roll'] == 'in 30 min'
    assert 'Exhaustion x1.2' in fields['Effects']
    assert 'Hunger drain 0.5/min' in fields['Effects']
    assert 'Weakness 1' in fields['Effects']
    assert 'Regeneration' not in fields['Effects']

    command = stateChangedEmbed(settings, statePayload(cause='command', actor='Admin'), 'SMP')
    assert {field.name: field.value for field in command.fields}['Cause'] == 'Set by Admin'


def testEmbedToleratesMissingAndUnknownFields():
    settings = FeastAndFamineSettings(enabled=True)
    embed = stateChangedEmbed(settings, {'event': 'faf_state_changed', 'state': {'id': 'future_state'}, 'extra': 1}, 'SMP')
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

    client.post('/webhook', json={'event': 'faf_webhook_test', 'faf_id': 'smp', 'actor': 'Admin',
                                  'state': {'id': 'balance', 'name': 'Balance', 'famine_stage': 0}},
                headers={'x-webhook-token': 'bridge-secret'})

    assert 'webhook received' in channel.sent[0]['embed'].title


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
        finally:
            await database.close()

    asyncio.run(scenario())
