from dataclasses import dataclass
from typing import Optional

from mapres import datamap

from ..linkedrole import HungerNetSettings


@datamap.braces.config(recursive=True)
class ServerConfig:
    __user_config_path__ = './data/server.yaml'
    __default_config_path__ = 'defaultconfigs/server.yaml'

    servers: list = 'servers'


@dataclass
class ServerSettings:
    name: str = ''
    bot_id: str = ''
    oxide_id: Optional[str] = None
    faf_id: Optional[str] = None
    calagoapi_enabled: bool = False
    description: str = ''
    display_name: Optional[str] = None
    server_id: Optional[str] = None
    minecraft_server: bool = False
    server_ip: Optional[str] = None
    server_port: Optional[int] = None
    bridge_url: Optional[str] = None
    bridge_token_id: Optional[str] = None
    bridge_token_secret: Optional[str] = None
    hungernet: Optional[HungerNetSettings] = None


class fallbacks:
    bot_server_id = 'CHANGE_ME'
    servers = []
