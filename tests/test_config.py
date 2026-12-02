import pytest

from hungernetbot.config import Settings


def test_settings_read_required_environment_and_defaults(monkeypatch, tmp_path):
    values = {
        'DISCORD_TOKEN': 'test-token',
        'PANEL_URL': 'https://panel.example.test',
        'PANEL_API_KEY': 'test-api-key',
        'SERVER_ID': 'server-id',
        'BRIDGE_URL': 'http://bridge.example.test:1913',
        'BRIDGE_TOKEN_ID': 'bot',
        'BRIDGE_TOKEN_SECRET': 'a' * 64,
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

    settings = Settings.from_environment()

    assert settings.discord_token == 'test-token'
    assert settings.server_port == 25570
    assert settings.webhook_port == 24500
    assert settings.dev_guild_ids == [21, 22]
    assert settings.database_path == tmp_path / 'bot.sqlite3'
    assert settings.posts_directory == tmp_path / 'posts'

    monkeypatch.setenv('WEBHOOK_PORT', '30004')
    assert Settings.from_environment().webhook_port == 30004
