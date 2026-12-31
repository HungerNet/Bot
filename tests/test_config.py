import discord
import pytest

from hungernetbot import runner
from hungernetbot.config import EnvironmentSettings
from hungernetbot.settings import SettingsManager


def _write_application_config(data_directory, calagoapi=True):
    panel = '''calagoapi:
  panel-url: https://panel.example.test
  panel-api-key: panel-key
''' if calagoapi else 'calagoapi: false\n'
    (data_directory / 'config.yaml').write_text(
        panel + '''bot:
  server-id: bot-server-id
  bot-token: test-token
  development-guild-ids: [21, 22]
webhook-secrets:
  hungercore: bridge-webhook
  github: github-webhook
''',
        encoding='utf-8',
    )


def testEnvironmentContainsOnlyDeploymentSettings(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    monkeypatch.setenv('WEBHOOK_PORT', '24500')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))
    monkeypatch.setenv('POSTS_DIRECTORY', str(tmp_path / 'posts'))

    settings = EnvironmentSettings.fromEnvironment()

    assert settings.webhook_port == 24500
    assert settings.database_path == data_directory / 'bot.sqlite3'
    assert settings.posts_directory == tmp_path / 'posts'


def testSettingsLoadMixedCalagoAndHungerBridgeServers(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _write_application_config(data_directory)
    (data_directory / 'server.yaml').write_text(
        '''servers:
  - bot-id: lobby
    display-name: Lobby
    description: Generic lobby server
    calagoapi-enabled: true
    server-id: lobby-panel-id
    minecraft-server: false
  - bot-id: smp
    display-name: SMP
    description: Survival server
    calagoapi-enabled: false
    minecraft-server:
      server-ip: smp.example.test
      server-port: 25565
      hungerbridge:
        url: https://smp.example.test
        token-id: bridge-token
        token-secret: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
''',
        encoding='utf-8',
    )
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    settings = SettingsManager()

    assert settings.discord_token == 'test-token'
    assert settings.panel_url == 'https://panel.example.test'
    assert settings.panel_api_key == 'panel-key'
    assert settings.bridge_webhook_token == 'bridge-webhook'
    assert settings.github_webhook_secret == 'github-webhook'
    assert settings.dev_guild_ids == [21, 22]
    assert settings.bot_server_id == 'bot-server-id'
    assert [server.bot_id for server in settings.servers] == ['lobby', 'smp']
    assert settings.servers[0].calagoapi_enabled is True
    assert settings.servers[0].minecraft_server is False
    assert settings.servers[1].calagoapi_enabled is False
    assert settings.servers[1].server_id is None
    assert settings.servers[1].bridge_url == 'https://smp.example.test'


def testSettingsLoadWithoutCalagoApi(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _write_application_config(data_directory, calagoapi=False)
    (data_directory / 'server.yaml').write_text(
        '''servers:
  - bot-id: smp
    display-name: SMP
    description: Survival server
    calagoapi-enabled: false
    minecraft-server:
      server-ip: smp.example.test
      server-port: 25565
      hungerbridge:
        url: https://smp.example.test
        token-id: bridge-token
        token-secret: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
''',
        encoding='utf-8',
    )
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    settings = SettingsManager()

    assert settings.calagoapi_enabled is False
    assert settings.panel_url is None
    assert settings.bot_server_id is None
    assert settings.servers[0].calagoapi_enabled is False


def testServerRequiresExplicitCalagoApiBackend(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _write_application_config(data_directory)
    (data_directory / 'server.yaml').write_text(
        '''servers:
  - bot-id: smp
    display-name: SMP
    server-id: smp-id
    minecraft-server: false
''',
        encoding='utf-8',
    )
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    with pytest.raises(ValueError, match='calagoapi-enabled must be true or false'):
        SettingsManager()


def testSettingsRejectInvalidHungerbridgeSecret(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _write_application_config(data_directory, calagoapi=False)
    (data_directory / 'server.yaml').write_text(
        '''servers:
  - bot-id: smp
    display-name: SMP
    description: Survival server
    calagoapi-enabled: false
    minecraft-server:
      server-ip: smp.example.test
      server-port: 25565
      hungerbridge:
        url: https://smp.example.test
        token-id: bridge-token
        token-secret: not-a-64-character-secret
''',
        encoding='utf-8',
    )
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    with pytest.raises(ValueError, match='64 hexadecimal characters'):
        SettingsManager()


SERVER = f'''servers:
  - bot-id: smp
    calagoapi-enabled: false
    minecraft-server:
      server-ip: smp.example.test
      server-port: 25565
      hungerbridge:
        url: https://smp.example.test
        token-id: bridge-token
        token-secret: {'a' * 64}
'''


@pytest.mark.parametrize('broken, message', [
    ({'config.yaml': 'bot: [\n'}, 'Could not read configuration'),
    ({'config.yaml': 'calagoapi: false\nbot:\n'}, "Invalid configuration at 'bot'"),
    ({'server.yaml': 'servers: [\n'}, 'Could not read server configuration'),
    ({'permissions.yaml': 'users:\n  bob: [ping]\n'}, 'users IDs must be positive Discord IDs'),
    ({}, 'Discord refused the bot token'),
])
def testStartupProblemsAreExplainedWithoutATraceback(monkeypatch, tmp_path, caplog, broken, message):
    async def refuse(self, token):
        raise discord.LoginFailure('Improper token has been passed.')

    monkeypatch.setattr(discord.Client, 'login', refuse)
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _write_application_config(data_directory, calagoapi=False)
    (data_directory / 'server.yaml').write_text(SERVER, encoding='utf-8')
    for name, text in broken.items():
        (data_directory / name).write_text(text, encoding='utf-8')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))
    monkeypatch.setenv('POSTS_DIRECTORY', str(tmp_path / 'posts'))

    with pytest.raises(SystemExit) as error:
        runner.main()

    assert error.value.code == 1
    errors = [record for record in caplog.records if record.levelname == 'ERROR']
    assert len(errors) == 1 and errors[0].exc_info is None
    assert message in errors[0].getMessage()


@pytest.mark.parametrize('line, expected', [('', 'smp'), ('    oxide-id: survival\n', 'survival'), ('    oxide-id: false\n', None)])
def testOxideUsesTheBotIdUnlessSaidOtherwise(monkeypatch, tmp_path, line, expected):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    _write_application_config(data_directory, calagoapi=True)
    text = SERVER.replace('calagoapi-enabled: false\n', 'calagoapi-enabled: true\n    server-id: abc\n' + line)
    assert text != SERVER
    (data_directory / 'server.yaml').write_text(text, encoding='utf-8')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))
    assert SettingsManager().servers[0].oxide_id == expected
