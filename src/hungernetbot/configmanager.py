import re
from pathlib import Path

from mapres.configloader import loadConfig

from .configclasses.server import ServerConfig, ServerSettings
from .feastandfamine import migrateServerConfig
from .hungernet import parseHungerNetConfig


class ServerConfigManager:
    def __init__(self, config_path, calagoapi_enabled):
        self.config_path = config_path
        ServerConfig.__user_config_path__ = str(config_path)

        try:
            if Path(config_path).is_file():
                migrateServerConfig(config_path)
            self.config = loadConfig(ServerConfig, runtime_path=str(config_path))
        except Exception as exc:
            raise ValueError(f'Could not read server configuration {config_path}: {exc}') from exc

        self.servers = self._load_servers(self.config.servers, calagoapi_enabled)

    def _load_servers(self, entries, calagoapi_enabled):
        if not isinstance(entries, list) or not entries:
            raise ValueError(f'{self.config_path} must contain a non-empty servers list')

        servers = []
        names = set()
        reserved_names = {'github', 'settings', 'permissions', 'restart', 'post', 'ping', 'help'}

        for index, entry in enumerate(entries):
            label = f'{self.config_path} servers[{index}]'
            if not isinstance(entry, dict):
                raise ValueError(f'{label} must be a mapping')

            name = entry.get('bot-id')
            if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9_-]{1,32}', name):
                raise ValueError(f'{label}.bot-id must be a 1-32 character lowercase Discord command name')
            if name in names or name in reserved_names:
                raise ValueError(f'{label}.name is duplicated or conflicts with an existing command: {name}')
            names.add(name)

            # Oxide's name for the server is the bot's, unless said otherwise; false means it doesn't use Oxide.
            oxide_id = entry.get('oxide-id')
            if oxide_id is None and entry.get('calagoapi-enabled') is True and isinstance(entry.get('minecraft-server'), dict):
                oxide_id = name
            elif oxide_id is False:
                oxide_id = None
            if oxide_id is not None:
                if not isinstance(oxide_id, str) or not re.fullmatch(r'[a-z0-9_-]{1,32}', oxide_id):
                    raise ValueError(f'{label}.oxide-id must be a 1-32 character lowercase Oxide server ID')

            hungernet = parseHungerNetConfig(entry.get('hungernet'), f'{label}.hungernet')

            panel_enabled = entry.get('calagoapi-enabled')
            if not isinstance(panel_enabled, bool):
                raise ValueError(f'{label}.calagoapi-enabled must be true or false')
            if panel_enabled and not calagoapi_enabled:
                raise ValueError(f'{label}.calagoapi-enabled cannot be true when global calagoapi is false')
            if oxide_id is not None and not panel_enabled:
                raise ValueError(f'{label}.oxide-id can only be used when calagoapi-enabled is true')

            server_id = entry.get('server-id')
            if panel_enabled:
                if not isinstance(server_id, str) or not server_id.strip():
                    raise ValueError(f'{label}.server-id is required when calagoapi-enabled is true')
                if server_id == 'CHANGE_ME':
                    raise ValueError(f'{label}.server-id is still CHANGE_ME; replace it with a Calagopus server UUID or short ID')
            else:
                server_id = None

            minecraft_config = entry.get('minecraft-server', False)
            minecraft_server = minecraft_config is not False
            server_ip = None
            server_port = None
            bridge_values = (None, None, None)

            if minecraft_server:
                if not isinstance(minecraft_config, dict):
                    raise ValueError(f'{label}.minecraft-server must be a mapping when enabled')

                server_ip = minecraft_config.get('server-ip')
                server_port = minecraft_config.get('server-port')
                hungerbridge = minecraft_config.get('hungerbridge')
                if not isinstance(server_ip, str) or not server_ip.strip():
                    raise ValueError(f'{label}.minecraft-server.server-ip is required')
                if not isinstance(server_port, int) or isinstance(server_port, bool) or not 1 <= server_port <= 65535:
                    raise ValueError(f'{label}.minecraft-server.server-port must be 1-65535')
                if not isinstance(hungerbridge, dict):
                    raise ValueError(f'{label}.minecraft-server.hungerbridge is required')

                bridge_values = (
                    hungerbridge.get('url'),
                    hungerbridge.get('token-id'),
                    hungerbridge.get('token-secret'),
                )
                if any(not isinstance(value, str) or not value.strip() for value in bridge_values):
                    raise ValueError(f'{label}.minecraft-server.hungerbridge url, token-id, and token-secret are required')

            secret = bridge_values[2]
            if not panel_enabled and not minecraft_server:
                raise ValueError(f'{label} must configure minecraft-server when CalagoAPI is disabled for this server')
            if oxide_id is not None and not minecraft_server:
                raise ValueError(f'{label}.oxide-id requires a minecraft-server configuration')
            if minecraft_server and secret == 'CHANGE_ME':
                raise ValueError(f'{label}.minecraft-server.hungerbridge.token-secret is still CHANGE_ME; replace it with the 64 hexadecimal characters from the HungerBridge token pickup')
            if isinstance(secret, int):
                secret = str(secret).zfill(64)
            if minecraft_server and not isinstance(secret, str):
                raise ValueError(f'{label}.minecraft-server.hungerbridge.token-secret must be a quoted 64-character hexadecimal string')
            if minecraft_server and len(secret) != 64:
                raise ValueError(f'{label}.hungerbridge.token-secret must contain exactly 64 hexadecimal characters (got {len(secret)} characters)')
            if minecraft_server and not re.fullmatch(r'[0-9A-Fa-f]{64}', secret):
                raise ValueError(f'{label}.minecraft-server.hungerbridge.token-secret contains characters outside hexadecimal (0-9, A-F)')
            if minecraft_server and set(secret) == {'0'}:
                raise ValueError(f'{label}.hungerbridge.token-secret is still the generated placeholder; replace it with the 64 hexadecimal characters from the HungerBridge token pickup')

            description = entry.get('description', f'Manage the {name} Minecraft server.')
            if not isinstance(description, str) or not description.strip() or len(description) > 100:
                raise ValueError(f'{label}.description must be 1-100 characters')

            display_name = entry.get('display-name', name)
            if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 100:
                raise ValueError(f'{label}.display-name must be 1-100 characters')

            servers.append(ServerSettings(
                name=name,
                bot_id=name,
                oxide_id=oxide_id,
                calagoapi_enabled=panel_enabled,
                description=description,
                server_id=server_id,
                display_name=display_name,
                minecraft_server=minecraft_server,
                server_ip=server_ip,
                server_port=server_port,
                bridge_url=bridge_values[0],
                bridge_token_id=bridge_values[1],
                bridge_token_secret=secret,
                hungernet=hungernet,
            ))

        return servers
