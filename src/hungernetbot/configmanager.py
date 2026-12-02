import re

from mapres.configloader import loadConfig

from .configclasses.server import ServerConfig, ServerSettings


class ServerConfigManager:
    def __init__(self, config_path):
        self.config_path = config_path
        ServerConfig.__user_config_path__ = str(config_path)

        try:
            self.config = loadConfig(ServerConfig, runtime_path=str(config_path))
        except Exception as exc:
            raise ValueError(f'Could not read server configuration {config_path}: {exc}') from exc

        self.servers = self._load_servers(self.config.servers)

    def _load_servers(self, entries):
        if not isinstance(entries, list) or not entries:
            raise ValueError(f'{self.config_path} must contain a non-empty servers list')

        servers = []
        names = set()
        reserved_names = {'github', 'settings', 'post', 'ping', 'help'}

        for index, entry in enumerate(entries):
            label = f'{self.config_path} servers[{index}]'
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

            secret = bridge_values[2]
            if isinstance(secret, int):
                secret = str(secret).zfill(64)
            if not isinstance(secret, str):
                raise ValueError(f'{label}.hungerbridge.token-secret must be a quoted 64-character hexadecimal string')
            if len(secret) != 64:
                raise ValueError(f'{label}.hungerbridge.token-secret must contain exactly 64 hexadecimal characters (got {len(secret)} characters)')
            if not re.fullmatch(r'[0-9A-Fa-f]{64}', secret):
                raise ValueError(f'{label}.hungerbridge.token-secret contains characters outside hexadecimal (0-9, A-F)')
            if set(secret) == {'0'}:
                raise ValueError(f'{label}.hungerbridge.token-secret is still the generated placeholder; replace it with the 64 hexadecimal characters from the HungerBridge token pickup')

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
                bridge_token_secret=secret,
                address=address,
                display_name=display_name,
            ))

        return servers
