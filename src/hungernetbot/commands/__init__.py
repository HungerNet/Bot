from .general import registerGeneralCommands
from .github import registerGithubCommands
from .oxide import registerOxideCommands
from .permissions import registerPermissionCommands
from .posts import registerPostCommand
from .restart import registerRestartCommand
from .server import registerServerCommands
from .settings import registerSettingsCommands


def registerCommands(bot):
    registerGeneralCommands(bot)
    registerGithubCommands(bot)
    registerPostCommand(bot)
    registerServerCommands(bot)
    registerSettingsCommands(bot)
    registerOxideCommands(bot)
    registerPermissionCommands(bot)
    registerRestartCommand(bot)
