from importlib.metadata import PackageNotFoundError, version as package_version

from mapres import setGlobalMaps

from .emojis import EmojiMap
from .config import EnvironmentSettings
from .settings import SettingsManager
from .configmanager import ServerConfigManager
from .configclasses.server import ServerSettings

try:
	__version__ = package_version('hungernetbot')
except PackageNotFoundError:
	__version__ = '0.0.0'

setGlobalMaps(EmojiMap)

__all__ = ['__version__', 'EnvironmentSettings', 'SettingsManager', 'ServerConfigManager', 'ServerSettings', 'EmojiMap']
