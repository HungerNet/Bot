from dataclasses import dataclass
from typing import Optional

from mapres import datamap


@datamap.braces.config(recursive=True)
class ServerConfig:
    __user_config_path__ = './data/config.yaml'
    __default_config_path__ = 'defaultconfigs/config.yaml'

    bot_server_id: str = 'bot-server-id'
    servers: list = 'servers'


@dataclass
class ServerSettings:
    name: str = ''
    bot_id: str = ''
    oxide_id: Optional[str] = None
    description: str = ''
    display_name: Optional[str] = None
    server_id: str = ''
    minecraft_server: bool = False
    server_ip: Optional[str] = None
    server_port: Optional[int] = None
    bridge_url: Optional[str] = None
    bridge_token_id: Optional[str] = None
    bridge_token_secret: Optional[str] = None


class fallbacks:
    bot_server_id = 'CHANGE_ME'
    servers = []
