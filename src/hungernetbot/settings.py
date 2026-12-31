from .config import EnvironmentSettings
from .configmanager import ServerConfigManager
from .configclasses.application import ApplicationConfig
from .feastandfamine import migrateFeastAndFamineConfig, parseFeastAndFamineConfig
from mapres.configloader import loadConfig


class SettingsManager:
    def __init__(self):
        self.environment = EnvironmentSettings.fromEnvironment()
        for field in ('webhook_host', 'webhook_port', 'database_path', 'posts_directory'):
            setattr(self, field, getattr(self.environment, field))

        data_directory = self.database_path.parent
        self.permissions_path = data_directory / 'permissions.yaml'
        config_path = data_directory / 'config.yaml'
        try:
            if config_path.is_file():
                migrateFeastAndFamineConfig(config_path)
            self.application_config = loadConfig(ApplicationConfig, runtime_path=str(config_path))
        except Exception as exc:
            raise ValueError(f'Could not read configuration {config_path}: {exc}') from exc
        self.config = self.application_config

        calagoapi = self.application_config.calagoapi
        if calagoapi is False:
            self.calagoapi_enabled = False
            self.panel_url = None
            self.panel_api_key = None
        elif isinstance(calagoapi, dict):
            self.calagoapi_enabled = True
            self.panel_url = calagoapi.get('panel-url')
            self.panel_api_key = calagoapi.get('panel-api-key')
            if not isinstance(self.panel_url, str) or not self.panel_url.strip():
                raise ValueError('config.yaml calagoapi.panel-url is required when CalagoAPI is enabled')
            if not isinstance(self.panel_api_key, str) or not self.panel_api_key.strip():
                raise ValueError('config.yaml calagoapi.panel-api-key is required when CalagoAPI is enabled')
        else:
            raise ValueError('config.yaml calagoapi must be false or a mapping with panel-url and panel-api-key')

        bot_config = self.application_config.bot
        self.discord_token = bot_config.get('bot-token')
        if not isinstance(self.discord_token, str) or not self.discord_token.strip() or self.discord_token == 'CHANGE_ME':
            raise ValueError('config.yaml bot.bot-token must be configured')
        bot_server_id = bot_config.get('server-id')
        if self.calagoapi_enabled and bot_server_id not in (None, '', 'CHANGE_ME'):
            if not isinstance(bot_server_id, str):
                raise ValueError('config.yaml bot.server-id must be a string')
            self.bot_server_id = bot_server_id
        else:
            self.bot_server_id = None
        dev_guild_ids = bot_config.get('development-guild-ids', [])
        if not isinstance(dev_guild_ids, list):
            raise ValueError('config.yaml bot.development-guild-ids must be a list')
        try:
            self.dev_guild_ids = [int(value) for value in dev_guild_ids]
        except (TypeError, ValueError) as exc:
            raise ValueError('config.yaml bot.development-guild-ids must contain numeric IDs') from exc

        webhook_secrets = self.application_config.webhook_secrets
        self.bridge_webhook_token = webhook_secrets.get('hungercore')
        self.github_webhook_secret = webhook_secrets.get('github')
        for name, value in (
            ('webhook-secrets.hungercore', self.bridge_webhook_token),
            ('webhook-secrets.github', self.github_webhook_secret),
        ):
            if not isinstance(value, str) or not value.strip() or value == 'CHANGE_ME':
                raise ValueError(f'config.yaml {name} must be configured')

        self.feast_and_famine = parseFeastAndFamineConfig(self.application_config.feast_and_famine)

        config_manager = ServerConfigManager(
            data_directory / 'server.yaml',
            calagoapi_enabled=self.calagoapi_enabled,
        )
        self.servers = config_manager.servers
