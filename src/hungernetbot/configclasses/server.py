from dataclasses import dataclass
from typing import Optional

from mapres import datamap


@datamap.braces.config(recursive=True)
class ServerConfig:
    __user_config_path__ = './data/config.yaml'
    __default_config_path__ = 'defaultconfigs/config.yaml'

    servers: list = 'servers'


@dataclass
class ServerSettings:
    name: str = ''
    description: str = ''
    server_id: str = ''
    bridge_url: str = ''
    bridge_token_id: str = ''
    bridge_token_secret: str = ''
    address: Optional[str] = None
    display_name: Optional[str] = None


class fallbacks:
    servers = []
