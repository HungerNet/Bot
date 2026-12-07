from .general import registerGeneralCommands
from .github import registerGithubCommands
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
    registerPermissionCommands(bot)
    if bot.bot_server is not None:
        registerRestartCommand(bot)
