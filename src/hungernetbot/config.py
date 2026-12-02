import os
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Optional

from mapres import DataMap, datamap
from mapres.configloader import loadConfig


@datamap.config
class ServerConfigRoot(DataMap):
    servers: list = 'servers'


@datamap.config
class ServerSettings(DataMap):
    name: str = ''
    description: str = ''
    server_id: str = ''
    bridge_url: str = ''
    bridge_token_id: str = ''
    bridge_token_secret: str = ''
    address: Optional[str] = None
    display_name: Optional[str] = None


@dataclass
class Settings:
    discord_token: str
    panel_url: str
    panel_api_key: str
    servers: list[ServerSettings]
    bridge_webhook_token: str
    github_webhook_secret: str
    webhook_host: str
    webhook_port: int
    database_path: Path
    posts_directory: Path
    dev_guild_ids: list[int]

    @classmethod
    def from_environment(cls):
        required = {
            'DISCORD_TOKEN': 'discord_token',
            'PANEL_URL': 'panel_url',
            'PANEL_API_KEY': 'panel_api_key',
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
            values['webhook_host'] = os.environ.get('WEBHOOK_HOST', '0.0.0.0')
            values['webhook_port'] = int(
                os.environ.get('WEBHOOK_PORT', os.environ.get('SERVER_PORT', '8000'))
            )
            values['database_path'] = Path(os.environ.get('DATABASE_PATH', './data/hungernetbot.sqlite3'))
            values['posts_directory'] = Path(os.environ.get('POSTS_DIRECTORY', './posts'))
            values['dev_guild_ids'] = dev_guild_ids
        except ValueError as exc:
            raise ValueError(f'Invalid integer configuration value: {exc}') from exc

        config_path = values['database_path'].parent / 'config.yaml'
        if not config_path.is_file():
            config_path.parent.mkdir(parents=True, exist_ok=True)
            example = files('hungernetbot').joinpath('config.yaml.example')
            config_path.write_text(example.read_text(encoding='utf-8'), encoding='utf-8')
        values['servers'] = cls._read_servers(config_path)

        return cls(**values)

    @staticmethod
    def _read_servers(config_path):
        try:
            loaded = loadConfig(ServerConfigRoot, runtime_path=str(config_path))
        except Exception as exc:
            raise ValueError(f'Could not read server configuration {config_path}: {exc}') from exc

        data = loaded.servers
        if not isinstance(data, list) or not data:
            raise ValueError(f'{config_path} must contain a non-empty servers list')

        servers = []
        names = set()
        reserved_names = {'github', 'settings', 'post', 'ping', 'help'}
        for index, entry in enumerate(data):
            label = f'{config_path} servers[{index}]'
            if not isinstance(entry, dict):
                raise ValueError(f'{label} must be a mapping')
            name = entry.get('name')
            if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9_-]{1,32}', name):
                raise ValueError(f'{label}.name must be a 1-32 character lowercase Discord command name')
            if name in names or name in reserved_names:
                raise ValueError(f'{label}.name is duplicated or conflicts with an existing command: {name}')
            names.add(name)

            calagopus = entry.get('calagopus')
            hungerbridge = entry.get('hungerbridge')
            if not isinstance(calagopus, dict) or not isinstance(hungerbridge, dict):
                raise ValueError(f'{label} must include calagopus and hungerbridge mappings')
            server_id = calagopus.get('server-id')
            bridge_values = (
                hungerbridge.get('url'),
                hungerbridge.get('token-id'),
                hungerbridge.get('token-secret'),
            )
            if not isinstance(server_id, str) or not server_id.strip():
                raise ValueError(f'{label}.calagopus.server-id is required')
            if any(not isinstance(value, str) or not value.strip() for value in bridge_values):
                raise ValueError(f'{label}.hungerbridge url, token-id, and token-secret are required')
            bridge_token_secret = bridge_values[2]
            if isinstance(bridge_token_secret, int):
                bridge_token_secret = str(bridge_token_secret).zfill(64)
            if not isinstance(bridge_token_secret, str):
                raise ValueError(
                    f'{label}.hungerbridge.token-secret must be a quoted 64-character hexadecimal string '
                    f'(got {type(bridge_token_secret).__name__})'
                )
            if len(bridge_token_secret) != 64:
                raise ValueError(
                    f'{label}.hungerbridge.token-secret must contain exactly 64 hexadecimal characters '
                    f'(got {len(bridge_token_secret)} characters)'
                )
            if not re.fullmatch(r'[0-9A-Fa-f]{64}', bridge_token_secret):
                raise ValueError(
                    f'{label}.hungerbridge.token-secret contains characters outside hexadecimal (0-9, A-F)'
                )
            if set(bridge_token_secret) == {'0'}:
                raise ValueError(
                    f'{label}.hungerbridge.token-secret is still the generated placeholder; '
                    'replace it with the 64 hexadecimal characters from the HungerBridge token pickup'
                )

            description = entry.get('description', f'Manage the {name} Minecraft server.')
            if not isinstance(description, str) or not description.strip() or len(description) > 100:
                raise ValueError(f'{label}.description must be 1-100 characters')
            address = entry.get('address')
            if address is not None and (not isinstance(address, str) or not address.strip()):
                raise ValueError(f'{label}.address must be a non-empty string when provided')
            display_name = entry.get('display-name', name)
            if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 100:
                raise ValueError(f'{label}.display-name must be 1-100 characters')
            servers.append(ServerSettings(
                name=name,
                description=description,
                server_id=server_id,
                bridge_url=bridge_values[0],
                bridge_token_id=bridge_values[1],
                bridge_token_secret=bridge_token_secret,
                address=address,
                display_name=display_name,
            ))
        return servers
