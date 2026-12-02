import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    discord_token: str
    panel_url: str
    panel_api_key: str
    server_id: str
    server_name: str
    server_domain: str
    server_port: int
    server_staff_role_id: int
    notification_channel_id: int
    owner_id: int
    bridge_url: str
    bridge_token_id: str
    bridge_token_secret: str
    bridge_webhook_token: str
    bridge_webhook_port: int
    github_webhook_secret: str
    webhook_host: str
    github_webhook_port: int
    database_path: Path
    posts_directory: Path
    dev_guild_ids: list[int]

    @classmethod
    def from_environment(cls):
        required = {
            'DISCORD_TOKEN': 'discord_token',
            'PANEL_URL': 'panel_url',
            'PANEL_API_KEY': 'panel_api_key',
            'SERVER_ID': 'server_id',
            'SERVER_STAFF_ROLE_ID': 'server_staff_role_id',
            'NOTIFICATION_CHANNEL_ID': 'notification_channel_id',
            'OWNER_ID': 'owner_id',
            'BRIDGE_URL': 'bridge_url',
            'BRIDGE_TOKEN_ID': 'bridge_token_id',
            'BRIDGE_TOKEN_SECRET': 'bridge_token_secret',
            'BRIDGE_WEBHOOK_TOKEN': 'bridge_webhook_token',
            'GITHUB_WEBHOOK_SECRET': 'github_webhook_secret',
        }
        missing = [key for key in required if not os.environ.get(key)]
        if missing:
            names = ', '.join(missing)
            raise ValueError(f'Missing required environment variables: {names}')

        try:
            dev_guild_ids = [
                int(value.strip())
                for value in os.environ.get('DEV_GUILD_IDS', '').split(',')
                if value.strip()
            ]
            values = {
                name: os.environ[key]
                for key, name in required.items()
            }
            values['server_staff_role_id'] = int(values['server_staff_role_id'])
            values['notification_channel_id'] = int(values['notification_channel_id'])
            values['owner_id'] = int(values['owner_id'])
            values['server_name'] = os.environ.get('SERVER_NAME', 'Hunger SMP')
            values['server_domain'] = os.environ.get('SERVER_DOMAIN', 'localhost')
            values['server_port'] = int(os.environ.get('MINECRAFT_SERVER_PORT', '25565'))
            values['bridge_webhook_port'] = int(os.environ.get('BRIDGE_WEBHOOK_PORT', '8081'))
            values['webhook_host'] = os.environ.get('WEBHOOK_HOST', '0.0.0.0')
            values['github_webhook_port'] = int(
                os.environ.get('GITHUB_WEBHOOK_PORT', os.environ.get('SERVER_PORT', '8000'))
            )
            values['database_path'] = Path(os.environ.get('DATABASE_PATH', './data/hungernetbot.sqlite3'))
            values['posts_directory'] = Path(os.environ.get('POSTS_DIRECTORY', './posts'))
            values['dev_guild_ids'] = dev_guild_ids
        except ValueError as exc:
            raise ValueError(f'Invalid integer configuration value: {exc}') from exc

        if values['github_webhook_port'] == values['bridge_webhook_port']:
            raise ValueError('GITHUB_WEBHOOK_PORT and BRIDGE_WEBHOOK_PORT must be different.')

        return cls(**values)
