import pytest

from hungernetbot.config import EnvironmentSettings
from hungernetbot.settings import SettingsManager
from hungernetbot.configmanager import ServerConfigManager


def testSettingsRequireYamlServerConfig(monkeypatch, tmp_path):
    values = {
        'DISCORD_TOKEN': 'test-token',
        'PANEL_URL': 'https://panel.example.test',
        'PANEL_API_KEY': 'test-api-key',
        'BRIDGE_WEBHOOK_TOKEN': 'bridge-webhook',
        'GITHUB_WEBHOOK_SECRET': 'github-webhook',
        'DEV_GUILD_IDS': ' 21, 22 ',
        'SERVER_PORT': '24500',
        'MINECRAFT_SERVER_PORT': '25570',
        'DATABASE_PATH': str(tmp_path / 'bot.sqlite3'),
        'POSTS_DIRECTORY': str(tmp_path / 'posts'),
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)

    data_directory = tmp_path / 'data'
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    settings = EnvironmentSettings.fromEnvironment()

    assert settings.discord_token == 'test-token'
    assert settings.webhook_port == 24500
    assert settings.dev_guild_ids == [21, 22]
    assert settings.database_path == data_directory / 'bot.sqlite3'
    assert settings.posts_directory == tmp_path / 'posts'
    monkeypatch.setenv('WEBHOOK_PORT', '30004')
    assert EnvironmentSettings.fromEnvironment().webhook_port == 30004


def testSettingsLoadMultipleServersFromYaml(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    config_path = data_directory / 'config.yaml'
    config_path.write_text(
      '''bot-server-id: bot-api-id
servers:
  - bot-id: smp
    oxide-id: smp
    description: Survival Multiplayer Server
    display-name: SMP
    server-id: smp-id
    minecraft-server:
      server-ip: smp.example.test
      server-port: 25565
      hungerbridge:
        url: https://smp.example.test
        token-id: root
        token-secret: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
  - bot-id: dev
    oxide-id: dev
    description: Development Server
    display-name: Dev
    server-id: dev-id
    minecraft-server: false
''',
        encoding='utf-8',
    )
    monkeypatch.setenv('DISCORD_TOKEN', 'test-token')
    monkeypatch.setenv('PANEL_URL', 'https://panel.example.test')
    monkeypatch.setenv('PANEL_API_KEY', 'test-api-key')
    monkeypatch.setenv('BRIDGE_WEBHOOK_TOKEN', 'bridge-webhook')
    monkeypatch.setenv('GITHUB_WEBHOOK_SECRET', 'github-webhook')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    settings = SettingsManager()

    assert settings.bot_server_id == 'bot-api-id'
    assert [server.name for server in settings.servers] == ['smp', 'dev']
    assert settings.servers[0].description == 'Survival Multiplayer Server'
    assert settings.servers[0].server_id == 'smp-id'
    assert settings.servers[0].bot_id == 'smp'
    assert settings.servers[0].oxide_id == 'smp'
    assert settings.servers[0].minecraft_server is True
    assert settings.servers[0].server_ip == 'smp.example.test'
    assert settings.servers[1].minecraft_server is False
    assert settings.servers[1].bridge_url is None


def testSettingsRejectInvalidHungerbridgeSecret(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    (data_directory / 'config.yaml').write_text(
        '''servers:
  - bot-id: smp
    oxide-id: smp
    server-id: smp-id
    minecraft-server:
      server-ip: smp.example.test
      server-port: 25565
      hungerbridge:
        url: https://smp.example.test
        token-id: root
        token-secret: not-a-64-character-secret
''',
        encoding='utf-8',
    )
    monkeypatch.setenv('DISCORD_TOKEN', 'test-token')
    monkeypatch.setenv('PANEL_URL', 'https://panel.example.test')
    monkeypatch.setenv('PANEL_API_KEY', 'test-api-key')
    monkeypatch.setenv('BRIDGE_WEBHOOK_TOKEN', 'bridge-webhook')
    monkeypatch.setenv('GITHUB_WEBHOOK_SECRET', 'github-webhook')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    with pytest.raises(ValueError, match='64 hexadecimal characters'):
        SettingsManager()
