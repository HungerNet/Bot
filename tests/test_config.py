import pytest

from hungernetbot.config import Settings


def test_settings_read_required_environment_and_defaults(monkeypatch, tmp_path):
    values = {
        'DISCORD_TOKEN': 'test-token',
        'PANEL_URL': 'https://panel.example.test',
        'PANEL_API_KEY': 'test-api-key',
        'SERVER_ID': 'server-id',
        'SERVER_STAFF_ROLE_ID': '11',
        'NOTIFICATION_CHANNEL_ID': '12',
        'OWNER_ID': '13',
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
    assert settings.server_staff_role_id == 11
    assert settings.notification_channel_id == 12
    assert settings.owner_id == 13
    assert settings.server_port == 25570
    assert settings.bridge_webhook_port == 8081
    assert settings.github_webhook_port == 24500
    assert settings.dev_guild_ids == [21, 22]
    assert settings.database_path == tmp_path / 'bot.sqlite3'
    assert settings.posts_directory == tmp_path / 'posts'

    monkeypatch.setenv('BRIDGE_WEBHOOK_PORT', '24500')
    with pytest.raises(ValueError, match='must be different'):
        Settings.from_environment()
