from .config import EnvironmentSettings
from .configmanager import ServerConfigManager


class SettingsManager:
    def __init__(self):
        self.environment = EnvironmentSettings.fromEnvironment()

        for field in (
            'discord_token',
            'panel_url',
            'panel_api_key',
            'bridge_webhook_token',
            'github_webhook_secret',
            'webhook_host',
            'webhook_port',
            'database_path',
            'posts_directory',
            'dev_guild_ids',
        ):
            setattr(self, field, getattr(self.environment, field))

        self.permissions_path = self.database_path.parent / 'permissions.yaml'
        config_manager = ServerConfigManager(self.database_path.parent / 'config.yaml')
        self.config = config_manager.config
        self.bot_server_id = config_manager.bot_server_id
        self.servers = config_manager.servers
