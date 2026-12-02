import pytest

from hungernetbot.config import Settings


def test_settings_require_yaml_server_config(monkeypatch, tmp_path):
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

    settings = Settings.from_environment()

    assert (data_directory / 'config.yaml').is_file()
    assert [server.name for server in settings.servers] == ['smp']

    assert settings.discord_token == 'test-token'
    assert settings.servers[0].name == 'smp'
    assert settings.servers[0].display_name == 'smp'
    assert settings.servers[0].address is None
    assert settings.webhook_port == 24500
    assert settings.dev_guild_ids == [21, 22]
    assert settings.database_path == data_directory / 'bot.sqlite3'
    assert settings.posts_directory == tmp_path / 'posts'

    monkeypatch.setenv('WEBHOOK_PORT', '30004')
    assert Settings.from_environment().webhook_port == 30004


def test_settings_load_multiple_servers_from_yaml(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    config_path = data_directory / 'config.yaml'
    config_path.write_text(
        '''
servers:
  - name: smp
    description: Survival Multiplayer Server
    calagopus:
      server-id: smp-id
    hungerbridge:
      url: https://smp.example.test
      token-id: root
      token-secret: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
  - name: dev
    description: Development Server
    calagopus:
      server-id: dev-id
    hungerbridge:
      url: https://dev.example.test
      token-id: root
      token-secret: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
''',
        encoding='utf-8',
    )
    monkeypatch.setenv('DISCORD_TOKEN', 'test-token')
    monkeypatch.setenv('PANEL_URL', 'https://panel.example.test')
    monkeypatch.setenv('PANEL_API_KEY', 'test-api-key')
    monkeypatch.setenv('BRIDGE_WEBHOOK_TOKEN', 'bridge-webhook')
    monkeypatch.setenv('GITHUB_WEBHOOK_SECRET', 'github-webhook')
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))

    settings = Settings.from_environment()

    assert [server.name for server in settings.servers] == ['smp', 'dev']
    assert settings.servers[0].description == 'Survival Multiplayer Server'
    assert settings.servers[0].server_id == 'smp-id'
    assert settings.servers[1].bridge_token_secret == 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'


def test_settings_reject_invalid_hungerbridge_secret(monkeypatch, tmp_path):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    (data_directory / 'config.yaml').write_text(
        '''servers:
  - name: smp
    calagopus:
      server-id: smp-id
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
        Settings.from_environment()
