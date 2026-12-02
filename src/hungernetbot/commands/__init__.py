from .general import registerGeneralCommands
from .github import registerGithubCommands
from .posts import registerPostCommand
from .server import registerServerCommands
from .settings import registerSettingsCommands


def registerCommands(bot):
    registerGeneralCommands(bot)
    registerGithubCommands(bot)
    registerPostCommand(bot)
    registerServerCommands(bot)
    registerSettingsCommands(bot)
